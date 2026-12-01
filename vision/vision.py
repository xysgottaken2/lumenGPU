"""Lumen Vision Hybrid preview: ordinary visible-screen pixels -> persistent DXR triangles."""
import argparse
import time
from pathlib import Path
import numpy as np
import cv2
import requests
from geometry import (IDENTITY,D,Keyframe,intrinsics,features,track,mesh,new_faces,
                      inverse_depth,align_inverse,camera_packet,mesh_packet,
                      part_packet,rotation_degrees)

MODEL="depth-anything/Depth-Anything-V2-Small-hf"
BASE="http://127.0.0.1:8765"

class Depth:
    def __init__(self,device,size):
        import torch
        from transformers import AutoImageProcessor,AutoModelForDepthEstimation
        self.torch=torch
        self.device="cuda" if device=="auto" and torch.cuda.is_available() else ("cpu" if device=="auto" else device)
        if self.device=="cuda" and not torch.cuda.is_available():
            raise RuntimeError("CUDA unavailable. Run Setup-Vision.bat with a compatible NVIDIA driver, or use --device cpu.")
        self.processor=AutoImageProcessor.from_pretrained(MODEL,trust_remote_code=False)
        self.model=AutoModelForDepthEstimation.from_pretrained(
            MODEL,trust_remote_code=False,use_safetensors=True).eval().to(self.device)
        self.size=size
        print("Neural depth device:",self.device,flush=True)

    def __call__(self,bgr):
        t=self.torch
        h,w=bgr.shape[:2]
        size={"height":max(56,round(self.size*h/max(h,w)/14)*14),
              "width":max(56,round(self.size*w/max(h,w)/14)*14)}
        rgb=cv2.cvtColor(bgr,cv2.COLOR_BGR2RGB)
        inputs=self.processor(images=rgb,size=size,keep_aspect_ratio=False,return_tensors="pt")
        inputs={k:v.to(self.device) for k,v in inputs.items()}
        with t.inference_mode():
            with t.autocast("cuda",dtype=t.float16,enabled=self.device=="cuda"):
                pred=self.model(**inputs).predicted_depth
            pred=t.nn.functional.interpolate(pred.float().unsqueeze(1),size=(h,w),
                mode="bilinear",align_corners=False)[0,0]
        out=pred.cpu().numpy()
        if not np.isfinite(out).all(): raise RuntimeError("Invalid neural depth output")
        return out

class Bridge:
    def __init__(self,enabled):
        self.enabled=enabled
        self.session=requests.Session()
        self.session.trust_env=False
        if enabled:
            state=self.session.get(BASE+"/api/state",timeout=3)
            state.raise_for_status()
            if state.json().get("seq",0)!=0:
                raise RuntimeError("Bridge already has a scene. Restart with --vision; do not share with other exporters.")
    def post(self,path,**kw):
        if not self.enabled:return
        r=self.session.post(BASE+path,timeout=8,**kw)
        if r.status_code!=204:
            raise RuntimeError(f"{path}: HTTP {r.status_code}: {r.text[:300]}")
    def add(self,mid,slot,tri,uv,texture):
        self.post("/api/mesh",json=mesh_packet(tri,uv,mid))
        ok,png=cv2.imencode(".png",texture)
        if not ok:raise RuntimeError("PNG encoding failed")
        self.post("/api/vision/texture?id="+str(slot),data=png.tobytes(),
                  headers={"Content-Type":"image/png"})
    def update(self,R,C,fov,parts=None):
        data=dict(camera=camera_packet(R,C,fov),sun=[.4,.8,.4472135955],
                  environment=dict(clock=12,sunSize=11,brightness=2,celestial=True))
        if parts is not None:data.update(parts=parts,avatar=[],character=[],lights=[],hud=[])
        self.post("/api/update",json=data)

def albedo(bgr,correct):
    tex=cv2.resize(bgr,(512,512),interpolation=cv2.INTER_AREA)
    if not correct:return tex
    # Bounded approximate illumination normalization, NOT true inverse rendering.
    rgb=tex.astype(np.float32)/255
    l=cv2.cvtColor(rgb,cv2.COLOR_BGR2GRAY)
    broad=cv2.GaussianBlur(l,(0,0),12)
    gain=np.clip(np.power((.15+broad)/(.15+l),.35),.75,1.35)
    return np.uint8(np.clip(rgb*gain[:,:,None],0,1)*255)

def export_ply(path,chunks):
    # Explicit user opt-in. Contains colors sampled from captured pixels.
    if not chunks:return
    verts=[];colors=[]
    for tri,uv,R,C,tex in chunks:
        v=(tri.reshape(-1,3)@R.T+C)@D
        px=np.rint(uv.reshape(-1,2)*511).astype(int).clip(0,511)
        rgb=tex[px[:,1],px[:,0],::-1]
        verts.append(v);colors.append(rgb)
    v=np.concatenate(verts);c=np.concatenate(colors)
    with open(path,"w",encoding="ascii") as f:
        f.write(f"ply\nformat ascii 1.0\nelement vertex {len(v)}\nproperty float x\nproperty float y\nproperty float z\nproperty uchar red\nproperty uchar green\nproperty uchar blue\nelement face {len(v)//3}\nproperty list uchar int vertex_indices\nend_header\n")
        np.savetxt(f,np.column_stack((v,c)),fmt="%.6f %.6f %.6f %d %d %d")
        for i in range(0,len(v),3):f.write(f"3 {i} {i+1} {i+2}\n")
    print("Saved explicitly requested mesh:",path,flush=True)

def frames(args):
    if args.video:
        cap=cv2.VideoCapture(args.video)
        if not cap.isOpened():raise RuntimeError("Cannot open video")
        try:
            while True:
                ok,bgr=cap.read()
                if not ok:break
                yield bgr
        finally:cap.release()
    else:
        import mss
        with mss.mss() as sct:
            if args.list:
                for i,m in enumerate(sct.monitors):print(i,m)
                return
            if not 1<=args.monitor<len(sct.monitors):raise ValueError("Invalid monitor. Use --list.")
            m=dict(sct.monitors[args.monitor])
            if args.crop:
                x,y,w,h=args.crop
                if min(x,y)<0 or min(w,h)<64 or x+w>m["width"] or y+h>m["height"]:
                    raise ValueError("Crop outside selected monitor")
                m.update(left=m["left"]+x,top=m["top"]+y,width=w,height=h)
            print("Capturing selected visible region",m,"in 5 seconds. Switch to the game. Ctrl+C stops.",flush=True)
            time.sleep(5)
            while True:
                yield np.array(sct.grab(m))[:,:,:3].copy()

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--monitor",type=int,default=1)
    p.add_argument("--list",action="store_true")
    p.add_argument("--crop",type=int,nargs=4,metavar=("X","Y","W","H"))
    p.add_argument("--video",help="Local, authorized gameplay recording instead of monitor")
    p.add_argument("--offline",action="store_true",help="Reconstruct without DXR bridge")
    p.add_argument("--export",type=Path,help="Explicitly save colored PLY on exit")
    p.add_argument("--device",choices=["auto","cuda","cpu"],default="auto")
    p.add_argument("--model-size",type=int,choices=[280,392,518],default=392)
    p.add_argument("--grid",type=int,choices=[64,80,96],default=96)
    p.add_argument("--width",type=int,choices=[480,640,800],default=640)
    p.add_argument("--fov",type=float,default=70)
    p.add_argument("--hz",type=float,default=12)
    p.add_argument("--keyframes",type=int,default=18)
    p.add_argument("--keyframe-seconds",type=float,default=.65)
    p.add_argument("--raw-colors",action="store_true")
    args=p.parse_args()
    if args.list:
        for _ in frames(args):pass
        return
    if not 30<=args.fov<=110 or not 1<=args.hz<=30 or not 1<=args.keyframes<=24 or args.keyframe_seconds<.25:
        p.error("FOV 30–110, Hz 1–30, keyframes 1–24, keyframe interval >= .25")
    bridge=Bridge(not args.offline)
    model=Depth(args.device,args.model_size)
    orb=cv2.ORB_create(nfeatures=1800,fastThreshold=12)
    ref=None;K=None;occupied=set();parts=[];chunks=[]
    vertex_count=0;last_key=-1e9;last_log=0;good=0;lost=0
    frame_shape=None
    try:
        for original in frames(args):
            start=time.monotonic()
            h,w=original.shape[:2]
            bgr=cv2.resize(original,(args.width,max(64,round(h*args.width/w))),interpolation=cv2.INTER_AREA)
            h,w=bgr.shape[:2]
            if K is None:
                K=intrinsics(w,h,args.fov);frame_shape=(h,w)
            if frame_shape!=(h,w):raise RuntimeError("Input dimensions changed; restart the reconstruction.")
            pts,desc=features(bgr,orb)
            if ref is None:
                if desc is None or len(pts)<30:
                    print("Need more visual features before initialization",flush=True);time.sleep(.15);continue
                R,C=IDENTITY.copy(),np.zeros(3)
                raw=model(bgr);depth=1/inverse_depth(raw)
                add=True;inliers=0
            else:
                found=track(ref,pts,desc,K)
                if found is None:
                    lost+=1
                    if start-last_log>1:
                        print("Tracking lost: retaining last good camera and mesh. Return to a known view or restart.",flush=True);last_log=start
                    time.sleep(.05);continue
                R,C,xy,z,inliers=found
                good+=1
                move=np.linalg.norm(C-ref.C)
                turn=rotation_degrees(ref.R.T@R)
                add=(len(parts)<args.keyframes and start-last_key>=args.keyframe_seconds
                     and (move>.25 or turn>8))
                if add:
                    raw=model(bgr)
                    inv=align_inverse(raw,xy,z)
                    if inv is None:
                        add=False
                    else:
                        depth=1/inv
            changed=False
            if add:
                tri,uv=mesh(depth,K,args.grid)
                tri,uv,keys=new_faces(tri,uv,R,C,occupied)
                if len(tri)*3+vertex_count>1400000:
                    print("Vertex budget reached; restart to extend scene.",flush=True)
                    add=False
                elif len(tri)>=24:
                    slot=len(parts)+1;mid=100000+slot
                    texture=albedo(bgr,not args.raw_colors)
                    bridge.add(mid,slot,tri,uv,texture)
                    parts.append(part_packet(R,C,mid,slot))
                    if args.export:chunks.append((tri.copy(),uv.copy(),R.copy(),C.copy(),texture.copy()))
                    occupied.update(keys)
                    vertex_count+=len(tri)*3
                    changed=True
                    print(f"Keyframe {slot}/{args.keyframes}: +{len(tri)} triangles | {vertex_count//3} persistent triangles",flush=True)
                # Refresh reference on aligned depth even if all triangles were duplicates.
                if add:
                    ref=Keyframe(R.copy(),C.copy(),depth,pts,desc)
                    last_key=start
            if ref is None:continue
            bridge.update(R,C,args.fov,parts if changed else None)
            if start-last_log>1:
                print(f"Tracking inliers={inliers} | tracked={good} lost={lost} | meshes={len(parts)} | cycle={time.monotonic()-start:.3f}s",flush=True)
                last_log=start
            if len(parts)>=args.keyframes:
                # No immutable-slot eviction in this preview. Existing map remains active.
                pass
            time.sleep(max(0,1/args.hz-(time.monotonic()-start)))
    except KeyboardInterrupt:
        print("Capture stopped.",flush=True)
    finally:
        if args.export:export_ply(args.export,chunks)

if __name__=="__main__":
    main()
