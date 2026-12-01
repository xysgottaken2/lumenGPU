"""Relative-depth reconstruction. All math is in OpenCV camera coordinates until export."""
from dataclasses import dataclass
import numpy as np
import cv2

D = np.diag([1., -1., -1.])
IDENTITY = np.eye(3)

def intrinsics(w, h, fov):
    f = h / (2 * np.tan(np.deg2rad(fov) / 2))
    return np.array([[f, 0., (w-1)/2], [0., f, (h-1)/2], [0., 0., 1.]])

def backproject(pixels, depth, K):
    xy = (np.asarray(pixels) - K[:2, 2]) / np.array([K[0,0], K[1,1]])
    z = np.asarray(depth).reshape(-1,1)
    return np.hstack((xy*z,z))

def sample(a, xy):
    xy = np.rint(xy).astype(int)
    return a[np.clip(xy[:,1],0,a.shape[0]-1),np.clip(xy[:,0],0,a.shape[1]-1)]

def inverse_depth(raw):
    lo,hi = np.percentile(raw,[5,95])
    if not np.isfinite([lo,hi]).all() or hi-lo < 1e-6:
        raise ValueError("Depth prediction has no useful variation")
    return np.clip(.06 + .84*(raw-lo)/(hi-lo),.04,1.2)

def align_inverse(raw, xy, z):
    # Relative inverse depth has an unknown scale and shift per inference.
    x = sample(raw,xy).astype(float)
    y = 1 / np.maximum(z, .05)
    ok = np.isfinite(x)&np.isfinite(y)&(z>.4)&(z<35)
    x,y = x[ok],y[ok]
    if len(x)<20 or np.std(x)<1e-6: return None
    a=np.column_stack((x,np.ones_like(x)))
    keep=np.ones(len(x),bool)
    for _ in range(3):
        if keep.sum()<16:return None
        slope,bias=np.linalg.lstsq(a[keep],y[keep],rcond=None)[0]
        e=np.abs(a@np.array([slope,bias])-y)
        keep=e<max(.035,2.5*np.median(e))
    if slope<=0 or np.median(e)>.12:return None
    return np.clip(raw*slope+bias,.035,2.5)

@dataclass
class Keyframe:
    R: np.ndarray    # camera-to-world rotation
    C: np.ndarray    # camera position
    depth: np.ndarray
    points: np.ndarray
    desc: np.ndarray

def features(bgr, orb):
    gray=cv2.cvtColor(bgr,cv2.COLOR_BGR2GRAY)
    kp,desc=orb.detectAndCompute(gray,None)
    pts=np.float32([k.pt for k in kp]).reshape(-1,2)
    return pts,desc

def track(ref, points, desc, K):
    if ref.desc is None or desc is None or len(desc)<2:return None
    pairs=cv2.BFMatcher(cv2.NORM_HAMMING).knnMatch(ref.desc,desc,k=2)
    matches=[p[0] for p in pairs if len(p)==2 and p[0].distance<.75*p[1].distance]
    if len(matches)<24:return None
    a=np.float32([ref.points[m.queryIdx] for m in matches])
    b=np.float32([points[m.trainIdx] for m in matches])
    z=sample(ref.depth,a)
    keep=np.isfinite(z)&(z>.4)&(z<28)
    a,b,z=a[keep],b[keep],z[keep]
    if len(z)<24:return None
    obj=backproject(a,z,K).astype(np.float32)
    ok,rv,t,idx=cv2.solvePnPRansac(obj,b,K,None,iterationsCount=120,
        reprojectionError=2.5,confidence=.995,flags=cv2.SOLVEPNP_EPNP)
    if not ok or idx is None or len(idx)<20 or len(idx)/len(obj)<.45:return None
    idx=idx.ravel()
    # Reject tiny clusters (e.g. HUD-only matches).
    if np.ptp(b[idx],axis=0).min()<30:return None
    try:
        rv,t=cv2.solvePnPRefineLM(obj[idx],b[idx],K,None,rv,t)
    except cv2.error:
        pass
    R,_=cv2.Rodrigues(rv)
    t=t.ravel()
    C=ref.C-ref.R@R.T@t
    Rwc=ref.R@R.T
    if not np.isfinite(C).all() or np.linalg.norm(C-ref.C)>8:return None
    zcur=(obj[idx]@R.T+t)[:,2]
    return Rwc,C,b[idx],zcur,len(idx)

def mesh(depth,K,grid=96):
    h,w=depth.shape
    gh=max(8,min(90,int(round(grid*h/w))))
    x=np.linspace(0,w-1,grid)
    y=np.linspace(0,h-1,gh)
    xx,yy=np.meshgrid(x,y)
    uvpx=np.column_stack((xx.ravel(),yy.ravel()))
    z=sample(depth,uvpx)
    verts=backproject(uvpx,z,K)
    uv=uvpx/np.array([w-1,h-1])
    ids=np.arange(grid*gh).reshape(gh,grid)
    a,b,c,d=ids[:-1,:-1],ids[:-1,1:],ids[1:,:-1],ids[1:,1:]
    faces=np.concatenate((np.stack((a,c,b),-1).reshape(-1,3),
                          np.stack((b,c,d),-1).reshape(-1,3)))
    tri=verts[faces]
    zz=z[faces]
    # Avoid bridging foreground/background depth discontinuities.
    e=np.max(np.linalg.norm(tri-np.roll(tri,1,axis=1),axis=2),axis=1)
    good=np.isfinite(tri).all(axis=(1,2))&(zz.min(1)>.4)&(zz.max(1)<28)
    good&=(zz.max(1)-zz.min(1))<(.14*zz.min(1)+.12)
    good&=e<(.18*zz.min(1)+.18)
    return tri[good].astype(np.float32),uv[faces[good]].astype(np.float32)

def new_faces(tri,uv,R,C,occupied,cell=.18):
    center=(tri.mean(axis=1)@R.T+C)
    vox=np.floor(center/cell).astype(np.int64)
    keys=[tuple(k) for k in vox]
    keep=np.array([k not in occupied for k in keys],bool)
    return tri[keep],uv[keep],{k for k,g in zip(keys,keep) if g}

def camera_packet(R,C,fov):
    return dict(p=(D@C).tolist(),r=(D@R[:,0]).tolist(),
                u=(-D@R[:,1]).tolist(),f=(D@R[:,2]).tolist(),fov=fov)

def mesh_packet(tri,uv,mid):
    return dict(id=mid,vertices=(tri.reshape(-1,3)@D).tolist(),
                uvs=uv.reshape(-1,2).tolist())

def part_packet(R,C,mid,slot):
    basis=D@R@D
    return dict(p=(D@C).tolist(),r=basis[:,0].tolist(),u=basis[:,1].tolist(),
                b=basis[:,2].tolist(),s=[1,1,1],c=[1,1,1],shape=mid,
                rough=.85,metal=0,emit=0,ior=1.5,specular=.2,
                tex=[slot,0,1,1,0,0,1,0])

def rotation_degrees(R):
    return np.rad2deg(np.arccos(np.clip((np.trace(R)-1)/2,-1,1)))
