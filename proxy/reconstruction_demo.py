"""Generate a repeatable reconstruction diagnostic from known synthetic geometry."""
from pathlib import Path
import numpy as np
import torch
import cv2
from fit import demo_scene,fit_scene,rays
from trace import Tracer

def main():
    torch.set_num_threads(2);torch.manual_seed(42)
    w,h=144,80
    t=Tracer(demo_scene(),"cpu")
    rr=torch.as_tensor(rays(w,h).reshape(-1,3))
    d=rr/rr.norm(dim=1,keepdim=True)
    with torch.inference_mode():
        _,idx,p,n,hit=t.hit(torch.zeros_like(d),d)
        color=torch.where(hit[:,None],t.color[idx]*(.65+.35*n[:,2:3].abs()),.25)
        color=torch.where((hit&(t.emission[idx].amax(1)>0))[:,None],1.,color)
        rgb=color.clamp(0,1).pow(1/2.2).numpy().reshape(h,w,3)
        depth=p[:,2].numpy().reshape(h,w)
    inv=np.where(depth>0,1/np.maximum(depth,.1),.085)
    dep=np.clip((inv-.085)/.45,0,1).astype(np.float32)
    solids,z,info=fit_scene(rgb,dep,details=True,detect_sky=False)
    if not solids:raise RuntimeError("Synthetic reconstruction produced no primitives")
    a=Tracer(solids,"cpu").render(w,h,spp=1,bounces=1)
    valid=(depth>0)&(a["depth"]>0)
    matched=valid&(np.abs(a["depth"]-depth)<.22*np.maximum(depth,.1))
    print("Fitted solids:",len(solids),"large planes:",info["planes"],
          "support:",info["support"],"depth matched:",matched.mean(),flush=True)
    preview=np.concatenate((rgb,np.repeat(dep[:,:,None],3,2),a["debug"]**(1/2.2)),axis=1)
    preview=cv2.resize(np.uint8(np.clip(preview[:,:,::-1]*255,0,255)),(864,160),interpolation=cv2.INTER_NEAREST)
    cv2.imwrite("reconstruction.png",preview)

if __name__=="__main__":main()
