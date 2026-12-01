"""Lumen Vision Hybrid preview: ordinary visible-screen pixels -> persistent DXR triangles."""
import argparse
import time
import threading
import queue
from pathlib import Path
import numpy as np
import cv2
import requests
from tracking import seeds,relocalize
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

def clone_bridge(enabled):
    # Sessions are owned by individual workers; no shared requests.Session.
    b=Bridge(False);b.enabled=enabled
    return b

class Publisher:
    """Latest-state camera sender, independent of inference/mesh serialization."""
    def __init__(self,enabled,fov):
        self.bridge=clone_bridge(enabled);self.fov=fov
        self.lock=threading.Lock();self.event=threading.Event();self.stop=threading.Event()
        self.latest=None;self.rev=0;self.sent=-1;self.hz=0;self.error=None
        self.thread=threading.Thread(target=self.run,daemon=True);self.thread.start()
    def publish(self,R,C,parts,revision):
        with self.lock:self.latest=(R.copy(),C.copy(),list(parts),revision)
        self.event.set()
    def run(self):
        n=0;stamp=time.monotonic()
        while not self.stop.is_set():
            if not self.event.wait(.2):continue
            self.event.clear()
            with self.lock:item=self.latest
            if item is None:continue
            R,C,parts,rev=item
            try:
                self.bridge.update(R,C,self.fov,parts if rev!=self.sent else None)
                self.sent=rev;n+=1;self.error=None
            except Exception as e:
                self.error=str(e)
                self.stop.wait(.2)
                self.event.set()
            now=time.monotonic()
            if now-stamp>=1:
                self.hz=n/(now-stamp);n=0;stamp=now
    def close(self):
        self.stop.set();self.event.set();self.thread.join(timeout=3)

class Reconstruction:
    """One in-flight keyframe; immutable result tied to a map generation."""
    def __init__(self,model,enabled,args):
        self.model=model;self.bridge=clone_bridge(enabled);self.args=args
        self.jobs=queue.Queue(maxsize=1);self.results=queue.Queue()
        self.busy=False;self.slot=0;self.vertices=0
        self.thread=threading.Thread(target=self.run,daemon=True);self.thread.start()
    def submit(self,item):
        if self.busy:return False
        self.busy=True;self.jobs.put_nowait(item);return True
    def poll(self):
        try:r=self.results.get_nowait()
        except queue.Empty:return None
        self.busy=False;return r
    def run(self):
        while True:
            job=self.jobs.get()
            if job is None:return
            gen,im,K,R,C,xy,z,initial=job
            t=time.monotonic()
            try:
                raw=self.model(im)
                inv=inverse_depth(raw) if initial else align_inverse(raw,xy,z)
                if inv is None:raise ValueError("depth scale alignment rejected")
                depth=1/inv
                tri,uv=mesh(depth,K,self.args.grid)
                if len(tri)<24:raise ValueError("not enough valid triangles")
                if self.slot>=120 or self.vertices+len(tri)*3>1400000:
                    raise OverflowError("immutable session resource budget reached; restart Vision and bridge")
                tex=albedo(im,not self.args.raw_colors)
                # Do not bake the entire desktop. HUD within the game is still approximate.
                # Allocate once even if an upload fails: immutable server IDs must never be reused.
                self.slot+=1;slot=self.slot;mid=100000+slot
                self.vertices+=len(tri)*3
                self.bridge.add(mid,slot,tri,uv,tex)
                self.results.put(dict(gen=gen,im=im,R=R,C=C,depth=depth,
                    tri=tri,uv=uv,tex=tex,part=part_packet(R,C,mid,slot),
                    seconds=time.monotonic()-t,initial=initial))
            except Exception as e:
                self.results.put(dict(gen=gen,error=str(e),full=isinstance(e,OverflowError)))
    def close(self):
        try:self.jobs.put_nowait(None)
        except queue.Full:pass

def overlap(old,new):
    # Coarse view replacement, not full multi-view fusion or dynamic segmentation.
    distance=np.linalg.norm(old["C"]-new["C"])
    angle=rotation_degrees(old["R"].T@new["R"])
    return distance<1.4 and angle<27

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--window-title",default="Roblox",help="Exact foreground window title")
    p.add_argument("--video",help="Local permitted gameplay recording")
    p.add_argument("--foreground-capture",action="store_true",help="Explicit fallback: only visible foreground client area")
    p.add_argument("--offline",action="store_true")
    p.add_argument("--export",type=Path)
    p.add_argument("--device",choices=["auto","cuda","cpu"],default="auto")
    p.add_argument("--model-size",type=int,choices=[280,392,518],default=280)
    p.add_argument("--grid",type=int,choices=[48,64,80,96],default=64)
    p.add_argument("--width",type=int,choices=[480,640,800],default=480)
    p.add_argument("--fov",type=float,default=70)
    p.add_argument("--hz",type=float,default=24)
    p.add_argument("--keyframes",type=int,default=8)
    p.add_argument("--keyframe-seconds",type=float,default=.7)
    p.add_argument("--raw-colors",action="store_true")
    args=p.parse_args()
    if not 30<=args.fov<=110 or not 1<=args.hz<=60 or not 1<=args.keyframes<=24 or args.keyframe_seconds<.3:
        p.error("FOV 30–110, Hz 1–60, keyframes 1–24, interval >= .3")
    Bridge(not args.offline)
    cv2.setNumThreads(2)
    model=Depth(args.device,args.model_size)
    sender=Publisher(not args.offline,args.fov)
    worker=Reconstruction(model,not args.offline,args)
    orb=cv2.ORB_create(nfeatures=1200,fastThreshold=12)
    capture=None;video=None
    if args.video:
        video=cv2.VideoCapture(args.video)
        if not video.isOpened():raise RuntimeError("Cannot open video")
    else:
        from window_capture import WindowCapture,GraphicsCapture
        capture=WindowCapture(args.window_title) if args.foreground_capture else GraphicsCapture(args.window_title)
        print("Focus the selected game once. F8 pause/resume; F9 reset while game focused.",flush=True)
    gen=0;rev=0;flow=None;ref=None;active=[];K=None;shape=None
    R=IDENTITY.copy();C=np.zeros(3)
    last_key=-1e9;last_good=0.;last_log=0.;last_infer=0.;last_submit=-1e9
    paused=False;full=False;need_initial=True;status="waiting";was_visible=False
    tracks=0;frames_seen=0;rate_stamp=time.monotonic()
    def reset(reason):
        nonlocal gen,rev,flow,ref,active,R,C,last_key,last_good,need_initial,last_submit
        gen+=1;rev+=1;flow=None;ref=None;active=[]
        R=IDENTITY.copy();C=np.zeros(3)
        last_key=-1e9;last_good=0.;last_submit=-1e9;need_initial=True
        sender.publish(R,C,[],rev)
        print("Map reset:",reason,flush=True)
    try:
        while True:
            start=time.monotonic()
            original=None
            if video is not None:
                ok,original=video.read()
                if not ok:break
            else:
                original=capture.read()
                # Poll edges while unfocused too, but only act in the selected window.
                toggle=capture.key(0x77);clear=capture.key(0x78)
                if capture.hotkeys_allowed():
                    if toggle:
                        paused=not paused
                        print("Paused" if paused else "Resumed",flush=True)
                    if clear:reset("F9")
            if original is None or paused:
                # Drain a result later, but never acquire desktop pixels or advance a paused scene.
                if start-last_log>1:
                    print("Paused" if paused else "Waiting for game capture frames (focus game once; do not minimize)",flush=True);last_log=start
                was_visible=False
                time.sleep(.05);continue
            if not was_visible:
                # A focus change may have skipped substantial motion; attempt relocalization.
                flow=None
                was_visible=True
            h,w=original.shape[:2]
            bgr=cv2.resize(original,(args.width,max(64,round(h*args.width/w))),interpolation=cv2.INTER_AREA)
            h,w=bgr.shape[:2]
            if shape!=(h,w):
                if shape is not None:reset("capture dimensions changed")
                shape=(h,w);K=intrinsics(w,h,args.fov)
            frames_seen+=1
            result=worker.poll()
            if result is not None and result["gen"]==gen:
                if "error" in result:
                    full=result["full"]
                    print("Reconstruction:",result["error"],flush=True)
                    if full:status="resource budget reached"
                else:
                    last_infer=result["seconds"]
                    pts,desc=features(result["im"],orb)
                    new_ref=Keyframe(result["R"],result["C"],result["depth"],pts,desc)
                    # Retain prior viewpoints, replace near-duplicate views and cap the active map.
                    active=[q for q in active if not overlap(q,result)]
                    active.append(result);active=active[-args.keyframes:]
                    rev+=1;ref=new_ref
                    candidate=seeds(result["im"],result["depth"],K,result["R"],result["C"])
                    found=None
                    if candidate is not None:
                        try:found=candidate.step(bgr,K)
                        except cv2.error:found=None
                    if found is None:
                        try:candidate=relocalize(new_ref,bgr,K,orb)
                        except cv2.error:candidate=None
                    if candidate is not None and (found is not None or candidate.g.shape==(h,w)):
                        flow=candidate;R=flow.R;C=flow.C;last_good=start
                    elif need_initial:
                        # Render the new depth snapshot immediately; tracking may recover next frame.
                        R=result["R"];C=result["C"];flow=None;last_good=start
                    need_initial=False;last_key=start
                    sender.publish(R,C,[q["part"] for q in active],rev)
                    print(f"Mesh ready | active={len(active)} session={worker.slot}/120 | inference+upload={last_infer*1000:.0f}ms",flush=True)
            inliers=0
            if not need_initial:
                found=None
                if flow is not None:
                    try:found=flow.step(bgr,K)
                    except cv2.error:found=None
                if found is None and ref is not None:
                    try:
                        candidate=relocalize(ref,bgr,K,orb)
                        if candidate is not None:
                            flow=candidate
                            found=(flow.R,flow.C,flow.pts,flow.z(),len(flow.pts))
                    except cv2.error:pass
                if found is not None:
                    R,C,xy,z,inliers=found
                    last_good=start;tracks+=1;status="TRACKING"
                    sender.publish(R,C,[q["part"] for q in active],rev)
                    move=np.linalg.norm(C-ref.C) if ref is not None else 0
                    turn=rotation_degrees(ref.R.T@R) if ref is not None else 0
                    if not full and not worker.busy and start-last_key>=args.keyframe_seconds and start-last_submit>=args.keyframe_seconds and (move>.18 or turn>6 or inliers<100):
                        worker.submit((gen,bgr.copy(),K.copy(),R.copy(),C.copy(),xy.copy(),z.copy(),False))
                        last_submit=start
                else:
                    status="RELOCALIZING"
                    if start-last_good>.8 and not full:
                        reset("tracking lost > 0.8 s; starting a new local map")
            if need_initial:
                status="INITIALIZING" if not full else "RESOURCE LIMIT"
                if not full and not worker.busy and start-last_submit>=.5:
                    worker.submit((gen,bgr.copy(),K.copy(),R.copy(),C.copy(),None,None,True));last_submit=start
            if start-last_log>=1:
                elapsed=max(.001,start-rate_stamp)
                print(f"{status} | capture {frames_seen/elapsed:.1f} Hz | tracked {tracks/elapsed:.1f} Hz | sent {sender.hz:.1f} Hz | inliers {inliers} | mesh busy {worker.busy} | {sender.error or 'bridge OK'}",flush=True)
                frames_seen=0;tracks=0;rate_stamp=start;last_log=start
            time.sleep(max(0,1/args.hz-(time.monotonic()-start)))
        # Offline short clips: allow the last in-flight result to be exported.
        if video is not None and worker.busy:
            deadline=time.monotonic()+30
            while time.monotonic()<deadline:
                q=worker.poll()
                if q is not None:
                    if q["gen"]==gen and "part" in q:
                        active=[x for x in active if not overlap(x,q)]+[q]
                        active=active[-args.keyframes:]
                    break
                time.sleep(.05)
    except KeyboardInterrupt:
        print("Capture stopped",flush=True)
    finally:
        if capture:capture.close()
        if video:video.release()
        sender.close();worker.close()
        if args.export:export_ply(args.export,[(q["tri"],q["uv"],q["R"],q["C"],q["tex"]) for q in active])

if __name__=="__main__":
    main()
