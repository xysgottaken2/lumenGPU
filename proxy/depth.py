import queue, threading, time
from pathlib import Path
import cv2
import numpy as np
import torch
from torch.nn import functional as F

def normalize_depth(x):
    import numpy as np
    x=np.asarray(x,dtype=np.float32)
    if not np.isfinite(x).all():return np.zeros_like(x)
    lo,hi=np.percentile(x,[5,95])
    if hi-lo<1e-6:return np.zeros_like(x)
    return np.clip((x-lo)/(hi-lo),0,1).astype(np.float32)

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

