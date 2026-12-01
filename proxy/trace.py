"""Analytic primitive Monte Carlo path tracer, using batched Torch CUDA compute.
No triangle meshes, screen-space ray marching, or native DXR dependency."""
import numpy as np
import torch
from fit import rays

EPS=.001
def unit(x):
    return x/torch.linalg.vector_norm(x,dim=-1,keepdim=True).clamp_min(1e-7)

class Tracer:
    def __init__(self,objects,device="cuda"):
        if not objects:raise ValueError("No proxy primitives")
        self.device=device
        def arr(name):return torch.as_tensor(np.stack([getattr(o,name) for o in objects]),device=device,dtype=torch.float32)
        self.center=arr("center");self.half=arr("half");self.axes=arr("axes")
        self.color=arr("color");self.emission=arr("emission");self.rough=arr("roughness")
        self.kind=torch.tensor([o.kind for o in objects],device=device)
        self.confidence=arr("confidence")
        self.face=torch.tensor([o.light_face for o in objects],device=device)
        self.sign=arr("light_sign")
        self.light_ids=torch.where((self.emission.amax(1)>0)&(self.kind==0))[0]
        self.nlights=int(self.light_ids.numel())

    def hit(self,o,d):
        # Transform to primitive-local coordinates in one GPU batch.
        rel=o[:,None,:]-self.center[None,:,:]
        ro=torch.einsum("npi,pij->npj",rel,self.axes)
        rd=torch.einsum("ni,pij->npj",d,self.axes)
        safe=torch.where(rd.abs()<1e-7,torch.where(rd<0,-1e-7,1e-7),rd)
        a=(-self.half-ro)/safe;b=(self.half-ro)/safe
        near=torch.minimum(a,b).amax(-1);far=torch.maximum(a,b).amin(-1)
        box_t=torch.where(near>EPS,near,far)
        box_ok=(far>=torch.maximum(near,near.new_tensor(EPS)))&(box_t>EPS)
        # Reject parallel rays outside a slab explicitly.
        box_ok&=~((rd.abs()<1e-7)&(ro.abs()>self.half)).any(-1)
        half_b=(rel*d[:,None,:]).sum(-1)
        disc=half_b.square()-(rel.square().sum(-1)-self.half[:,0].square())
        root=disc.clamp_min(0).sqrt()
        st=-half_b-root;st=torch.where(st>EPS,st,-half_b+root)
        sphere_ok=(disc>=0)&(st>EPS)
        dist=torch.where(self.kind[None,:]==1,torch.where(sphere_ok,st,1e6),
                         torch.where(box_ok,box_t,1e6))
        t,idx=dist.min(1);valid=t<1e5
        p=o+d*torch.where(valid,t,0.)[:,None]
        local=torch.einsum("ni,nij->nj",p-self.center[idx],self.axes[idx])
        axis=(local.abs()/self.half[idx].clamp_min(EPS)).argmax(1)
        local_n=torch.nn.functional.one_hot(axis,3).float()*torch.sign(local.gather(1,axis[:,None]))
        box_n=torch.einsum("nij,nj->ni",self.axes[idx],local_n)
        n=torch.where((self.kind[idx]==1)[:,None],unit(p-self.center[idx]),box_n)
        n=torch.where((n*d).sum(1,keepdim=True)>0,-n,n)
        return t,idx,p,n,valid

    def sky(self,d):
        # Neutral ambient environment; intensity user configurable.
        return (.12+.20*(d[:,1:2]*.5+.5).clamp(0,1))*self.sky_strength

    def direct(self,p,n):
        if not self.nlights:return torch.zeros_like(p)
        # Sample one rectangular emissive face per ray (uniform area).
        lid=self.light_ids[torch.randint(self.nlights,(len(p),),device=self.device)]
        half=self.half[lid];axes=self.axes[lid];face=self.face[lid]
        one=torch.nn.functional.one_hot(face,3).float()
        local=(torch.rand_like(p)*2-1)*half*(1-one)+one*half*self.sign[lid,None]
        target=self.center[lid]+torch.einsum("nij,nj->ni",axes,local)
        ln=torch.einsum("nij,nj->ni",axes,one*self.sign[lid,None])
        delta=target-p;dist=torch.linalg.vector_norm(delta,dim=1).clamp_min(EPS);d=delta/dist[:,None]
        cosine=(d*n).sum(1).clamp_min(0);cos_light=(-d*ln).sum(1).clamp_min(0)
        area=4*half.prod(1)/half.gather(1,face[:,None]).squeeze(1).clamp_min(EPS)
        t,idx,_,_,valid=self.hit(p+n*EPS*4,d)
        visible=(~valid)|(t>=dist-EPS*8)|((idx==lid)&(t>=dist-EPS*20))
        factor=cosine*cos_light*area*self.nlights/(torch.pi*dist.square().clamp_min(.01))
        return self.emission[lid]*(factor*visible)[:,None]

    def cosine(self,n):
        r=torch.rand((len(n),2),device=self.device)
        ref=torch.zeros_like(n);ref[:,1]=1
        ref=torch.where((n[:,1:2].abs()>.95),n.new_tensor([1.,0.,0.]),ref)
        t=unit(torch.cross(ref,n,dim=1));b=torch.cross(n,t,dim=1)
        phi=2*torch.pi*r[:,1:2];a=r[:,0:1].sqrt()
        return unit(t*a*phi.cos()+b*a*phi.sin()+n*(1-r[:,0:1]).sqrt())

    def batch(self,d,spp,bounces,reflection):
        # Primary geometry evaluated exactly once; first surface illumination
        # is stored separately from primary material for original-frame modes.
        o=torch.zeros_like(d)
        t,idx,p,n,hit=self.hit(o,d)
        col=self.color[idx];emit=self.emission[idx]
        surface=hit&(emit.amax(1)<=0)
        direct=torch.zeros_like(d);indirect=torch.zeros_like(d)
        specular=torch.zeros_like(d)
        for _ in range(spp):
            q=p[surface];nn=n[surface];inc=d[surface]
            if q.numel()==0:continue
            direct[surface]+=self.direct(q,nn)
            # Monte Carlo diffuse transport; NEE covers rectangular emitters.
            ro=q+nn*EPS*4;rd=self.cosine(nn)
            throughput=torch.ones_like(q);acc=torch.zeros_like(q)
            active=torch.ones(len(q),device=self.device,dtype=torch.bool)
            for bounce in range(bounces):
                t2,j,pos,no,valid=self.hit(ro,rd)
                miss=active&~valid
                acc[miss]+=throughput[miss]*self.sky(rd[miss])
                light=self.emission[j].amax(1)>0
                live=active&valid&~light
                if not live.any():break
                # Direct source contribution at secondary surface, plus future bounces.
                throughput=throughput*self.color[j]
                acc[live]+=throughput[live]*self.direct(pos[live],no[live])
                ro=pos+no*EPS*4;rd=self.cosine(no);active=live
            indirect[surface]+=acc
            if reflection>0:
                # One approximate glossy reflection path, uniform user-controlled mix.
                reflected=unit(inc-2*(inc*nn).sum(1,keepdim=True)*nn)
                rough=self.rough[idx[surface],None]
                rr=unit(reflected+rough.square()*.25*torch.randn_like(reflected))
                rr=torch.where((rr*nn).sum(1,keepdim=True)>0,rr,reflected)
                _,j,rp,rn,valid=self.hit(q+nn*EPS*4,rr)
                val=self.sky(rr).expand(-1,3).clone()
                if valid.any():
                    jj=j[valid]
                    val[valid]=self.emission[jj]+self.color[jj]*(self.direct(rp[valid],rn[valid])+.12)
                specular[surface]+=val
        direct/=spp;indirect/=spp;specular/=spp
        light=direct+indirect
        full=col*light*(1-reflection)+specular*reflection
        full=torch.where(hit[:,None],torch.where(surface[:,None],full,emit),self.sky(d).expand(-1,3))
        z=torch.where(hit,(p[:,2]),0.)
        # Stable per-primitive colors expose actual fitted structure, not material darkness.
        palette=.25+.65*torch.frac((idx[:,None].float()+1)*idx.new_tensor([.6180339,.4142136,.7320508],dtype=torch.float32))
        debug=torch.where(hit[:,None],palette*(.55+.45*n[:,2:3].abs()),.12)
        ids=torch.where(hit,idx.float(),-1.)
        confidence=torch.where(surface,self.confidence[idx],0.)
        return torch.cat((full,direct,indirect,specular,debug,z[:,None],confidence[:,None],ids[:,None],n),1)

    @torch.inference_mode()
    def render(self,w,h,fov=70,spp=1,bounces=2,reflection=0.,sky=1.):
        self.sky_strength=sky
        d=unit(torch.as_tensor(rays(w,h,fov).reshape(-1,3),device=self.device))
        values=[self.batch(chunk,spp,bounces,reflection).cpu().numpy() for chunk in d.split(2048)]
        a=np.concatenate(values).reshape(h,w,21)
        return dict(full=a[:,:,:3],direct=a[:,:,3:6],gi=a[:,:,6:9],
                    specular=a[:,:,9:12],debug=a[:,:,12:15],depth=a[:,:,15],confidence=a[:,:,16],ids=a[:,:,17].astype(np.int32),normal=a[:,:,18:21])

def tone(x,exposure=1.):
    x=np.maximum(0,x*exposure)
    return np.clip((x/(1+x))**(1/2.2),0,1)
