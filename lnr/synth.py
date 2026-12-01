"""CPU-only synthetic paired rendering. Analytic shapes, direct-lit baseline and
Monte Carlo diffuse/specular path tracing with actual 3D visibility.
Training only; never imported by the live renderer."""
import numpy as np
from model import normalize_depth

EPS=1e-4
def unit(v):
    return v/np.maximum(np.linalg.norm(v,axis=-1,keepdims=True),1e-8)
def sky(d,scene):
    t=np.clip(d[:,1:2]*.7+.4,0,1)
    return (.24+.76*t)*scene["sky"]
def intersect(o,d,scene,textured=True):
    n=len(d);t=np.full(n,1e6,np.float32)
    normal=np.zeros((n,3),np.float32);color=np.zeros_like(normal)
    mirror=np.zeros(n,np.float32)
    emitter=np.zeros_like(normal)
    material=np.full(n,-1,np.int32)
    # Plane and finite AABBs / spheres.
    q=np.divide(-o[:,1],d[:,1],out=np.full(n,1e6,np.float32),where=np.abs(d[:,1])>EPS)
    hit=(q>EPS)&(q<t)
    t[hit]=q[hit];normal[hit]=[0,1,0];color[hit]=scene["floor"]
    for index,(kind,p,s,c,m) in enumerate(scene["objects"]):
        if kind=="sphere":
            v=o-p;half=(v*d).sum(1);disc=half*half-(v*v).sum(1)+s[0]**2
            root=np.sqrt(np.maximum(0,disc));q=-half-root
            q=np.where(q>EPS,q,-half+root)
            good=(disc>=0)&(q>EPS)&(q<t)
            if good.any():
                normal[good]=unit(o[good]+d[good]*q[good,None]-p)
        else:
            safe=np.where(np.abs(d)<1e-7,np.where(d<0,-1e-7,1e-7),d)
            lo=(p-s-o)/safe;hi=(p+s-o)/safe
            near=np.minimum(lo,hi);far=np.maximum(lo,hi)
            a=near.max(1);b=far.min(1)
            q=np.where(a>EPS,a,b)
            good=(b>=np.maximum(a,EPS))&(q>EPS)&(q<t)
            if good.any():
                idx=np.where(good)[0];axis=np.argmax(near[idx],axis=1)
                inside=a[idx]<=EPS
                axis[inside]=np.argmin(far[idx][inside],axis=1)
                normal[idx]=0
                normal[idx,axis]=np.where(inside,1,-1)*np.sign(d[idx,axis])
        t[good]=q[good];color[good]=c;mirror[good]=m;material[good]=index
        emitter[good]=scene["emission"].get(index,0)
    # Procedural texture in world coordinates, identical across all bounces.
    if textured:
        hit=t<1e5
        p=o[hit]+d[hit]*t[hit,None]
        ids=material[hit]
        freq=scene["texture_freq"]
        tile=(np.floor(p[:,0]*freq)+np.floor(p[:,1]*freq)+np.floor(p[:,2]*freq))%2
        grain=.5+.5*np.sin(p[:,0]*31.7+np.sin(p[:,2]*19.1)+p[:,1]*23.3)
        mask=np.isin(ids,scene["textured"]) & (emitter[hit].max(1)==0)
        factor=np.where(mask,1-scene["texture_strength"]*(.65*tile+.35*grain),1)
        color[hit]*=factor[:,None]
    return t,normal,color,mirror,emitter

def scene_for(seed):
    rng=np.random.default_rng(seed)
    def v(x):return np.asarray(x,np.float32)
    def col():return v(rng.uniform(.12,.88,3))
    def neutral():return np.full(3,rng.uniform(.42,.88),np.float32)
    objects=[];emission={};lamps=[]
    def add(kind,p,s,c,m=0.):
        objects.append((kind,v(p),v(s),v(c),float(m)))
        return len(objects)-1
    def lamp(p,s,axis,sign,color,power):
        e=v(color)*power
        idx=add("box",p,s,color)
        emission[idx]=e
        n=np.zeros(3,np.float32);n[axis]=sign
        center=v(p)+n*v(s)[axis]
        axes=[a for a in range(3) if a!=axis]
        lamps.append((center,v(s)[axes],axes,n,e))
    mode=int(rng.choice([0,1,2,3,4],p=[.15,.15,.15,.15,.40]))
    indoor=mode!=0
    # Randomized Cornell-like rooms, emissive galleries, open courtyards.
    for j in range(int(rng.integers(2,5) if mode==4 else rng.integers(4,8))):
        x,z=rng.uniform([-2.8,-2.8],[2.8,2.8])
        s=v(rng.uniform(.35,1.05,3))
        kind="sphere" if rng.random()<.35 else "box"
        if kind=="sphere":s[:]=s[0]
        add(kind,[x,s[1],z],s,neutral() if rng.random()<.55 else col(),
            rng.choice([0,0,0,0,.15]))
    if indoor:
        add("box",[0,2,-4.2],[4.2,2,.15],neutral() if mode==2 else col())
        add("box",[-4.2,2,0],[.15,2,4.2],v([.8,.08,.08]) if mode==1 else col())
        add("box",[4.2,2,0],[.15,2,4.2],v([.08,.8,.12]) if mode==1 else col())
        add("box",[0,4.1,0],[4.2,.12,4.2],neutral())
        lamp([0,3.88,-.8],[rng.uniform(.6,1.4),.06,rng.uniform(.5,1.3)],1,-1,
             v(rng.uniform(.65,1.,3)),rng.uniform(3,9))
    if mode in (2,3,4):
        color=v(rng.choice([[1,.05,.06],[.06,1,.1],[.08,.25,1],[1,.45,.05]]))
        lamp([-3.93,1.7,-1.3],[.065,1.15,1.4],0,1,color,rng.uniform(3,9))
        if mode in (3,4):
            lamp([3.93,1.9,-1.8],[.065,1.2,1.3],0,-1,v(rng.choice([[.08,.65,1],[1,.05,.06],[.06,1,.1],[1,.45,.05]])),rng.uniform(3,7))
    if mode==4:
        # Saturated large panels and neutral receivers; random colors and positioning.
        lamp([0,1.8,-3.98],[2.6,1.55,.055],2,1,
             v(rng.choice([[1,.025,.03],[.03,1,.06],[.04,.15,1]])),rng.uniform(3,8))
        add("box",[-1.45,1.1,-.9],[.55,1.1,.55],neutral())
        add("sphere",[.2,.65,-.5],[.65,.65,.65],neutral(),0.)
        add("box",[1.65,.95,-1.2],[.52,.95,.65],neutral())
    if not indoor and rng.random()<.4:
        add("box",[0,1.5,-4.2],[4.2,1.5,.15],col())
    a=rng.uniform(-.44,.44) if indoor else rng.uniform(-1.3,1.3)
    dist=rng.uniform(4.5,6.6) if indoor else rng.uniform(5.5,8.5)
    eye=v([dist*np.sin(a),rng.uniform(1.3,2.8) if indoor else rng.uniform(1.6,4.5),dist*np.cos(a)])
    look=v([rng.uniform(-.6,.6),rng.uniform(.9,1.9),rng.uniform(-1.5,-.3)])
    sun=unit(v([rng.uniform(-1,1),rng.uniform(.35,1),rng.uniform(-1,1)]))
    return dict(objects=objects,emission=emission,lamps=lamps,mode=mode,
                floor=neutral() if indoor else col(),eye=eye,look=look,sun=sun,
                sky=v(rng.uniform(.35,.95,3))*(.28 if indoor else 1.),
                power=v(rng.uniform(.9,2.8,3))*(.3 if indoor else 1.),
                ambient=float(rng.uniform(.10,.42)),exposure=float(rng.uniform(.65,1.6)),
                tone=float(rng.uniform(0,1)),local_strength=float(rng.uniform(.0,.5)),
                fov=float(rng.uniform(.50,.80)),texture_freq=float(rng.uniform(.6,3)),
                texture_strength=float(rng.uniform(.1,.35)),
                textured=[i for i in range(-1,len(objects)) if rng.random()<.55])

def direct(p,n,scene,rng=None):
    # Baseline sharp sun; reference sampled finite-angle sun plus area-light NEE.
    d=np.broadcast_to(scene["sun"],p.shape)
    if rng is not None and scene["mode"]==0:
        d=unit(d+rng.normal(0,.035,p.shape).astype(np.float32))
    nd=np.maximum((n*d).sum(1),0)
    vis=intersect(p+n*EPS*8,d,scene,False)[0]>=1e5
    result=nd[:,None]*vis[:,None]*scene["power"]
    lamps=scene["lamps"]
    if not lamps:return result
    # Uniformly choose a light and a point on its emitting face per sample.
    if rng is None:
        # Raster-like coarse unshadowed local lighting: lacks occlusion and bounce.
        for center,extent,axes,ln,e in lamps:
            delta=center-p;dist2=np.maximum((delta*delta).sum(1),.02);ld=unit(delta)
            a=np.maximum((n*ld).sum(1),0);b=np.maximum((-ld*ln).sum(1),0)
            result+=scene["local_strength"]*e*(a*b*4*np.prod(extent)/(np.pi*dist2))[:,None]
        return result
    chosen=rng.integers(0,len(lamps),len(p))
    for j,(center,extent,axes,ln,e) in enumerate(lamps):
        idx=np.flatnonzero(chosen==j)
        if not len(idx):continue
        target=np.broadcast_to(center,(len(idx),3)).copy()
        target[:,axes]+=rng.uniform(-1,1,(len(idx),2)).astype(np.float32)*extent
        delta=target-p[idx];dist=np.linalg.norm(delta,axis=1);ld=unit(delta)
        a=np.maximum((n[idx]*ld).sum(1),0);b=np.maximum((-ld*ln).sum(1),0)
        valid=(a*b>0)&(dist>.015)
        k=idx[valid]
        if not len(k):continue
        visible=intersect(p[k]+n[k]*EPS*8,ld[valid],scene,False)[0]>=dist[valid]-.004
        weight=a[valid]*b[valid]*4*np.prod(extent)*len(lamps)/(np.pi*np.maximum(dist[valid]**2,.0025))
        result[k]+=e*weight[:,None]*visible[:,None]
    return result

def rays(scene,w,h):
    f=unit(scene["look"]-scene["eye"])
    r=unit(np.cross(f,[0,1,0]));u=np.cross(r,f)
    y,x=np.mgrid[:h,:w].astype(np.float32)
    d=unit(f+(2*(x+.5)/w-1)[...,None]*r*w/h*scene["fov"]+(1-2*(y+.5)/h)[...,None]*u*scene["fov"])
    d=d.reshape(-1,3).astype(np.float32)
    return np.broadcast_to(scene["eye"],d.shape).copy(),d

def cosine(n,rng):
    a=rng.random(len(n),dtype=np.float32)
    b=rng.random(len(n),dtype=np.float32)*2*np.pi
    ref=np.zeros_like(n);ref[:,1]=1
    ref[np.abs(n[:,1])>.95]=[1,0,0]
    t=unit(np.cross(ref,n));v=np.cross(n,t)
    return unit(t*(np.sqrt(a)*np.cos(b))[:,None]+v*(np.sqrt(a)*np.sin(b))[:,None]+n*np.sqrt(1-a)[:,None])

def path_components(o,d,scene,rng,bounces=3):
    """Linear radiance AOVs: primary/background, diffuse indirect, specular paths.
    Classification is by first scattering event. No duplicate area-light hits."""
    result=np.zeros((3,len(d),3),np.float32)
    through=np.ones_like(d);ids=np.arange(len(d));kind=np.zeros(len(d),np.int32)
    last_spec=np.ones(len(d),bool)
    for bounce in range(bounces+1):
        if not len(ids):break
        t,n,c,m,e=intersect(o,d,scene)
        miss=t>=1e5
        result[kind[miss],ids[miss]]+=through[miss]*sky(d[miss],scene)
        lit=(e.max(1)>0)&~miss
        emit=lit&last_spec
        result[kind[emit],ids[emit]]+=through[emit]*e[emit]
        keep=~(miss|lit)
        ids=ids[keep];kind=kind[keep]
        o=o[keep]+d[keep]*t[keep,None]
        d=d[keep];n=n[keep];c=c[keep];m=m[keep];through=through[keep]
        if not len(ids):break
        result[kind,ids]+=through*c*(1-m[:,None])*direct(o,n,scene,rng)
        if bounce==bounces:break
        spec=rng.random(len(ids))<m
        new=cosine(n,rng)
        new[spec]=unit(d[spec]-2*(d[spec]*n[spec]).sum(1)[:,None]*n[spec])
        if bounce==0:kind=np.where(spec,2,1).astype(np.int32)
        through*=c
        o=o+n*EPS*8;d=new;last_spec=spec
    return result

def display(x,scene):
    x=np.maximum(x*scene["exposure"],0)
    # Same display curve in both renders; some scenes have saturated game-like panels.
    reinhard=x/(1+x)
    clipped=np.minimum(x,1.)
    return np.clip(((1-scene["tone"])*reinhard+scene["tone"]*clipped)**(1/2.2),0,1)

def pair(seed,w=160,h=96,spp=32,components=False):
    scene=scene_for(seed);o,d=rays(scene,w,h)
    t,n,c,m,e=intersect(o,d,scene)
    hit=t<1e5
    primary=sky(d,scene)
    ambient=np.zeros_like(primary);spec=np.zeros_like(primary)
    p=o[hit]+d[hit]*t[hit,None]
    primary[hit]=c[hit]*(1-m[hit,None])*direct(p,n[hit],scene)
    ambient[hit]=c[hit]*scene["ambient"]
    refl=d[hit]-2*(d[hit]*n[hit]).sum(1)[:,None]*n[hit]
    spec[hit]=c[hit]*m[hit,None]*sky(refl,scene)
    lit=e.max(1)>0
    primary[lit]=e[lit];ambient[lit]=0;spec[lit]=0
    rng=np.random.default_rng(seed+10000000)
    aov=np.zeros((3,len(d),3),np.float32)
    for _ in range(spp):aov+=path_components(o,d,scene,rng)
    aov/=spp
    # Telescope in display space so residual channels exactly sum to reference - input.
    x=display(primary+ambient+spec,scene)
    stage1=display(aov[0]+ambient+spec,scene)
    stage2=display(aov[0]+aov[1]+spec,scene)
    y=stage2  # keep source approximate specular; no reflection correction objective
    forward=unit(scene["look"]-scene["eye"])
    camera_z=t*(d@forward)
    dep=normalize_depth(np.where(hit,1/np.maximum(camera_z,.1),0).reshape(h,w))
    rgb=np.uint8(np.rint(x.reshape(h,w,3)*255))
    target=np.uint8(np.rint(y.reshape(h,w,3)*255))
    depth=np.uint8(np.rint(dep*255))
    if not components:return rgb,target,depth
    # Signed component targets, int16 for low-memory storage, scale 4096.
    gi=stage2-stage1
    luminance=np.broadcast_to(gi.mean(1,keepdims=True),gi.shape)
    delta=np.stack([stage1-x,luminance,gi-luminance],axis=1).reshape(h,w,9)
    return rgb,target,depth,np.int16(np.rint(delta*4096))
