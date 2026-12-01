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
def intersect(o,d,scene):
    n=len(d);t=np.full(n,1e6,np.float32)
    normal=np.zeros((n,3),np.float32);color=np.zeros_like(normal)
    mirror=np.zeros(n,np.float32)
    # Plane and finite AABBs / spheres.
    q=np.divide(-o[:,1],d[:,1],out=np.full(n,1e6,np.float32),where=np.abs(d[:,1])>EPS)
    hit=(q>EPS)&(q<t)
    t[hit]=q[hit];normal[hit]=[0,1,0];color[hit]=scene["floor"]
    for kind,p,s,c,m in scene["objects"]:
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
        t[good]=q[good];color[good]=c;mirror[good]=m
    return t,normal,color,mirror

def direct(p,n,scene):
    d=np.broadcast_to(scene["sun"],p.shape)
    vis=intersect(p+n*EPS*8,d,scene)[0]>=1e5
    return np.maximum((n*d).sum(1),0)[:,None]*vis[:,None]*scene["power"]

def scene_for(seed):
    rng=np.random.default_rng(seed)
    def v(x):return np.asarray(x,np.float32)
    def col():return v(rng.uniform(.12,.88,3))
    objects=[]
    for _ in range(rng.integers(4,9)):
        x,z=rng.uniform([-3.8,-3.8],[3.8,3.8])
        s=v(rng.uniform(.35,1.25,3))
        kind="sphere" if rng.random()<.28 else "box"
        if kind=="sphere":s[:]=s[0]
        objects.append((kind,v([x,s[1],z]),s,col(),float(rng.choice([0,0,0,.2,.65]))))
    if rng.random()<.7:objects.append(("box",v([0,2,-4.5]),v([5,2,.2]),col(),0.))
    if rng.random()<.55:objects.append(("box",v([-4.5,2,0]),v([.2,2,5]),col(),0.))
    a=rng.uniform(-1.3,1.3)
    eye=v([7*np.sin(a),rng.uniform(1.6,4.5),7*np.cos(a)])
    look=v([rng.uniform(-1,1),rng.uniform(.7,1.5),rng.uniform(-1,1)])
    sun=unit(v([rng.uniform(-1,1),rng.uniform(.35,1),rng.uniform(-1,1)]))
    return dict(objects=objects,floor=col(),eye=eye,look=look,sun=sun,
                sky=v(rng.uniform(.4,.95,3)),power=v(rng.uniform(1.1,2.6,3)),
                ambient=float(rng.uniform(.22,.65)),exposure=float(rng.uniform(.75,1.25)))

def rays(scene,w,h):
    f=unit(scene["look"]-scene["eye"])
    r=unit(np.cross(f,[0,1,0]));u=np.cross(r,f)
    y,x=np.mgrid[:h,:w].astype(np.float32)
    d=unit(f+(2*(x+.5)/w-1)[...,None]*r*w/h*.65+(1-2*(y+.5)/h)[...,None]*u*.65)
    d=d.reshape(-1,3).astype(np.float32)
    return np.broadcast_to(scene["eye"],d.shape).copy(),d

def cosine(n,rng):
    a=rng.random(len(n),dtype=np.float32)
    b=rng.random(len(n),dtype=np.float32)*2*np.pi
    ref=np.zeros_like(n);ref[:,1]=1
    ref[np.abs(n[:,1])>.95]=[1,0,0]
    t=unit(np.cross(ref,n));v=np.cross(n,t)
    return unit(t*(np.sqrt(a)*np.cos(b))[:,None]+v*(np.sqrt(a)*np.sin(b))[:,None]+n*np.sqrt(1-a)[:,None])

def path(o,d,scene,rng,bounces=3):
    result=np.zeros_like(d);through=np.ones_like(d);ids=np.arange(len(d))
    for bounce in range(bounces+1):
        if not len(ids):break
        t,n,c,m=intersect(o,d,scene)
        miss=t>=1e5
        result[ids[miss]]+=through[miss]*sky(d[miss],scene)
        keep=~miss
        ids=ids[keep];o=o[keep]+d[keep]*t[keep,None]
        d=d[keep];n=n[keep];c=c[keep];m=m[keep];through=through[keep]
        if not len(ids):break
        result[ids]+=through*c*(1-m[:,None])*direct(o,n,scene)
        if bounce==bounces:break
        spec=rng.random(len(ids))<m
        new=cosine(n,rng)
        new[spec]=unit(d[spec]-2*(d[spec]*n[spec]).sum(1)[:,None]*n[spec])
        through*=c
        o=o+n*EPS*8;d=new
    return result

def display(x,exposure):
    x=np.maximum(x*exposure,0)
    # Identical display transform for both paired images.
    return np.clip((x/(1+x))**(1/2.2),0,1)

def pair(seed,w=128,h=80,spp=8):
    scene=scene_for(seed);o,d=rays(scene,w,h)
    t,n,c,m=intersect(o,d,scene)
    hit=t<1e5
    base=sky(d,scene)
    p=o[hit]+d[hit]*t[hit,None]
    base[hit]=c[hit]*(scene["ambient"]+(1-m[hit,None])*direct(p,n[hit],scene))
    # Conventional approximation: environment reflection without secondary visibility.
    refl=d[hit]-2*(d[hit]*n[hit]).sum(1)[:,None]*n[hit]
    base[hit]+=c[hit]*m[hit,None]*sky(refl,scene)
    rng=np.random.default_rng(seed+10000000)
    target=np.zeros_like(base)
    for _ in range(spp):target+=path(o,d,scene,rng)
    target/=spp
    rgb=display(base,scene["exposure"]).reshape(h,w,3)
    target=display(target,scene["exposure"]).reshape(h,w,3)
    dep=normalize_depth(np.where(hit,1/np.maximum(t,.1),0).reshape(h,w))
    return np.uint8(np.rint(rgb*255)),np.uint8(np.rint(target*255)),np.uint8(np.rint(dep*255))
