"""Local neural relighting of the selected game window. No ray tracing at runtime."""
import argparse
import queue
import threading
import time
from pathlib import Path
import cv2
import numpy as np
import torch
from torch.nn import functional as F
from model import LNR, normalize_depth

ROOT=Path(__file__).resolve().parent
DEPTH_ID="depth-anything/Depth-Anything-V2-Small-hf"

def size_for(im,width,align=8):
    h,w=im.shape[:2]
    return (width,max(32,round(h/w*width/align)*align))

class DepthWorker:
    def __init__(self,device,size):
        self.device=device;self.size=size
        self.jobs=queue.Queue(maxsize=1)
        self.lock=threading.Lock();self.latest=None;self.error=None;self.ready=False
        self.stop=threading.Event()
        self.thread=threading.Thread(target=self.run,daemon=True)
        self.thread.start()
    def submit(self,bgr):
        try:self.jobs.put_nowait((time.monotonic(),bgr.copy()))
        except queue.Full:pass
    def run(self):
        try:
            from transformers import AutoImageProcessor,AutoModelForDepthEstimation
            processor=AutoImageProcessor.from_pretrained(DEPTH_ID,trust_remote_code=False)
            net=AutoModelForDepthEstimation.from_pretrained(DEPTH_ID,
                    use_safetensors=True,trust_remote_code=False).eval().to(self.device)
            self.ready=True
            print("Depth model ready:",self.device,flush=True)
            while not self.stop.is_set():
                try:stamp,bgr=self.jobs.get(timeout=.2)
                except queue.Empty:continue
                h,w=bgr.shape[:2]
                dims={"height":max(56,round(self.size*h/max(h,w)/14)*14),
                      "width":max(56,round(self.size*w/max(h,w)/14)*14)}
                rgb=cv2.cvtColor(bgr,cv2.COLOR_BGR2RGB)
                x=processor(images=rgb,size=dims,keep_aspect_ratio=False,return_tensors="pt")
                x={k:v.to(self.device) for k,v in x.items()}
                with torch.inference_mode(),torch.autocast("cuda",dtype=torch.float16,enabled=self.device=="cuda"):
                    d=net(**x).predicted_depth
                    d=F.interpolate(d.float().unsqueeze(1),size=(h,w),mode="bilinear",align_corners=False)[0,0]
                dep=normalize_depth(d.cpu().numpy())
                thumbnail=cv2.resize(bgr,(32,18),interpolation=cv2.INTER_AREA)
                with self.lock:self.latest=(stamp,dep,thumbnail)
        except Exception as e:
            self.error=str(e)
            print("Depth worker unavailable:",e,flush=True)
    def get(self,bgr,max_age):
        with self.lock:r=self.latest
        if r is None:return None
        stamp,dep,thumbnail=r
        if time.monotonic()-stamp>max_age:return None
        now=cv2.resize(bgr,(32,18),interpolation=cv2.INTER_AREA)
        if np.mean(np.abs(now.astype(np.float32)-thumbnail.astype(np.float32)))>32:return None
        return cv2.resize(dep,(bgr.shape[1],bgr.shape[0]),interpolation=cv2.INTER_LINEAR)
    def close(self):
        self.stop.set()
        self.thread.join(timeout=1.)

def load_model(path,device):
    if not path.is_file():raise RuntimeError("Missing trained lnr.pt. Download a successful CI artifact, not only source code.")
    ck=torch.load(path,map_location="cpu",weights_only=True)
    if ck.get("version")!=4:raise RuntimeError("Incompatible LNR model version")
    model=LNR().eval()
    model.load_state_dict(ck["model"],strict=True)
    return model.to(device)

def enhance(bgr,small,dep,model,device,strength,gains=(1.,1.,1.)):
    rgb=cv2.cvtColor(small,cv2.COLOR_BGR2RGB).astype(np.float32)/255.
    x=np.concatenate((rgb,dep[:,:,None]),2)
    x=torch.from_numpy(x.transpose(2,0,1).copy())[None].to(device)
    with torch.inference_mode(),torch.autocast("cuda",dtype=torch.float16,enabled=device=="cuda"):
        heads=model.components(x)[0].float()
        weights=heads.new_tensor(gains).view(3,1,1,1)
        delta=(heads*weights).sum(0).permute(1,2,0).cpu().numpy()
    if not np.isfinite(delta).all():return bgr.copy()
    delta=cv2.resize(delta[:,:,::-1],(bgr.shape[1],bgr.shape[0]),interpolation=cv2.INTER_LINEAR)
    return np.uint8(np.clip(bgr.astype(np.float32)+delta*255.*strength,0,255))

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--window-title",default="Roblox")
    p.add_argument("--weights",type=Path,default=ROOT/"lnr.pt")
    p.add_argument("--device",choices=["auto","cuda","cpu"],default="auto")
    p.add_argument("--width",type=int,choices=[128,192,256,320,384],default=256)
    p.add_argument("--depth-size",type=int,choices=[196,280,392],default=280)
    p.add_argument("--depth-hz",type=float,default=4.)
    p.add_argument("--hz",type=float,default=30.)
    p.add_argument("--strength",type=float,default=1.)
    p.add_argument("--direct",type=float,default=1.)
    p.add_argument("--gi",type=float,default=1.)
    p.add_argument("--color-bleed",type=float,default=1.,help="Relative gain of learned GI chroma")
    p.add_argument("--reflections",type=float,default=0.,help="Compatibility flag; V0.4 preserves original reflections")
    p.add_argument("--image",type=Path,help="Test on an explicitly supplied local still image")
    p.add_argument("--output",type=Path,help="Write still-image result only")
    args=p.parse_args()
    if not 0<=args.strength<=1 or not 1<=args.depth_hz<=15 or not 1<=args.hz<=60:p.error("strength 0-1, depth Hz 1-15, output Hz 1-60")
    gains=(args.direct,args.gi,args.gi*args.color_bleed)
    if args.reflections!=0:print("V0.4 does not predict reflections; flag ignored.",flush=True)
    if not all(0<=g<=2 for g in (args.direct,args.gi,args.color_bleed)):p.error("component gains must be 0-2")
    if args.output and not args.image:p.error("--output requires --image")
    device=("cuda" if torch.cuda.is_available() else "cpu") if args.device=="auto" else args.device
    if device=="cuda" and not torch.cuda.is_available():raise RuntimeError("CUDA not available")
    torch.set_num_threads(2);cv2.setNumThreads(2)
    model=load_model(args.weights,device)
    print("LNR v0.4 | inference:",device,flush=True)
    worker=DepthWorker(device,args.depth_size)
    capture=None
    title="Lumen Neural Rendering 0.4 - F8 comparison / Q exit"
    try:
        if args.image:
            frame=cv2.imread(str(args.image))
            if frame is None:raise RuntimeError("Cannot open image")
            small=cv2.resize(frame,size_for(frame,args.width),interpolation=cv2.INTER_AREA)
            deadline=time.monotonic()+300
            while not worker.ready and not worker.error and time.monotonic()<deadline:time.sleep(.1)
            if not worker.ready:raise RuntimeError(worker.error or "Depth initialization timed out")
            worker.submit(small)
            deadline=time.monotonic()+120
            dep=None
            while dep is None and time.monotonic()<deadline and not worker.error:
                dep=worker.get(small,120);time.sleep(.05)
            if dep is None:raise RuntimeError(worker.error or "No depth result")
            result=enhance(frame,small,dep,model,device,args.strength,gains)
            if args.output:
                if not cv2.imwrite(str(args.output),result):raise RuntimeError("Could not write output")
            else:
                cv2.imshow(title,np.concatenate((frame,result),axis=1));cv2.waitKey(0)
            return
        from window_capture import GraphicsCapture
        capture=GraphicsCapture(args.window_title)
        print("Focus the selected game window once. Keep it unminimized. F8 while game focused toggles original/enhanced.",flush=True)
        cv2.namedWindow(title,cv2.WINDOW_NORMAL)
        cv2.resizeWindow(title,960,540)
        stamp=time.monotonic();last_depth=-1e9;last_frame=None;n=0;enabled=True;status="waiting"
        while True:
            start=time.monotonic()
            if capture.key(0x77) and capture.hotkeys_allowed():enabled=not enabled;print("Neural relighting enabled" if enabled else "Original comparison enabled",flush=True)
            frame=capture.read()
            if frame is not None:
                small=cv2.resize(frame,size_for(frame,args.width),interpolation=cv2.INTER_AREA)
                if worker.ready and start-last_depth>=1/args.depth_hz:
                    worker.submit(small);last_depth=start
                dep=worker.get(small,.8) if enabled else None
                # Missing, stale or incompatible depth: show original live pixels.
                if dep is None:
                    result=frame;status="original / waiting for current depth" if enabled else "comparison"
                else:
                    result=enhance(frame,small,dep,model,device,args.strength,gains);status="neural relighting"
                cv2.imshow(title,result);last_frame=result;n+=1
            else:
                # Never feed desktop or our own output back into the model.
                status="waiting for captured window"
                if last_frame is not None:
                    blank=np.zeros_like(last_frame)
                    cv2.putText(blank,"Waiting for game capture",(20,45),cv2.FONT_HERSHEY_SIMPLEX,1,(255,255,255),2)
                    cv2.imshow(title,blank);last_frame=None
            k=cv2.waitKey(1)&255
            if k in (ord("q"),27):break
            if cv2.getWindowProperty(title,cv2.WND_PROP_VISIBLE)<1:break
            if start-stamp>=1:
                print(f"{status} | displayed {n/(start-stamp):.1f} cycles/s | {worker.error or 'depth worker OK'}",flush=True)
                n=0;stamp=start
            time.sleep(max(0,1/args.hz-(time.monotonic()-start)))
    except KeyboardInterrupt:pass
    finally:
        if capture:capture.close()
        worker.close();cv2.destroyAllWindows()
if __name__=="__main__":main()
