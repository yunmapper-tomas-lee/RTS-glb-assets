"""P3 落地：真实 RTS 单位的蒙皮变体（GI / 狗）与 59 单位共存。"""
import hashlib
import json
import struct
import unittest

import numpy as np

from proc import render
from proc.glb import build_glb, verify_glb
from proc.ra2_units import RA2_BUILDERS
from proc.skinned_units import SKINNED_BUILDERS

GOLDEN = json.load(open("tests/golden/glb_sha256.json", encoding="utf-8"))


class RegistryIsolation(unittest.TestCase):
    def test_registry_stays_59(self):
        self.assertEqual(len(RA2_BUILDERS), 59)
        for name in SKINNED_BUILDERS:
            self.assertNotIn(name, RA2_BUILDERS)

    def test_original_golden_unchanged(self):
        for name in ("ra2_allies_gi", "ra2_soviet_dog"):
            glb = build_glb(RA2_BUILDERS[name]())
            self.assertEqual(hashlib.sha256(glb).hexdigest(), GOLDEN[name], name)


class SkinnedUnitGLB(unittest.TestCase):
    def _unit_and_root(self, name):
        unit = SKINNED_BUILDERS[name]()
        glb = build_glb(unit)
        verify_glb(glb, expect_anims=sum(1 for a in unit.animations.values() if a))
        jlen = struct.unpack("<I", glb[12:16])[0]
        return unit, glb, json.loads(glb[20:20 + jlen])

    def test_gi_skin(self):
        unit, _glb, root = self._unit_and_root("ra2_allies_gi_skinned")
        self.assertEqual(len(root["skins"]), 1)
        sk = root["skins"][0]
        self.assertEqual(len(sk["joints"]), 8)          # 2 legs × (hip+knee) + 2 arms × (shoulder+elbow)
        self.assertEqual(root["nodes"][0]["name"], "ra2_allies_gi")
        self.assertEqual(root["nodes"][0].get("skin"), 0)
        names = [n["name"] for n in root["nodes"]]
        self.assertIn("leg_l_knee", names)
        self.assertIn("leg_l_ankle", names)
        self.assertIn("arm_l_elbow", names)
        # 根节点是蒙皮 mesh 节点，不能有动画通道（否则 validator 警告 TRS 被忽略）
        root_idx = 0
        for anim in root["animations"]:
            for ch in anim["channels"]:
                self.assertNotEqual(ch["target"]["node"], root_idx)
        self.assertGreater(len(unit.animations["Walk"]), 5)

    def test_dog_skin(self):
        _unit, _glb, root = self._unit_and_root("ra2_soviet_dog_skinned")
        self.assertEqual(len(root["skins"][0]["joints"]), 8)   # 4 legs × 2
        self.assertEqual(root["nodes"][0]["name"], "body")
        self.assertEqual(root["nodes"][0].get("skin"), 0)

    def test_skinned_mesh_is_on_root_and_identity(self):
        for name in SKINNED_BUILDERS:
            _unit, _glb, root = self._unit_and_root(name)
            n0 = root["nodes"][0]
            self.assertEqual(n0.get("translation", [0, 0, 0]), [0, 0, 0])
            self.assertEqual(n0.get("rotation", [0, 0, 0, 1]), [0, 0, 0, 1])
            self.assertEqual(n0.get("scale", [1, 1, 1]), [1, 1, 1])

    def test_grip_nodes_and_finger_bones(self):
        unit = SKINNED_BUILDERS["ra2_allies_gi_skinned"]()
        names = [n.name for n in unit.nodes()]
        for name in ("gun", "grip_rear", "grip_front", "hand_l", "finger_l_0"):
            self.assertIn(name, names)
        for side in ("l", "r"):
            self.assertIn(f"finger_{side}_2", names)
            self.assertIn(f"finger_{side}_0", unit.animations["Fire"])

    def test_mixed_rigid_and_skinned_parts(self):
        for name in SKINNED_BUILDERS:
            unit = SKINNED_BUILDERS[name]()
            skinned = [m for n in unit.nodes() for m, _c, _s in n.parts if m.weights is not None]
            rigid = [m for n in unit.nodes() for m, _c, _s in n.parts if m.weights is None]
            self.assertGreaterEqual(len(skinned), 1, name)
            self.assertGreater(len(rigid), 1, name)     # 躯干/头/枪/脚等仍是刚性


class SkinnedUnitRender(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.skin = SKINNED_BUILDERS["ra2_allies_gi_skinned"]()
        cls.base = RA2_BUILDERS["ra2_allies_gi"]()

    def test_render_is_deterministic(self):
        a = render.render_unit(self.skin, yaw_deg=25, cell=128, anim_name="Walk", t=0.35)
        b = render.render_unit(self.skin, yaw_deg=25, cell=128, anim_name="Walk", t=0.35)
        self.assertEqual(a.tobytes(), b.tobytes())

    def test_walk_animation_moves(self):
        a = render.render_unit(self.skin, yaw_deg=25, cell=128, anim_name="Walk", t=0.0)
        b = render.render_unit(self.skin, yaw_deg=25, cell=128, anim_name="Walk", t=0.35)
        self.assertGreater(int(np.any(np.array(a) != np.array(b), axis=-1).sum()), 50)

    def test_skinned_differs_from_rigid(self):
        a = render.render_unit(self.base, yaw_deg=25, cell=128, anim_name="Walk", t=0.35)
        b = render.render_unit(self.skin, yaw_deg=25, cell=128, anim_name="Walk", t=0.35)
        self.assertGreater(int(np.any(np.array(a) != np.array(b), axis=-1).sum()), 200)


if __name__ == "__main__":
    unittest.main()
