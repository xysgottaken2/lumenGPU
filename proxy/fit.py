"""Camera-relative solid fitting. No triangle meshes or world pose tracking."""
from dataclasses import dataclass
import numpy as np
import cv2

@dataclass
class Primitive:
    kind: int  # 0 oriented box/slab; 1 sphere
    center: np.ndarray
    half: np.ndarray
    axes: np.ndarray # columns: local axes expressed in camera coordinates
    color: np.ndarray # linear approximate reflectance
    emission: np.ndarray
    roughness: float=.75
    light_face: int=2 # local axis; emission samples are from face toward camera
    light_sign: float=-1.
    confidence: float=.5

def rays(w,h,fov=70.):
    f=.5*h/np.tan(np.deg2rad(fov)*.5)
    y,x=np.mgrid[:h,:w].astype(np.float32)
    return np.stack(((x+.5-w/2)/f,-(y+.5-h/2)/f,np.ones_like(x)),axis=-1)

def camera_depth(dep):
    # Relative inverse depth is not metric. Select a stable heuristic scale.
    return (1./(.085+np.clip(dep,0,1)*.45)).astype(np.float32)

def unit(x):
    return x/np.maximum(np.linalg.norm(x,axis=-1,keepdims=True),1e-7)

def surface_normals(p):
    dx=np.gradient(p,axis=1);dy=np.gradient(p,axis=0)
    n=unit(np.cross(dx,dy))
    n=np.where((n*p).sum(-1,keepdims=True)>0,-n,n)
    return n

def region_labels(rgb,dep,normal):
    # Quantization of smoothed color, surface direction and depth. Adjacent
    # patches are merged only by connectedness, not by hidden scene knowledge.
    smooth=cv2.bilateralFilter(rgb.astype(np.float32),5,.16,3)
    hue=np.floor(np.clip(smooth,0,.999)*5).astype(np.int32)
    n=np.floor(np.clip((normal+1)*.5,0,.999)*4).astype(np.int32)
    d=np.floor(np.clip(dep,0,.999)*5).astype(np.int32)
    key=hue[:,:,0]+5*hue[:,:,1]+25*hue[:,:,2]+125*(n[:,:,0]+4*n[:,:,1]+16*n[:,:,2])+8000*d
    return key

def sphere_fit(p,n):
    if len(p)<24:return None
    origin=p.mean(0);q=p-origin
    # Fit a sphere to visible surface points, reject near-planar fits.
    a=np.column_stack((2*q,np.ones(len(q))))
    b=(q*q).sum(1)
    try:
        v=np.linalg.lstsq(a,b,rcond=None)[0]
    except np.linalg.LinAlgError:return None
    c=v[:3]+origin;r2=v[3]+(v[:3]**2).sum()
    if not np.isfinite(r2) or r2<=0:return None
    r=np.sqrt(r2);dist=np.linalg.norm(p-c,axis=1)
    err=np.median(np.abs(dist-r))/max(r,1e-6)
    if err>.065 or not .07<r<5 or np.ptp(p,axis=0).max()<r*.65:return None
    # Curvature and observed normal orientation must agree.
    agreement=np.median((unit(p-c)*n).sum(1))
    if agreement<.70:return None
    return c.astype(np.float32),float(r)

def fit_region(p,n,rgb,allow_sphere=True):
    origin=np.median(p,axis=0)
    q=p-origin
    cov=q.T@q/max(1,len(q))
    eig,vec=np.linalg.eigh(cov)
    if not np.isfinite(eig).all() or eig[-1]<1e-6:return None
    linear=np.clip(np.median(rgb,axis=0),0,1)**2.2
    # Lift dark baked illumination mildly; this is not intrinsic decomposition.
    color=np.clip(linear*1.3,.025,.88).astype(np.float32)
    sat=float(np.max(np.median(rgb,axis=0))-np.min(np.median(rgb,axis=0)))
    peak=float(np.max(np.median(rgb,axis=0)))
    emission=np.zeros(3,np.float32)
    # Very bright white or saturated panels are only emitter candidates.
    planar=eig[0]/max(eig[1],1e-6)<.09
    if planar and len(p)>=18 and (peak>.96 or (peak>.83 and sat>.66)):
        emission=(linear*3.5).astype(np.float32)
    if allow_sphere and not planar and not emission.any():
        fit=sphere_fit(p,n)
        if fit:
            c,r=fit
            return Primitive(1,c,np.full(3,r,np.float32),np.eye(3,dtype=np.float32),color,emission,.6,confidence=.7)
    # Oriented slab covers a visible plane; non-planar clusters use solid cuboids.
    z=vec[:,0]
    if np.dot(z,origin)<0:z=-z # local negative face looks toward camera
    x=vec[:,2];y=unit(np.cross(z,x));x=unit(np.cross(y,z))
    axes=np.column_stack((x,y,z)).astype(np.float32)
    local=q@axes
    lo=np.percentile(local,2,axis=0);hi=np.percentile(local,98,axis=0)
    half=np.maximum((hi-lo)/2,.025)
    # small padding prevents gaps between adjacent patches
    half[:2]*=1.09
    if planar:
        half[2]=max(.025,min(.12,float(half[2])))
        mid=(lo+hi)/2;mid[2]+=half[2]*.85
    else:
        half[2]=max(half[2],.06);mid=(lo+hi)/2
    center=origin+axes@mid
    return Primitive(0,center.astype(np.float32),half.astype(np.float32),axes,color,emission,.75,confidence=.8 if planar else .45)

def fit_scene(rgb,dep,fov=70.,max_objects=48):
    h,w=dep.shape
    z=camera_depth(dep);p=rays(w,h,fov)*z[:,:,None]
    normal=surface_normals(p)
    key=region_labels(rgb,dep,normal)
    regions=[];min_area=max(8,h*w//550)
    for k in np.unique(key):
        mask=(key==k).astype(np.uint8)
        if mask.sum()<min_area:continue
        count,labels,stats,_=cv2.connectedComponentsWithStats(mask,connectivity=8)
        for j in range(1,count):
            area=stats[j,cv2.CC_STAT_AREA]
            if area>=min_area:regions.append((int(area),labels==j))
    regions.sort(key=lambda item:item[0],reverse=True)
    out=[]
    covered=np.zeros((h,w),bool)
    for area,mask in regions[:max_objects]:
        obj=fit_region(p[mask],normal[mask],rgb[mask])
        if obj is not None:
            out.append(obj);covered|=mask
    # Fill substantial unrepresented smooth areas with a few coarse slabs.
    # Never invent offscreen scene geometry. Keep a strict primitive limit.
    for iy in range(0,h,max(8,h//4)):
        for ix in range(0,w,max(8,w//6)):
            if len(out)>=max_objects:break
            ys=slice(iy,min(h,iy+max(8,h//4)));xs=slice(ix,min(w,ix+max(8,w//6)))
            mask=~covered[ys,xs]
            if mask.sum()<min_area*2:continue
            zz=z[ys,xs][mask]
            mid=np.median(zz)
            valid=mask&(np.abs(z[ys,xs]-mid)<max(.18,mid*.12))
            if valid.sum()<min_area:continue
            obj=fit_region(p[ys,xs][valid],normal[ys,xs][valid],rgb[ys,xs][valid],False)
            if obj is not None:
                obj.confidence=min(obj.confidence,.35)
                obj.emission[:]=0
                out.append(obj)
    return out,z

def demo_scene():
    def box(c,h,col,e=(0,0,0)):
        return Primitive(0,np.array(c,np.float32),np.array(h,np.float32),np.eye(3,dtype=np.float32),np.array(col,np.float32),np.array(e,np.float32),confidence=1.)
    return [box((0,-1.1,4),(3,.1,3),(.7,.7,.7)),
            box((0,2.1,4),(3,.1,3),(.7,.7,.7)),
            box((-3,.5,4),(.1,1.7,3),(.75,.1,.1)),
            box((3,.5,4),(.1,1.7,3),(.1,.7,.15)),
            box((0,.5,7),(3,1.7,.1),(.65,.65,.65)),
            box((-1,-.35,3.5),(.5,.75,.5),(.7,.7,.7)),
            box((1,-.6,4.8),(.6,.5,.6),(.65,.65,.65)),
            Primitive(1,np.array([0,-.5,4],np.float32),np.full(3,.5,np.float32),np.eye(3,dtype=np.float32),np.full(3,.7,np.float32),np.zeros(3,np.float32),.25,confidence=1.),
            Primitive(0,np.array([0,1.95,4],np.float32),np.array([.9,.06,.7],np.float32),np.eye(3,dtype=np.float32),np.ones(3,np.float32),np.full(3,7,np.float32),light_face=1,light_sign=-1.,confidence=1.)]
