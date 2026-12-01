"""Compact RGB+relative-depth relighting network. No runtime rays or geometry."""
import torch
from torch import nn
from torch.nn import functional as F

def block(a,b):
    return nn.Sequential(nn.Conv2d(a,b,3,padding=1),nn.SiLU(),
                         nn.Conv2d(b,b,3,padding=1),nn.SiLU())

class GlobalContext(nn.Module):
    """Bounded global cross-attention; all queries see a pooled scene."""
    def __init__(self,c):
        super().__init__()
        self.q=nn.Conv2d(c,48,1)
        self.k=nn.Conv2d(c,48,1)
        self.v=nn.Conv2d(c,64,1)
        self.proj=nn.Conv2d(64,c,1)
    def forward(self,x):
        b,c,h,w=x.shape
        pooled=F.adaptive_avg_pool2d(x,(min(h,8),min(w,12)))
        q=self.q(x).flatten(2).transpose(1,2)
        k=self.k(pooled).flatten(2)
        v=self.v(pooled).flatten(2).transpose(1,2)
        attn=(q@k)*(48**-.5)
        ctx=(attn.softmax(-1)@v).transpose(1,2).reshape(b,64,h,w)
        return x+self.proj(ctx)

class LNR(nn.Module):
    def __init__(self):
        super().__init__()
        self.a=block(4,32)
        self.b=block(32,56)
        self.c=block(56,96)
        self.mid=nn.Sequential(block(96,144),nn.Conv2d(144,144,3,padding=2,dilation=2),nn.SiLU(),nn.Conv2d(144,144,3,padding=4,dilation=4),nn.SiLU())
        self.context=GlobalContext(144)
        self.d=block(144+96,80)
        self.e=block(80+56,48)
        self.f=block(48+32,32)
        self.heads=nn.ModuleList([nn.Sequential(block(32,32),nn.Conv2d(32,c,3,padding=1)) for c in (3,1,3)])
        for head in self.heads:
            nn.init.zeros_(head[-1].weight)
            nn.init.zeros_(head[-1].bias)

    def components(self,x):
        a=self.a(x)
        b=self.b(F.avg_pool2d(a,2))
        c=self.c(F.avg_pool2d(b,2))
        m=self.context(self.mid(F.avg_pool2d(c,2)))
        def up(z,skip):
            return torch.cat((F.interpolate(z,size=skip.shape[-2:],mode="bilinear",align_corners=False),skip),1)
        d=self.d(up(m,c))
        e=self.e(up(d,b))
        f=self.f(up(e,a))
        # Direct correction, diffuse achromatic correction, diffuse chromatic correction.
        direct=torch.tanh(self.heads[0](f))
        lum=torch.tanh(self.heads[1](f)).expand(-1,3,-1,-1)
        color=.5*torch.tanh(self.heads[2](f))
        color=color-color.mean(1,keepdim=True)
        return torch.stack((direct,lum,color),dim=1)

    def forward(self,x):
        return self.components(x).sum(1)

def apply_residual(rgb,delta,strength=1.):
    delta=F.interpolate(delta,size=rgb.shape[-2:],mode="bilinear",align_corners=False)
    return (rgb+strength*delta).clamp(0,1)

def normalize_depth(x):
    import numpy as np
    x=np.asarray(x,dtype=np.float32)
    if not np.isfinite(x).all():return np.zeros_like(x)
    lo,hi=np.percentile(x,[5,95])
    if hi-lo<1e-6:return np.zeros_like(x)
    return np.clip((x-lo)/(hi-lo),0,1).astype(np.float32)
