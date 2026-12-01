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

def sky_mask(rgb,dep):
    # Conservative heuristic: far, blue/cloud-colored regions connected to top.
    # A bright blue wall at ordinary depth is not automatically sky.
    r,g,b=rgb.transpose(2,0,1)
    far=dep<.11
    blue=(b>r+.045)&(g>r-.015)&(b>.4)
    cloud=(rgb.min(2)>.66)&((rgb.max(2)-rgb.min(2))<.20)
    mask=(far&(blue|cloud)).astype(np.uint8)
    mask=cv2.morphologyEx(mask,cv2.MORPH_CLOSE,np.ones((3,3),np.uint8))
    n,l,stats,_=cv2.connectedComponentsWithStats(mask,connectivity=8)
    top=np.unique(l[:max(1,dep.shape[0]//12)])
    return np.isin(l,top[top!=0])

def smooth_depth(rgb,dep):
    # Joint bilateral filter, local window; preserve strong color/depth boundaries.
    h,w=dep.shape
    a=np.pad(dep,2,mode="edge")
    c=np.pad(rgb,((2,2),(2,2),(0,0)),mode="edge")
    total=np.zeros_like(dep);weights=np.zeros_like(dep)
    for dy in range(5):
        for dx in range(5):
            q=a[dy:dy+h,dx:dx+w]
            col=c[dy:dy+h,dx:dx+w]
            wt=np.exp(-((dx-2)**2+(dy-2)**2)/5.-((q-dep)/.09)**2-
                      ((col-rgb)**2).sum(2)/.065)
            total+=q*wt;weights+=wt
    return total/np.maximum(weights,1e-6)

def sphere_fit(p,n):
    if len(p)<30:return None
    origin=p.mean(0);q=p-origin
    try:v=np.linalg.lstsq(np.column_stack((2*q,np.ones(len(q)))),(q*q).sum(1),rcond=None)[0]
    except np.linalg.LinAlgError:return None
    c=v[:3]+origin;r2=v[3]+(v[:3]**2).sum()
    if not np.isfinite(r2) or r2<=0:return None
    r=np.sqrt(r2)
    if not .07<r<5 or np.ptp(p,axis=0).max()<r*.75:return None
    if np.median(np.abs(np.linalg.norm(p-c,axis=1)-r))/r>.045:return None
    if np.median((unit(p-c)*n).sum(1))<.78:return None
    return c.astype(np.float32),float(r)

def material(rgb):
    med=np.median(rgb,axis=0)
    return np.clip(med**2.2*1.35,.035,.88).astype(np.float32)

def plane_slab(points,normal,rgb,confidence):
    # Face normal points away from camera; fit a rectangular slab in its plane.
    center=points.mean(0)
    z=unit(normal)
    if np.dot(z,center)<0:z=-z
    seed=np.array([0,1,0],np.float32)
    if abs(np.dot(seed,z))>.85:seed=np.array([1,0,0],np.float32)
    x=unit(np.cross(seed,z));y=unit(np.cross(z,x))
    axes=np.column_stack((x,y,z)).astype(np.float32)
    local=(points-center)@axes
    # Use a minimum-area rectangle rather than PCA orientation on partial views.
    rect=cv2.minAreaRect(local[:,:2].astype(np.float32))
    (cx,cy),(rw,rh),ang=rect
    if min(rw,rh)<.035:return None
    theta=np.deg2rad(ang);u=x*np.cos(theta)+y*np.sin(theta)
    v=unit(np.cross(z,u));axes=np.column_stack((u,v,z)).astype(np.float32)
    local=(points-center)@axes
    lo=np.percentile(local,0.5,axis=0);hi=np.percentile(local,99.5,axis=0)
    half=np.maximum((hi-lo)/2,.025);half[:2]*=1.035
    half[2]=.035
    mid=(lo+hi)/2;mid[2]+=half[2]
    return Primitive(0,(center+axes@mid).astype(np.float32),half.astype(np.float32),axes,material(rgb),np.zeros(3,np.float32),confidence=confidence)

def connected(mask,min_area):
    count,labels,stats,_=cv2.connectedComponentsWithStats(mask.astype(np.uint8),connectivity=8)
    return [labels==j for j in range(1,count) if stats[j,cv2.CC_STAT_AREA]>=min_area]

def find_planes(rgb,inv,valid,rr,max_planes):
    # Perspective-correct plane equation: inverse Z = a*x_ray+b*y_ray+c.
    # Fit largest support first, independent of painted texture.
    h,w=inv.shape
    a=np.stack((rr[:,:,0],rr[:,:,1],np.ones_like(inv)),axis=-1)
    remaining=valid.copy();planes=[];rng=np.random.default_rng(42)
    min_area=max(32,int(h*w*.045))
    for _ in range(max_planes):
        ids=np.flatnonzero(remaining)
        if len(ids)<min_area:break
        X=a.reshape(-1,3)[ids];Y=inv.ravel()[ids]
        samples=rng.choice(len(ids),size=min(2400,len(ids)),replace=False)
        sx=X[samples];sy=Y[samples]
        triples=rng.integers(0,len(sx),(96,3))
        mat=sx[triples];rhs=sy[triples]
        good=np.abs(np.linalg.det(mat))>1e-5
        if not good.any():break
        co=np.linalg.solve(mat[good],rhs[good,:,None]).squeeze(-1)
        residual=np.abs(sx@co.T-sy[:,None])
        scores=(residual<(.012+.045*sy[:,None])).sum(0)
        model=co[np.argmax(scores)]
        inside=np.abs(X@model-Y)<(.012+.045*Y)
        if inside.sum()<min_area:break
        model=np.linalg.lstsq(X[inside],Y[inside],rcond=None)[0]
        predicted=a@model
        mask=remaining&(predicted>.07)&(np.abs(predicted-inv)<(.012+.045*inv))
        # Close very small holes but do not join separated foreground regions.
        closed=cv2.morphologyEx(mask.astype(np.uint8),cv2.MORPH_CLOSE,np.ones((3,3),np.uint8)).astype(bool)&remaining
        parts=connected(closed,min_area)
        if not parts:
            remaining[mask]=False;continue
        for part in sorted(parts,key=lambda x:-x.sum()):
            support=part&mask
            if support.sum()<min_area:continue
            # Exclude narrow disconnected ribbons. Plane can still be partially occluded.
            ys,xs=np.nonzero(support)
            if min(np.ptp(ys),np.ptp(xs))<5:continue
            p=rr[support]/predicted[support,None]
            obj=plane_slab(p,model,rgb[support],.88)
            if obj is None:continue
            planes.append((obj,support))
            remaining[support]=False
            if len(planes)>=max_planes:return planes,remaining
        remaining[mask]=False
    return planes,remaining

def residual_objects(rgb,z,rr,remaining,limit):
    # Region growing across depth-continuous residuals, not arbitrary quantization bins.
    # Uncertain/small components are discarded, not filled with floating blocks.
    h,w=z.shape
    smooth=cv2.bilateralFilter(rgb.astype(np.float32),5,.18,3)
    p=rr*z[:,:,None];n=surface_normals(p)
    min_area=max(24,int(h*w*.012))
    # A depth edge separates unrelated objects, while texture changes do not.
    edge=np.zeros((h,w),bool)
    edge[:,1:]|=np.abs(np.diff(z,axis=1))>np.maximum(.18,z[:,1:]*.09)
    edge[1:,:]|=np.abs(np.diff(z,axis=0))>np.maximum(.18,z[1:,:]*.09)
    core=remaining&~edge
    out=[]
    for m in sorted(connected(core,min_area),key=lambda x:-x.sum()):
        if len(out)>=limit:break
        pts=p[m];norm=n[m]
        # Compact region only: a large irregular background is not a box.
        ys,xs=np.nonzero(m)
        if m.sum()/max(1,(np.ptp(ys)+1)*(np.ptp(xs)+1))<.40:continue
        fit=sphere_fit(pts,norm)
        if fit:
            c,r=fit
            obj=Primitive(1,c,np.full(3,r,np.float32),np.eye(3,dtype=np.float32),material(smooth[m]),np.zeros(3,np.float32),.6,confidence=.65)
        else:
            # Fit only approximately planar faces or compact three-dimensional clusters.
            q=pts-pts.mean(0);ev,vec=np.linalg.eigh(q.T@q/len(q))
            if ev[1]<1e-5:continue
            if ev[0]/ev[1]<.12:
                obj=plane_slab(pts,vec[:,0],smooth[m],.55)
                if obj is None:continue
                # A small visible face has unknown thickness; avoid a floating thick box.
                obj.half[2]=min(.12,max(.035,float(obj.half[:2].min()*.12)))
                obj.center+=obj.axes[:,2]*(obj.half[2]-.035)
            else:
                # Three-dimensional fit uses dominant axes, with compactness guard.
                axes=vec.astype(np.float32)
                if np.linalg.det(axes)<0:axes[:,0]*=-1
                local=q@axes;lo=np.percentile(local,2,axis=0);hi=np.percentile(local,98,axis=0)
                half=np.maximum((hi-lo)/2,.025)
                if half.max()/half.min()>9:continue
                obj=Primitive(0,(pts.mean(0)+axes@((lo+hi)/2)).astype(np.float32),half.astype(np.float32),axes,material(smooth[m]),np.zeros(3,np.float32),confidence=.45)
        if obj.center[2]>.1 and np.isfinite(obj.half).all():out.append((obj,m))
    return out

def emitter_patches(rgb,rr,inv,planes,limit=4):
    # Only compact bright patches contained by a fitted surface become lights.
    # Never mark the entire bright wall or sky as emissive.
    out=[]
    peak=rgb.max(2);sat=peak-rgb.min(2)
    bright=(peak>.97)&((sat>.72)|(rgb.min(2)>.91))
    h,w=inv.shape
    for obj,mask in planes:
        for m in connected(mask&bright,max(12,int(h*w*.005))):
            if len(out)>=limit:return out
            area=m.sum()
            if area>mask.sum()*.95:continue
            ys,xs=np.nonzero(m)
            if area/max(1,(np.ptp(ys)+1)*(np.ptp(xs)+1))<.5:continue
            normal=obj.axes[:,2]
            # Position light just in front of fitted slab, not behind it.
            face=obj.center-normal*obj.half[2]
            denom=rr[m]@normal
            valid=np.abs(denom)>1e-5
            if valid.sum()<12:continue
            pts=rr[m][valid]*((face@normal)/denom[valid])[:,None]-normal*.055
            light=plane_slab(pts,normal,rgb[m][valid],.8)
            if light is None:continue
            light.half[2]=.012
            light.center-=normal*.035
            light.emission=(np.median(rgb[m],axis=0)**2.2*4).astype(np.float32)
            out.append(light)
    return out

def fit_scene(rgb,dep,fov=70.,max_objects=24,details=False,detect_sky=True):
    h,w=dep.shape
    dep=smooth_depth(rgb,np.clip(dep,0,1).astype(np.float32))
    inv=.085+dep*.45;z=1/inv;rr=rays(w,h,fov)
    sky=sky_mask(rgb,dep) if detect_sky else np.zeros((h,w),bool)
    valid=~sky
    planes,remaining=find_planes(rgb,inv,valid,rr,min(8,max_objects))
    residual=residual_objects(rgb,z,rr,remaining,max(0,min(12,max_objects-len(planes))))
    objects=[o for o,m in planes+residual]
    lights=emitter_patches(rgb,rr,inv,planes,max(0,min(4,max_objects-len(objects))))
    objects.extend(lights)
    info=dict(planes=len(planes),objects=len(residual),emitters=len(lights),sky=float(sky.mean()),
              sky_mask=sky,support=float(sum(m.sum() for o,m in planes+residual)/max(1,valid.sum())))
    return (objects,z,info) if details else (objects,z)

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
