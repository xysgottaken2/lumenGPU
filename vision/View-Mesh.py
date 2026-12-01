"""Optional independent orbit viewport for an explicitly exported PLY."""
import argparse
p=argparse.ArgumentParser()
p.add_argument("mesh")
args=p.parse_args()
try:
    import open3d as o3d
except ImportError:
    raise SystemExit("Install optional viewer: python -m pip install open3d==0.19.0")
m=o3d.io.read_triangle_mesh(args.mesh)
if m.is_empty() or not m.has_triangles():raise SystemExit("No mesh triangles found")
m.compute_vertex_normals()
o3d.visualization.draw_geometries([m],window_name="Lumen Vision - reconstructed geometry",
                                 mesh_show_back_face=True)
