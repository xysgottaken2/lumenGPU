import unittest
import numpy as np
import torch
from model import LNR,apply_residual,normalize_depth
from synth import pair,intersect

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
    def test_depth(self):
        a=normalize_depth(np.linspace(0,10,32))
        self.assertTrue(np.isfinite(a).all())
        self.assertEqual(float(a.min()),0)
        self.assertEqual(float(a.max()),1)
        self.assertFalse(normalize_depth(np.ones(10)).any())

if __name__=="__main__":unittest.main()
