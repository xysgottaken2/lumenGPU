"""Lumen Vision Proxy 0.2: captured RGB + depth -> solids -> GPU path tracing."""
import argparse
import time
import threading
import queue
from pathlib import Path
import cv2
import numpy as np
import torch
from depth import DepthWorker,size_for
from fit import fit_scene,demo_scene
from trace import Tracer,tone

MODES=("full","hybrid","additive","debug")
def resize(x,w,h,method=cv2.INTER_LINEAR):
    return cv2.resize(x,(w,h),interpolation=method)

def image_rgb(bgr):
    return cv2.cvtColor(bgr,cv2.COLOR_BGR2RGB).astype(np.float32)/255.

def denoise(a,passes=2):
    # A-trous-like cross bilateral filter in linear radiance. Reject samples
    # across different primitives, depths or normal directions.
    z=a["depth"];ids=a["ids"];n=a["normal"]
    h,w=z.shape
    for k in ("full","direct","gi","specular"):
        x=a[k].copy()
        for step in (1,2)[:passes]:
            pad=np.pad(x,((step,step),(step,step),(0,0)),mode="edge")
            zp=np.pad(z,step,mode="edge");ip=np.pad(ids,step,mode="edge")
            npad=np.pad(n,((step,step),(step,step),(0,0)),mode="edge")
            sumx=x.copy();sumw=np.ones((h,w),np.float32)
            for dy,dx in ((0,1),(0,-1),(1,0),(-1,0),(1,1),(1,-1),(-1,1),(-1,-1)):
                ys=slice(step+dy*step,step+dy*step+h);xs=slice(step+dx*step,step+dx*step+w)
                wt=(ip[ys,xs]==ids)*np.exp(-np.abs(zp[ys,xs]-z)/np.maximum(.05,.08*z))
                wt=wt*np.clip((npad[ys,xs]*n).sum(2),0,1)**8
                sumx+=pad[ys,xs]*wt[:,:,None];sumw+=wt
            x=sumx/sumw[:,:,None]
        a[k]=x
    return a

def make_result(frame,dep,args,device):
    rgb=image_rgb(frame)
    w=args.fit_width;h=max(24,round(frame.shape[0]*w/frame.shape[1]))
    small=resize(rgb,w,h,cv2.INTER_AREA)
    small_dep=resize(dep,w,h)
    objects,z,info=fit_scene(small,small_dep,args.fov,args.objects,details=True,detect_sky=not args.no_sky_mask)
    if not objects:return None
    if args.no_emitters:
        for obj in objects:obj.emission[:]=0
    # User-controlled roughness and reflection mix; no game material extraction.
    for obj in objects:obj.roughness=args.roughness
    rw=args.width;rh=max(16,round(frame.shape[0]*rw/frame.shape[1]))
    t=Tracer(objects,device)
    a=t.render(rw,rh,args.fov,args.spp,args.bounces,args.reflections,args.sky)
    if not args.no_denoise:denoise(a)
    target_z=resize(z,rw,rh)
    err=np.abs(a["depth"]-target_z)/np.maximum(target_z,.1)
    match=np.clip(1-err/.22,0,1)*a["confidence"]
    match*=1-resize(info["sky_mask"].astype(np.float32),rw,rh,cv2.INTER_NEAREST)
    a["coverage"]=float((match>.2).mean());a["fit_support"]=info["support"];a["planes"]=info["planes"]
    a["mask"]=match.astype(np.float32)
    a["source"]=frame
    a["count"]=len(objects)
    a["emitters"]=sum(bool(o.emission.any()) for o in objects)
    return a

def compose(frame,a,mode,args):
    h,w=frame.shape[:2]
    if mode in ("full","debug"):
        rgb=tone(a["full"],args.exposure) if mode=="full" else a["debug"]**(1/2.2)
        if mode=="debug":
            return np.uint8(np.clip(resize(rgb,w,h,cv2.INTER_NEAREST)[:,:,::-1]*255,0,255))
        return np.uint8(np.clip(resize(rgb,w,h)[:,:,::-1]*255,0,255))
    src=image_rgb(frame)
    base=src**2.2
    direct=np.maximum(a["direct"],0)
    gi=np.maximum(a["gi"],0)
    confidence=resize(a["mask"],w,h)
    # Do not apply unstable lighting when reconstruction coverage is very low.
    if a.get("coverage",1.)<.12:return frame.copy()
    # The proxy map was reconstructed for a particular captured frame.
    # Limit corrections on changed pixels, especially when camera/player moves.
    old=image_rgb(a["source"])
    if old.shape!=src.shape:old=resize(old,w,h)
    diff=np.abs(old-src).mean(2)
    confidence*=np.clip(1-diff/.18,0,1)
    weight=(np.clip(confidence*args.strength,0,1))[:,:,None]
    if mode=="additive":
        # Keep original direct lighting; add estimated diffuse transport.
        # Bounded gain prevents extreme blowouts; original shadows remain.
        indirect=resize(gi+.45*direct,w,h)
        out=np.clip(base+base*indirect*args.exposure,0,1)
        rgb=out**(1/2.2)
    else:
        # Approximate de-lighting only: local luminance normalization preserves
        # fine texture and hue but cannot recover true albedo or remove all shadows.
        luma=(base*np.array([.2126,.7152,.0722],np.float32)).sum(2)
        smooth=cv2.GaussianBlur(luma,(0,0),max(2.,min(h,w)*.035))
        albedo=np.clip(base/np.maximum(smooth[:,:,None],.14)*.40,0,1)
        lighting=resize(direct+gi,w,h)
        spec=resize(a["specular"],w,h)
        relit=albedo*lighting*(1-args.reflections)+spec*args.reflections
        rgb=tone(relit,args.exposure)
    rgb=src*(1-weight)+rgb*weight
    return np.uint8(np.clip(rgb[:,:,::-1]*255,0,255))

def accumulate_static(current,previous):
    # No pose tracking or reprojection. Only reuse light samples when snapshots
    # are nearly identical and their depth/normal/primitive IDs agree.
    if previous is None or previous["source"].shape!=current["source"].shape:return current
    a=cv2.resize(current["source"],(64,36),interpolation=cv2.INTER_AREA).astype(np.float32)
    b=cv2.resize(previous["source"],(64,36),interpolation=cv2.INTER_AREA).astype(np.float32)
    if np.abs(a-b).mean()>2.:return current
    z=current["depth"];old=previous["depth"]
    if z.shape!=old.shape:return current
    h,w=z.shape
    source_diff=np.abs(cv2.resize(current["source"],(w,h),interpolation=cv2.INTER_AREA).astype(np.float32)-
                      cv2.resize(previous["source"],(w,h),interpolation=cv2.INTER_AREA).astype(np.float32)).mean(2)
    good=(current["ids"]==previous["ids"])&(current["ids"]>=0)&(source_diff<4.)&(
        np.abs(z-old)<.035*np.maximum(z,.1))&((current["normal"]*previous["normal"]).sum(2)>.98)
    count=np.where(good,np.minimum(previous.get("samples",np.ones_like(z))+1,8),1)
    blend=((count-1)/count)[:,:,None]
    for k in ("full","direct","gi","specular"):
        current[k]=current[k]*(1-blend)+previous[k]*blend
    current["samples"]=count
    return current

class RenderWorker:
    def __init__(self,args,device):
        self.args=args;self.device=device
        self.jobs=queue.Queue(maxsize=1);self.lock=threading.Lock()
        self.latest=None;self.error=None;self.busy=False
        self.stop=threading.Event()
        self.thread=threading.Thread(target=self.run,daemon=True);self.thread.start()
    def submit(self,frame,dep):
        if self.busy:return
        try:
            self.busy=True
            self.jobs.put_nowait((time.monotonic(),frame.copy(),dep.copy()))
        except queue.Full:self.busy=False
    def run(self):
        while not self.stop.is_set():
            try:stamp,frame,dep=self.jobs.get(timeout=.2)
            except queue.Empty:continue
            try:
                a=make_result(frame,dep,self.args,self.device)
                if a is not None:
                    a["stamp"]=stamp
                    a["seconds"]=time.monotonic()-stamp
                    with self.lock:
                        if not self.args.no_accumulate:a=accumulate_static(a,self.latest)
                        self.latest=a
                self.error=None
            except Exception as e:
                self.error=str(e)
                print("Proxy render failed:",e,flush=True)
            finally:self.busy=False
    def get(self):
        with self.lock:return self.latest
    def close(self):
        self.stop.set();self.thread.join(timeout=2)

def display(title,bgr,path=None):
    if path:
        if not cv2.imwrite(str(path),bgr):raise RuntimeError("Could not write image")
    else:
        cv2.imshow(title,bgr);cv2.waitKey(0)

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--window-title",default="Roblox")
    p.add_argument("--device",choices=["auto","cuda","cpu"],default="auto")
    p.add_argument("--mode",choices=MODES,default="additive")
    p.add_argument("--width",type=int,default=128,choices=[64,96,128,160,192,256])
    p.add_argument("--fit-width",type=int,default=144,choices=[64,80,96,112,144,160])
    p.add_argument("--depth-size",type=int,default=280,choices=[196,280,392])
    p.add_argument("--objects",type=int,default=24)
    p.add_argument("--spp",type=int,default=2)
    p.add_argument("--bounces",type=int,default=2)
    p.add_argument("--fov",type=float,default=70.)
    p.add_argument("--depth-hz",type=float,default=4.)
    p.add_argument("--proxy-hz",type=float,default=3.)
    p.add_argument("--hz",type=float,default=30.)
    p.add_argument("--sky",type=float,default=1.)
    p.add_argument("--exposure",type=float,default=1.7)
    p.add_argument("--strength",type=float,default=1.)
    p.add_argument("--reflections",type=float,default=0.)
    p.add_argument("--roughness",type=float,default=.65)
    p.add_argument("--no-sky-mask",action="store_true")
    p.add_argument("--no-accumulate",action="store_true")
    p.add_argument("--no-denoise",action="store_true")
    p.add_argument("--no-emitters",action="store_true")
    p.add_argument("--image",type=Path)
    p.add_argument("--output",type=Path)
    p.add_argument("--demo",action="store_true")
    args=p.parse_args()
    if not (4<=args.objects<=96 and 1<=args.spp<=64 and 1<=args.bounces<=4 and
            30<=args.fov<=110 and 0<=args.reflections<=1 and 0<=args.roughness<=1 and
            0<=args.strength<=2 and .1<=args.exposure<=5 and 0<=args.sky<=4 and
            .2<=args.depth_hz<=15 and .2<=args.proxy_hz<=10 and 1<=args.hz<=60):
        p.error("Invalid setting; use --help")
    if args.output and not (args.image or args.demo):p.error("--output requires --image or --demo")
    device=("cuda" if torch.cuda.is_available() else "cpu") if args.device=="auto" else args.device
    if device=="cuda" and not torch.cuda.is_available():raise RuntimeError("CUDA unavailable")
    torch.set_num_threads(2);cv2.setNumThreads(2)
    title="Lumen Vision Proxy 0.2 | 1 Full 2 Hybrid 3 Additive 4 Debug"
    print("Vision Proxy 0.2 | analytic primitive tracing on",device,flush=True)
    if args.demo:
        t=Tracer(demo_scene(),device)
        a=t.render(args.width,max(16,round(args.width*9/16)),args.fov,args.spp,args.bounces,args.reflections,args.sky)
        if not args.no_denoise:denoise(a)
        rgb=(a["debug"]**(1/2.2) if args.mode=="debug" else tone(a["full"],args.exposure))
        bgr=np.uint8(np.clip(rgb[:,:,::-1]*255,0,255))
        display(title,resize(bgr,960,540),args.output);return
    worker=DepthWorker(device,args.depth_size)
    capture=None;renderer=None
    try:
        if args.image:
            frame=cv2.imread(str(args.image))
            if frame is None:raise RuntimeError("Cannot open image")
            small=resize(frame,*size_for(frame,args.fit_width),cv2.INTER_AREA)
            deadline=time.monotonic()+300
            while not worker.ready and not worker.error and time.monotonic()<deadline:time.sleep(.1)
            if not worker.ready:raise RuntimeError(worker.error or "Depth model unavailable")
            worker.submit(small);deadline=time.monotonic()+120;dep=None
            while dep is None and not worker.error and time.monotonic()<deadline:
                dep=worker.get(small,120);time.sleep(.05)
            if dep is None:raise RuntimeError(worker.error or "Depth unavailable")
            a=make_result(frame,dep,args,device)
            if a is None:raise RuntimeError("No primitives could be fitted")
            display(title,compose(frame,a,args.mode,args),args.output);return
        from window_capture import GraphicsCapture
        capture=GraphicsCapture(args.window_title)
        renderer=RenderWorker(args,device)
        cv2.namedWindow(title,cv2.WINDOW_NORMAL);cv2.resizeWindow(title,960,540)
        print("Focus the selected game once. F8 comparison while game focused; 1-4 modes and Q in preview.",flush=True)
        stamp=time.monotonic();last_depth=-1e9;last_submit=-1e9;n=0
        mode=args.mode;enabled=True;status="waiting";a=None;last_frame=None
        while True:
            start=time.monotonic()
            if capture.key(0x77) and capture.hotkeys_allowed():enabled=not enabled
            frame=capture.read()
            if frame is not None:
                small=resize(frame,*size_for(frame,args.fit_width),cv2.INTER_AREA)
                if worker.ready and start-last_depth>=1/args.depth_hz:
                    worker.submit(small);last_depth=start
                dep=worker.get(small,.8)
                if enabled and dep is not None and start-last_submit>=1/args.proxy_hz and not renderer.busy:
                    renderer.submit(frame,dep);last_submit=start
                a=renderer.get()
                fresh=False
                if a is not None and a["source"].shape==frame.shape:
                    old=resize(a["source"],32,18).astype(np.float32)
                    cur=resize(frame,32,18).astype(np.float32)
                    fresh=start-a["stamp"]<max(1.0,min(3.,a["seconds"]*2+.4)) and np.abs(old-cur).mean()<25
                if enabled and fresh:
                    result=compose(frame,a,mode,args);status=mode
                else:
                    result=frame;status="original (comparison)" if not enabled else "original (waiting for current proxy)"
                cv2.imshow(title,result);last_frame=result;n+=1
            else:
                status="waiting for capture"
                if last_frame is not None:
                    blank=np.zeros_like(last_frame);cv2.putText(blank,status,(20,45),cv2.FONT_HERSHEY_SIMPLEX,1,(255,255,255),2)
                    cv2.imshow(title,blank);last_frame=None
            k=cv2.waitKey(1)&255
            if k in (ord("q"),27):break
            if ord("1")<=k<=ord("4"):
                mode=MODES[k-ord("1")];enabled=True;print("Mode:",mode,flush=True)
            if k==ord("c"):enabled=not enabled
            if cv2.getWindowProperty(title,cv2.WND_PROP_VISIBLE)<1:break
            if start-stamp>=1:
                detail=f"{a['count']} solids ({a['planes']} planes) | {a['emitters']} emitters | {a['coverage']*100:.0f}% matched | {a['seconds']*1000:.0f} ms proxy" if a else "no proxy yet"
                print(f"{status} | {n/(start-stamp):.1f} display cycles/s | {detail} | {renderer.error or worker.error or 'OK'}",flush=True)
                n=0;stamp=start
            time.sleep(max(0,1/args.hz-(time.monotonic()-start)))
    except KeyboardInterrupt:pass
    finally:
        if capture:capture.close()
        if renderer:renderer.close()
        worker.close();cv2.destroyAllWindows()

if __name__=="__main__":main()
