"""P3：骨骼蒙皮（权重、CPU 蒙皮、GLB skins 链路、渲染）。"""
import json
import struct
import unittest

import numpy as np

from proc import geom, render
from proc.glb import GLBError, build_glb, verify_glb
from proc.model import Node, Unit, sample_anim
from proc.skin_demo import BONES, build_demo_tentacle_rigid, build_demo_tentacle_skinned


def _parts_of(unit, pose=None):
    """render._world_parts 的结果按 mesh 索引。"""
    return render._world_parts(unit, pose)


def _skinned_verts(unit, pose=None):
    for _color, verts, _faces, _shiny, mesh, _uv in _parts_of(unit, pose):
        if mesh.weights is not None:
            yield mesh, verts


def _single_bone_unit(angle_deg=90.0):
    """一根骨骼 + 一个 100% 权重的顶点：验证 skinMatrix = R(angle)。"""
    root = Node("hull")
    bone = root.add(Node("b0", pos=(0.0, 0.0, 0.0)))
    mesh = geom.Mesh([(1.0, 0.0, 0.0), (0.0, 0.0, 0.0), (0.0, 0.0, 1.0)],
                     [[0, 1, 2]])
    mesh = geom.skinned(mesh, ("b0",), [{"b0": 1.0}] * 3)
    root.part(mesh, (200, 200, 200))
    anims = {"Idle": {"b0": {"rz": [(0.0, 0.0), (1.0, angle_deg)]}}, "Walk": {}, "Fire": {}}
    return Unit("single_bone", root, anims, None)


class WeightsAndRest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.unit = build_demo_tentacle_skinned()
        cls.mesh = next(m for m in (p[4] for p in _parts_of(cls.unit)) if m.weights is not None)

    def test_weights_normalized_and_limited(self):
        self.assertEqual(len(self.mesh.weights), len(self.mesh.verts))
        for w in self.mesh.weights:
            self.assertAlmostEqual(sum(w.values()), 1.0, places=6)
            self.assertLessEqual(len(w), 4)
            self.assertTrue(all(0 < v <= 1 for v in w.values()))

    def test_rest_pose_is_identity(self):
        verts = next(v for m, v in _skinned_verts(self.unit) if m is self.mesh)
        for a, b in zip(verts, self.mesh.verts):
            self.assertAlmostEqual(a[0], b[0], places=5)
            self.assertAlmostEqual(a[1], b[1], places=5)
            self.assertAlmostEqual(a[2], b[2], places=5)


class CpuSkinning(unittest.TestCase):
    def test_single_bone_rotation(self):
        unit = _single_bone_unit(90.0)
        pose = sample_anim(unit, "Idle", 1.0)
        mesh, verts = next(_skinned_verts(unit, pose))
        # Rz(90°) * (1,0,0) = (0,1,0)
        self.assertAlmostEqual(verts[0][0], 0.0, places=5)
        self.assertAlmostEqual(verts[0][1], 1.0, places=5)
        self.assertAlmostEqual(verts[0][2], 0.0, places=5)

    def test_animation_bends_tip_more_than_base(self):
        unit = build_demo_tentacle_skinned()
        mesh = next(m for m in (p[4] for p in _parts_of(unit)) if m.weights is not None)
        pose = sample_anim(unit, "Idle", 0.6)
        verts = next(v for m, v in _skinned_verts(unit, pose) if m is mesh)
        rest = mesh.verts
        d = [((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2 + (a[2] - b[2]) ** 2) ** 0.5
             for a, b in zip(verts, rest)]
        base = [di for (x, _y, _z), di in zip(rest, d) if x < 0.1]
        tip = [di for (x, _y, _z), di in zip(rest, d) if x > 1.9]
        self.assertLess(max(base), 0.03)
        self.assertGreater(max(tip), 0.3)

    def test_skin_matrix_identity_when_pose_is_none(self):
        unit = build_demo_tentacle_skinned()
        mesh = next(m for m in (p[4] for p in _parts_of(unit)) if m.weights is not None)
        verts = next(v for m, v in _skinned_verts(unit, None) if m is mesh)
        self.assertTrue(np.allclose(np.array(verts), np.array(mesh.verts)))


class SkinnedGLB(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.unit = build_demo_tentacle_skinned()
        cls.glb = build_glb(cls.unit)
        verify_glb(cls.glb, expect_anims=1)
        jlen = struct.unpack("<I", cls.glb[12:16])[0]
        cls.root = json.loads(cls.glb[20:20 + jlen])

    def test_has_skin_and_joints(self):
        self.assertEqual(len(self.root["skins"]), 1)
        sk = self.root["skins"][0]
        self.assertEqual(len(sk["joints"]), len(BONES))
        acc = self.root["accessors"][sk["inverseBindMatrices"]]
        self.assertEqual((acc["type"], acc["count"]), ("MAT4", len(BONES)))
        ibm_view = self.root["bufferViews"][acc["bufferView"]]
        self.assertNotIn("target", ibm_view)      # validator: IBM 视图不能标 ARRAY_BUFFER

    def test_mesh_has_joints_weights(self):
        prim = self.root["meshes"][0]["primitives"][0]
        self.assertIn("JOINTS_0", prim["attributes"])
        self.assertIn("WEIGHTS_0", prim["attributes"])
        self.assertIn("skin", self.root["nodes"][0])

    def test_rigid_demo_has_no_skin(self):
        rigid = build_demo_tentacle_rigid()
        glb = build_glb(rigid)
        verify_glb(glb, expect_anims=1)
        jlen = struct.unpack("<I", glb[12:16])[0]
        root = json.loads(glb[20:20 + jlen])
        self.assertNotIn("skins", root)


class SkinnedRender(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.unit = build_demo_tentacle_skinned()

    def test_render_is_deterministic(self):
        a = render.render_unit(self.unit, cell=96, anim_name="Idle", t=0.5)
        b = render.render_unit(self.unit, cell=96, anim_name="Idle", t=0.5)
        self.assertEqual(a.tobytes(), b.tobytes())

    def test_animation_changes_pixels(self):
        a = render.render_unit(self.unit, cell=96, anim_name="Idle", t=0.0)
        b = render.render_unit(self.unit, cell=96, anim_name="Idle", t=0.6)
        self.assertGreater(int(np.any(np.array(a) != np.array(b), axis=-1).sum()), 100)

    def test_strip_size(self):
        strip = render.anim_strip(self.unit, "Idle", frames=3, yaw_deg=0.0, cell=64, pad=0.08)
        self.assertEqual(strip.height, 64 + 2 * 6)
        self.assertGreater(strip.width, 3 * 64)


class SkinValidation(unittest.TestCase):
    def test_bad_weight_sum_rejected(self):
        root = Node("hull")
        mesh = geom.box((0.2, 0.2, 0.2))
        mesh.weights = [{BONES[0]: 0.5} for _ in mesh.verts]   # 绕过 geom.skinned 的归一化
        mesh.joints = BONES
        root.part(mesh, (100, 100, 100))
        for i, name in enumerate(BONES):
            root.add(Node(name, pos=(0.0, 0.5 + 0.1 * i, 0.0)))
        with self.assertRaises(GLBError):
            build_glb(Unit("bad_weights", root, {}, None))


if __name__ == "__main__":
    unittest.main()
