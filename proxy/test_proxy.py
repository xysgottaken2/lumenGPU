import unittest
from types import SimpleNamespace
import numpy as np
import torch
from fit import Primitive,fit_scene,demo_scene,rays,sky_mask
from trace import Tracer,tone
from runtime import compose,denoise,accumulate_static

def box(c,h):
    return Primitive(0,np.array(c,np.float32),np.array(h,np.float32),np.eye(3,dtype=np.float32),
                     np.ones(3,np.float32)*.5,np.zeros(3,np.float32),confidence=1.)

class ProxyTest(unittest.TestCase):
    def setUp(self):
        torch.manual_seed(42)
        torch.set_num_threads(2)
    def test_box_sphere_and_miss(self):
        sphere=Primitive(1,np.array([3,0,5],np.float32),np.ones(3,np.float32),
                         np.eye(3,dtype=np.float32),np.ones(3,np.float32),np.zeros(3,np.float32))
        t=Tracer([box([0,0,5],[1,1,1]),sphere],"cpu")
        d=torch.tensor([[0.,0.,1.],[1.,0.,0.],[3.,0.,5.]])
        d=d/d.norm(dim=1,keepdim=True)
        dist,idx,p,n,hit=t.hit(torch.zeros_like(d),d)
        self.assertEqual(hit.tolist(),[True,False,True])
        self.assertAlmostEqual(dist[0].item(),4.,places=4)
        self.assertAlmostEqual(dist[2].item(),(34**.5)-1,places=4)
        self.assertEqual(idx[2].item(),1)
        torch.testing.assert_close(n[0],torch.tensor([0.,0.,-1.]))
    def test_inside_box(self):
        t=Tracer([box([0,0,0],[1,1,1])],"cpu")
        dist,idx,p,n,hit=t.hit(torch.zeros(1,3),torch.tensor([[0.,1.,0.]]))
        self.assertTrue(hit.item());self.assertAlmostEqual(dist.item(),1.)
    def test_fit_plane(self):
        rgb=np.full((40,64,3),.5,np.float32);depth=np.full((40,64),.5,np.float32)
        objs,z=fit_scene(rgb,depth,max_objects=24)
        self.assertTrue(objs);self.assertLessEqual(len(objs),24)
        self.assertTrue(all(o.kind in (0,1) for o in objs))
        t=Tracer(objs,"cpu")
        a=t.render(32,20,spp=1,bounces=1)
        self.assertGreater((a["depth"]>0).mean(),.65)
        self.assertTrue(np.isfinite(a["full"]).all())
    def test_textured_slanted_plane(self):
        h,w=64,112
        rr=rays(w,h)
        inv=.26+.055*rr[:,:,0]-.04*rr[:,:,1]
        dep=(inv-.085)/.45
        yy,xx=np.indices((h,w))
        texture=((xx//7+yy//7)%2).astype(np.float32)
        rgb=np.repeat((.28+.36*texture)[:,:,None],3,axis=2)
        objs,z,info=fit_scene(rgb,dep,max_objects=24,details=True)
        self.assertEqual(info["planes"],1)
        self.assertEqual(len(objs),1)
        self.assertGreater(info["support"],.90)
        a=Tracer(objs,"cpu").render(48,28,spp=1,bounces=1)
        self.assertGreater((a["depth"]>0).mean(),.85)
    def test_sky_mask(self):
        rgb=np.full((48,80,3),.55,np.float32)
        dep=np.full((48,80),.6,np.float32)
        rgb[:20]=[.35,.65,.9];dep[:20]=.03
        rgb[30:40,30:50]=[.05,.35,.95]
        m=sky_mask(rgb,dep)
        self.assertGreater(m[:20].mean(),.85)
        self.assertFalse(m[30:40,30:50].any())
        objs,z,info=fit_scene(rgb,dep,details=True)
        self.assertGreater(info["sky"],.3)
        self.assertTrue(objs)
    def test_filter_no_cross_object_bleeding(self):
        a={"depth":np.ones((8,12),np.float32),"ids":np.zeros((8,12),np.int32),
           "normal":np.zeros((8,12,3),np.float32)}
        a["ids"][:,6:]=1;a["normal"][:,:,2]=-1
        for k in ("full","direct","gi","specular"):
            a[k]=np.zeros((8,12,3),np.float32);a[k][:,6:]=1
        denoise(a)
        for k in ("full","direct","gi","specular"):
            self.assertTrue(np.allclose(a[k][:,:6],0))
            self.assertTrue(np.allclose(a[k][:,6:],1))
    def test_demo_lighting(self):
        t=Tracer(demo_scene(),"cpu")
        a=t.render(32,24,spp=4,bounces=2,reflection=.1)
        for k in ("full","direct","gi","specular","debug"):
            self.assertEqual(a[k].shape,(24,32,3))
            self.assertTrue(np.isfinite(a[k]).all())
        self.assertGreater(a["direct"].max(),0)
        self.assertGreater(a["gi"].max(),0)
        self.assertGreater(a["specular"].max(),0)
    def test_original_fallback(self):
        frame=np.full((32,48,3),123,np.uint8)
        a=dict(mask=np.zeros((8,12),np.float32),source=frame.copy(),
               direct=np.ones((8,12,3),np.float32),gi=np.ones((8,12,3),np.float32),
               specular=np.zeros((8,12,3),np.float32))
        args=SimpleNamespace(exposure=1.7,strength=1.,reflections=0.)
        for mode in ("hybrid","additive"):
            np.testing.assert_allclose(compose(frame,a,mode,args),frame,atol=1)
if __name__=="__main__":unittest.main()
