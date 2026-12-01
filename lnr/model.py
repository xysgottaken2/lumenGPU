"""Compact RGB+relative-depth relighting network. No runtime rays or geometry."""
import torch
from torch import nn
from torch.nn import functional as F

def block(a,b):
    return nn.Sequential(nn.Conv2d(a,b,3,padding=1),nn.SiLU(),
                         nn.Conv2d(b,b,3,padding=1),nn.SiLU())

class LNR(nn.Module):
    def __init__(self):
        super().__init__()
        self.a=block(4,24)
        self.b=block(24,40)
        self.c=block(40,64)
        self.mid=block(64,80)
        self.d=block(80+64,48)
        self.e=block(48+40,32)
        self.f=block(32+24,24)
        self.out=nn.Conv2d(24,3,3,padding=1)
        nn.init.zeros_(self.out.weight)
        nn.init.zeros_(self.out.bias)

    def forward(self,x):
        a=self.a(x)
        b=self.b(F.avg_pool2d(a,2))
        c=self.c(F.avg_pool2d(b,2))
        m=self.mid(F.avg_pool2d(c,2))
        def up(z,skip):
            return torch.cat((F.interpolate(z,size=skip.shape[-2:],mode="bilinear",align_corners=False),skip),1)
        d=self.d(up(m,c))
        e=self.e(up(d,b))
        f=self.f(up(e,a))
        # Predict bounded color residual instead of replacing original pixels.
        return .5*torch.tanh(self.out(f))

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
