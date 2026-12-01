import unittest
import numpy as np
import cv2
from geometry import intrinsics,IDENTITY
from tracking import seeds,mask_for

class FlowTest(unittest.TestCase):
    def test_mask(self):
        m=mask_for(360,640)
        self.assertEqual(m[0,0],0)
        self.assertEqual(m[180,320],255)
        self.assertEqual(m[-1,-1],0)

    def test_stationary_view(self):
        rng=np.random.default_rng(12)
        g=rng.integers(0,256,(270,480),dtype=np.uint8)
        g=cv2.GaussianBlur(g,(3,3),0)
        im=cv2.cvtColor(g,cv2.COLOR_GRAY2BGR)
        yy,xx=np.indices(g.shape)
        depth=4.+.5*np.sin(xx/38.)+.6*np.cos(yy/29.)
        K=intrinsics(480,270,70)
        flow=seeds(im,depth,K,IDENTITY,np.zeros(3))
        self.assertIsNotNone(flow)
        r=flow.step(im.copy(),K)
        self.assertIsNotNone(r)
        R,C,xy,z,n=r
        self.assertGreater(n,20)
        np.testing.assert_allclose(R,np.eye(3),atol=.02)
        np.testing.assert_allclose(C,np.zeros(3),atol=.03)

    def test_blank_view(self):
        im=np.zeros((270,480,3),np.uint8)
        self.assertIsNone(seeds(im,np.ones((270,480))*5,
                               intrinsics(480,270,70),IDENTITY,np.zeros(3)))

if __name__=="__main__":
    unittest.main()
