"""几何原语不变量：闭合（每条边恰好两面）、朝外法线、镜像/变换与共享内核。"""
import math
import unittest

from proc import geom
from proc.model import mat_trs


def primitives():
    return {
        "box": geom.box((1.0, 0.7, 1.3)),
        "cylinder_y": geom.cylinder(0.3, 0.8, 12, "y"),
        "cylinder_z": geom.cylinder(0.25, 0.4, 10, "z"),
        "frustum": geom.frustum((1.2, 1.0), (0.8, 0.6), 0.5),
        "wedge": geom.wedge((0.6, 0.4, 0.9)),
        "uv_sphere": geom.uv_sphere(0.4, 12, 8),
        "loft": geom.loft([(0, 0, 0, 0.1, 0.1), (0.3, 0, 0, 0.2, 0.2),
                           (0.7, 0, 0, 0.1, 0.1)], 10),
        "prism": geom.prism([(-0.3, 0), (0.3, 0), (0, 0.6)], 0.15),
        "hexa": geom.hexa([(-0.5, 0, -0.4), (0.5, 0, -0.4), (1.0, 0, 0), (0.5, 0, 0),
                           (-0.5, 0.1, -0.4), (0.5, 0.1, -0.4), (1.0, 0.2, 0), (0.5, 0.2, 0)]),
        "merged": geom.merge([geom.box((0.4, 0.4, 0.4)),
                              geom.transformed(geom.box((0.3, 0.3, 0.3)), offset=(1, 0, 0))]),
    }


def edge_counts(mesh):
    counts = {}
    for face in mesh.faces:
        n = len(face)
        for i in range(n):
            e = tuple(sorted((face[i], face[(i + 1) % n])))
            counts[e] = counts.get(e, 0) + 1
    return counts


class GeometryInvariants(unittest.TestCase):
    def test_primitives_watertight(self):
        for name, mesh in primitives().items():
            with self.subTest(primitive=name):
                bad = {e: c for e, c in edge_counts(mesh).items() if c != 2}
                self.assertEqual(bad, {}, f"{name} 非闭合：{list(bad.items())[:5]}")

    def test_primitives_normals_outward(self):
        for name, mesh in primitives().items():
            if name == "merged":
                continue     # 多体合并后"整体中心"落在两体之间，朝外判据本来就不适用
            with self.subTest(primitive=name):
                center = geom.centroid(mesh.verts)
                for w, n, fc, area in geom.iter_world_faces(mesh.verts, mesh.faces):
                    dot = sum((fc[k] - center[k]) * n[k] for k in range(3))
                    self.assertGreater(dot, 0.0, f"{name} 有面朝内")
                    self.assertGreater(area, 0.0, f"{name} 有零面积面")

    def test_loft_arc_is_open_shell(self):
        saddle = geom.loft([(0, 0, 0, 0.1, 0.1), (0.4, 0, 0, 0.2, 0.2),
                            (0.8, 0, 0, 0.1, 0.1)], 12, arc=(-60, 60))
        # 开壳不封端：不能要求 watertight，但面必须非空
        self.assertTrue(saddle.faces)
        self.assertTrue(all(len(f) == 4 for f in saddle.faces))

    def test_mirrored_z_keeps_winding_outward(self):
        base = geom.wedge((0.5, 0.3, 0.8))
        mirror = geom.mirrored_z(base)
        center = geom.centroid(mirror.verts)
        for _w, n, fc, _a in geom.iter_world_faces(mirror.verts, mirror.faces):
            self.assertGreater(sum((fc[k] - center[k]) * n[k] for k in range(3)), 0.0)
        # 顶点确实是关于 z=0 的镜像
        self.assertEqual(sorted(round(v[2], 9) for v in base.verts),
                         sorted(round(-v[2], 9) for v in mirror.verts))

    def test_iter_faces_applies_transform(self):
        mesh = geom.box((0.4, 0.6, 0.8))
        m = mat_trs((1, 2, 3), (0, 90, 0), (2, 2, 2))
        faces = list(geom.iter_faces(mesh, m))
        self.assertEqual(len(faces), 6)
        # 绕 y 旋转不改高度：面心 y 只有 2±0.6 三种值
        ys = sorted({round(fc[1], 9) for _w, _n, fc, _a in faces})
        self.assertEqual(ys, [1.4, 2.0, 2.6])

    def test_newell_normal_orthogonal_for_planar_face(self):
        mesh = geom.box((1, 1, 1))
        for w, n, fc, _a in geom.iter_world_faces(mesh.verts, mesh.faces):
            for edge_i in range(len(w)):
                p, q = w[edge_i], w[(edge_i + 1) % len(w)]
                d = [q[k] - p[k] for k in range(3)]
                self.assertAlmostEqual(sum(d[k] * n[k] for k in range(3)), 0.0, places=9)


if __name__ == "__main__":
    unittest.main()
