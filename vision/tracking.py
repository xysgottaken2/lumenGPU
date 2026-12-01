"""Short-baseline optical flow plus world-space PnP, with ORB relocalization."""
import cv2
import numpy as np
from geometry import backproject,sample,features,track

def gray(im):
    return cv2.cvtColor(im,cv2.COLOR_BGR2GRAY)

def mask_for(h,w):
    mask=np.zeros((h,w),np.uint8)
    # Roblox default HUD tends to occupy image edges; no semantic masking yet.
    mask[int(.09*h):int(.88*h),int(.06*w):int(.94*w)]=255
    return mask

def seeds(im,depth,K,R,C):
    g=gray(im)
    pts=cv2.goodFeaturesToTrack(g,maxCorners=850,qualityLevel=.008,minDistance=6,
                                mask=mask_for(*g.shape),blockSize=5)
    if pts is None:return None
    pts=pts.reshape(-1,2)
    z=sample(depth,pts)
    ok=np.isfinite(z)&(z>.45)&(z<28)
    pts,z=pts[ok],z[ok]
    if len(pts)<20:return None
    world=backproject(pts,z,K)@R.T+C
    return Flow(g,pts,world,R,C)

class Flow:
    def __init__(self,g,pts,world,R,C):
        self.g=g;self.pts=pts.astype(np.float32);self.world=world.astype(np.float32)
        self.R=R;self.C=C
    def step(self,im,K):
        g=gray(im)
        if len(self.pts)<16:return None
        p=self.pts.reshape(-1,1,2)
        opts=dict(winSize=(21,21),maxLevel=3,
                  criteria=(cv2.TERM_CRITERIA_COUNT|cv2.TERM_CRITERIA_EPS,20,.03))
        nxt,s,_=cv2.calcOpticalFlowPyrLK(self.g,g,p,None,**opts)
        if nxt is None:return None
        back,b,_=cv2.calcOpticalFlowPyrLK(g,self.g,nxt,None,**opts)
        if back is None:return None
        xy=nxt.reshape(-1,2)
        h,w=g.shape
        ok=(s.ravel()!=0)&(b.ravel()!=0)&(np.linalg.norm(back.reshape(-1,2)-self.pts,axis=1)<1.5)
        ok&=(xy[:,0]>=0)&(xy[:,0]<w)&(xy[:,1]>=0)&(xy[:,1]<h)
        xy,world=xy[ok],self.world[ok]
        if len(xy)<16:return None
        # Center world coordinates at previous camera for numerical stability.
        obj=(world-self.C).astype(np.float32)
        success,rv,t,idx=cv2.solvePnPRansac(obj,xy,K,None,iterationsCount=60,
            reprojectionError=2.5,confidence=.99,flags=cv2.SOLVEPNP_EPNP)
        if not success or idx is None or len(idx)<14 or len(idx)/len(xy)<.4:return None
        idx=idx.ravel()
        if np.ptp(xy[idx],axis=0).min()<18:return None
        R,_=cv2.Rodrigues(rv);C=self.C-R.T@t.ravel();R=R.T
        if not np.isfinite(C).all() or np.linalg.norm(C-self.C)>6:return None
        self.g=g;self.pts=xy[idx];self.world=world[idx];self.R=R;self.C=C
        return R,C,self.pts,self.z(),len(idx)
    def z(self):
        return ((self.world-self.C)@self.R)[:,2]

def relocalize(ref,im,K,orb):
    pts,desc=features(im,orb)
    found=track(ref,pts,desc,K)
    if found is None:return None
    R,C,xy,z,n=found
    world=backproject(xy,z,K)@R.T+C
    return Flow(gray(im),xy,world,R,C)
