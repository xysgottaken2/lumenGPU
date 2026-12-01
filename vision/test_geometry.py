import unittest
import numpy as np
from geometry import (D,IDENTITY,intrinsics,backproject,mesh,new_faces,
                      camera_packet,part_packet,mesh_packet,align_inverse,
                      inverse_depth,rotation_degrees)

class GeometryTest(unittest.TestCase):
    def test_projection(self):
        K=intrinsics(640,360,70)
        p=np.array([[0.,0.],[319.5,179.5],[639.,359.]])
        z=np.array([3.,4.,5.])
        v=backproject(p,z,K)
        q=v@K.T
        np.testing.assert_allclose(q[:,:2]/q[:,2:],p,atol=1e-9)

    def test_plane_and_discontinuity(self):
        K=intrinsics(320,180,70)
        z=np.full((180,320),5.)
        tri,uv=mesh(z,K,64)
        self.assertGreater(len(tri),1000)
        self.assertLessEqual(len(tri)*3,60000)
        self.assertTrue(np.allclose(tri[:,:,2],5))
        z[:,160:]=15
        tri,uv=mesh(z,K,64)
        self.assertGreater(len(tri),0)
        self.assertTrue(np.all(np.ptp(tri[:,:,2],axis=1)<1))

    def test_cache_and_transform(self):
        K=intrinsics(320,180,70)
        tri,uv=mesh(np.full((180,320),5.),K,64)
        C=np.array([2.,1.,3.])
        R=np.array([[0.,0.,1.],[0.,1.,0.],[-1.,0.,0.]])
        tri,uv,keys=new_faces(tri,uv,R,C,set())
        self.assertGreater(len(keys),0)
        t,u,k=new_faces(tri,uv,R,C,keys)
        self.assertEqual(len(t),0)
        m=mesh_packet(tri,uv,100001)
        p=part_packet(R,C,100001,1)
        M=np.column_stack((p["r"],p["u"],p["b"]))
        actual=np.asarray(m["vertices"])@M.T+np.asarray(p["p"])
        expected=(tri.reshape(-1,3)@R.T+C)@D
        np.testing.assert_allclose(actual,expected,atol=1e-6)
        cam=camera_packet(R,C,70)
        np.testing.assert_allclose(cam["f"],D@R[:,2])
        np.testing.assert_allclose(np.cross(cam["r"],cam["u"]),-np.array(cam["f"]))
        self.assertAlmostEqual(rotation_degrees(R),90)

    def test_relative_scale_alignment(self):
        raw=np.linspace(1.,4.,100).reshape(10,10)
        xy=np.column_stack(np.meshgrid(np.arange(10),np.arange(10))).reshape(-1,2)
        yy,xx=np.indices(raw.shape)
        xy=np.column_stack((xx.ravel(),yy.ravel()))
        true=.12*raw+.09
        result=align_inverse(raw,xy,1/true.ravel())
        self.assertIsNotNone(result)
        np.testing.assert_allclose(result,true,atol=1e-6)
        self.assertTrue(np.all(inverse_depth(raw)>0))

if __name__=="__main__":
    unittest.main()
