"""真实单位蒙皮：squid 六条触手（连续管 + 肘骨）。"""
import json
import struct
import unittest

import numpy as np

from proc import render
from proc.glb import build_glb, verify_glb
from proc.model import sample_anim
from proc.skinned_squid import build_squid_skinned


class SquidSkinned(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.unit = build_squid_skinned()
        cls.glb = build_glb(cls.unit)
        verify_glb(cls.glb, expect_anims=sum(1 for a in cls.unit.animations.values() if a))
        jlen = struct.unpack("<I", cls.glb[12:16])[0]
        cls.root = json.loads(cls.glb[20:20 + jlen])

    def test_skin_has_six_tentacles(self):
        self.assertEqual(len(self.root["skins"]), 1)
        self.assertEqual(len(self.root["skins"][0]["joints"]), 18)   # 6 arms × (arm+elbow+tip)
        self.assertEqual(self.root["nodes"][0].get("skin"), 0)

    def test_rigid_body_and_skinned_tentacles_coexist(self):
        unit = self.unit
        skinned = [m for n in unit.nodes() for m, _c, _s in n.parts if m.weights is not None]
        rigid = [m for n in unit.nodes() for m, _c, _s in n.parts if m.weights is None]
        self.assertGreaterEqual(len(skinned), 1)
        self.assertGreater(len(rigid), 1)

    def test_idle_animation_moves_tentacles(self):
        a = render.render_unit(self.unit, yaw_deg=0, cell=96, anim_name="Idle", t=0.0)
        b = render.render_unit(self.unit, yaw_deg=0, cell=96, anim_name="Idle", t=1.5)
        self.assertGreater(int(np.any(np.array(a) != np.array(b), axis=-1).sum()), 100)

    def test_render_deterministic(self):
        a = render.render_unit(self.unit, yaw_deg=17, cell=96, anim_name="Idle", t=1.5)
        b = render.render_unit(self.unit, yaw_deg=17, cell=96, anim_name="Idle", t=1.5)
        self.assertEqual(a.tobytes(), b.tobytes())


if __name__ == "__main__":
    unittest.main()
