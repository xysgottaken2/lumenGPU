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
        self.a=block(4,32)
        self.b=block(32,56)
        self.c=block(56,96)
        self.mid=nn.Sequential(block(96,144),nn.Conv2d(144,144,3,padding=2,dilation=2),nn.SiLU(),nn.Conv2d(144,144,3,padding=4,dilation=4),nn.SiLU())
        self.d=block(144+96,80)
        self.e=block(80+56,48)
        self.f=block(48+32,32)
        self.out=nn.Conv2d(32,3,3,padding=1)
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
        return .75*torch.tanh(self.out(f))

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
