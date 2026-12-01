import unittest
import numpy as np
import torch
from model import LNR,apply_residual,normalize_depth
from synth import pair,intersect,scene_for,direct
from train import training_loss,local,chroma,component_loss

class LNRTest(unittest.TestCase):
    def test_identity_before_training(self):
        m=LNR().eval()
        x=torch.rand(1,4,32,48)
        with torch.inference_mode():y=apply_residual(x[:,:3],m(x))
        torch.testing.assert_close(y,x[:,:3])
    def test_synth(self):
        x,y,d=pair(12,48,32,2)
        self.assertEqual(x.shape,(32,48,3))
        self.assertEqual(y.shape,x.shape)
        self.assertEqual(d.shape,(32,48))
        self.assertGreater(np.mean(np.abs(x.astype(float)-y.astype(float))),.1)
        self.assertGreater(d.std(),0)
        z=pair(12,48,32,2)
        np.testing.assert_array_equal(x,z[0])
        np.testing.assert_array_equal(y,z[1])
    def test_emissive_scene(self):
        scene=next(scene_for(i) for i in range(20) if scene_for(i)["mode"]==3)
        self.assertEqual(len(scene["lamps"]),3)
        self.assertTrue(all(np.max(e)>0 for e in scene["emission"].values()))
        center,extent,axes,n,e=scene["lamps"][0]
        p=(center+n*.15)[None,:]
        normal=(-n)[None,:]
        lighting=direct(p,normal,scene,np.random.default_rng(21))
        self.assertTrue(np.isfinite(lighting).all())
        self.assertGreater(lighting.max(),0.)
    def test_spatial_loss(self):
        src=torch.full((1,3,16,16),.4)
        target=src.clone()
        target[:,0,:,:8]+=.2
        target[:,1,:,8:]+=.2
        flat=src+(target-src).mean((2,3),keepdim=True)
        self.assertGreater(training_loss(src,flat,target).item(),.05)
        self.assertEqual(training_loss(src,target,target).item(),0.)
    def test_component_sum(self):
        x,y,d,parts=pair(12,48,32,4,components=True)
        self.assertEqual(parts.shape,(32,48,9))
        residual=parts.astype(np.float32).reshape(32,48,3,3).sum(2)/4096
        np.testing.assert_allclose(residual,(y.astype(np.float32)-x.astype(np.float32))/255,atol=.005)
        model=LNR()
        a=torch.rand(2,4,32,48)
        with torch.no_grad():
            heads=model.components(a)
            self.assertEqual(tuple(heads.shape),(2,3,3,32,48))
            torch.testing.assert_close(heads.sum(1),model(a))
            torch.testing.assert_close(heads[:,2].mean(1),torch.zeros_like(heads[:,2,0]),atol=1e-6,rtol=0)
            torch.testing.assert_close(heads[:,1,0],heads[:,1,1])
            np.testing.assert_allclose(parts.reshape(32,48,3,3)[:,:,2].mean(-1),0,atol=1)
            self.assertEqual(component_loss(heads,heads).item(),0.)
    def test_depth(self):
        a=normalize_depth(np.linspace(0,10,32))
        self.assertTrue(np.isfinite(a).all())
        self.assertEqual(float(a.min()),0)
        self.assertEqual(float(a.max()),1)
        self.assertFalse(normalize_depth(np.ones(10)).any())

if __name__=="__main__":unittest.main()
