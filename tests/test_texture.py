"""P1：程序化贴图 / UV 投影 / 带贴图 GLB / 贴图渲染。"""
import unittest

import numpy as np

from proc import texture
from proc.glb import build_glb, verify_glb
from proc.ra2_units import RA2_BUILDERS
from proc.render import render_unit
from proc.textured_demo import build_demo_grizzly_textured


class TextureCore(unittest.TestCase):
    def test_texture_is_deterministic(self):
        self.assertEqual(texture.digest("camo"), texture.digest("camo"))
        self.assertNotEqual(texture.digest("camo"), texture.digest("camo_dark"))

    def test_all_textures_have_valid_png(self):
        for name, tex in texture.TEXTURES.items():
            with self.subTest(texture=name):
                self.assertTrue(tex.png_bytes().startswith(b"\x89PNG"))
                self.assertEqual(tex.array().shape[2], 3)
                self.assertGreater(tex.array().shape[0], 0)

    def test_unknown_texture_raises(self):
        with self.assertRaises(KeyError):
            texture.get("no_such_texture")

    def test_triplanar_uv_is_finite(self):
        uvs = texture.face_uvs([(1.0, 2.0, 3.0), (1.5, 2.0, 3.0), (1.0, 2.5, 3.0)],
                               (0.0, 1.0, 0.0), (1, 2, 3, 1.5, 2.5, 3.2),
                               mode="triplanar", scale=0.5)
        self.assertEqual(len(uvs), 3)
        for u, v in uvs:
            self.assertTrue(np.isfinite(u) and np.isfinite(v))

    def test_decal_uv_maps_bbox_and_is_upright(self):
        bbox = (0.0, 0.0, 0.0, 2.0, 1.0, 0.1)
        # +z 面：u 沿 x，v 由 y 决定；y 越大 v 越小（贴图顶部朝上）
        low = texture.face_uvs([(0.0, 0.0, 0.0)], (0, 0, 1), bbox, mode="decal")[0]
        high = texture.face_uvs([(0.0, 1.0, 0.0)], (0, 0, 1), bbox, mode="decal")[0]
        self.assertAlmostEqual(low[1], 1.0)
        self.assertAlmostEqual(high[1], 0.0)
        for u, v in (low, high):
            self.assertTrue(0.0 <= u <= 1.0 and 0.0 <= v <= 1.0)


class TexturedGLB(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.unit = build_demo_grizzly_textured()
        cls.glb = build_glb(cls.unit)
        verify_glb(cls.glb, sum(1 for a in cls.unit.animations.values() if a))
        import json
        import struct
        jlen = struct.unpack("<I", cls.glb[12:16])[0]
        cls.root = json.loads(cls.glb[20:20 + jlen])

    def test_has_images_and_textures(self):
        self.assertGreaterEqual(len(self.root.get("images", [])), 4)
        self.assertEqual(len(self.root.get("textures", [])), len(self.root["images"]))
        self.assertTrue(all(img["mimeType"] == "image/png" for img in self.root["images"]))

    def test_materials_reference_textures(self):
        textured = [m for m in self.root["materials"]
                    if "baseColorTexture" in m["pbrMetallicRoughness"]]
        self.assertGreaterEqual(len(textured), 3)
        for m in textured:
            idx = m["pbrMetallicRoughness"]["baseColorTexture"]["index"]
            self.assertLess(idx, len(self.root["textures"]))

    def test_textured_primitives_have_uvs(self):
        for mesh in self.root["meshes"]:
            for prim in mesh["primitives"]:
                self.assertIn("TEXCOORD_0", prim["attributes"])

    def test_plain_unit_still_has_no_textures(self):
        unit = RA2_BUILDERS["ra2_allies_grizzly"]()
        plain = build_glb(unit)
        verify_glb(plain, expect_anims=sum(1 for a in unit.animations.values() if a))
        import json
        import struct
        jlen = struct.unpack("<I", plain[12:16])[0]
        root = json.loads(plain[20:20 + jlen])
        self.assertNotIn("images", root)
        self.assertNotIn("textures", root)


class TexturedRender(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.unit = build_demo_grizzly_textured()

    def test_textured_render_is_deterministic(self):
        a = render_unit(self.unit, yaw_deg=17.0, cell=64)
        b = render_unit(self.unit, yaw_deg=17.0, cell=64)
        self.assertEqual(a.tobytes(), b.tobytes())
        self.assertGreater(np.array(a)[:, :, 3].max(), 0)

    def test_texture_changes_pixels(self):
        plain = render_unit(RA2_BUILDERS["ra2_allies_grizzly"](), yaw_deg=0.0, cell=64)
        tex = render_unit(self.unit, yaw_deg=0.0, cell=64)
        diff = np.any(np.array(plain) != np.array(tex), axis=-1)
        self.assertGreater(int(diff.sum()), 200)


if __name__ == "__main__":
    unittest.main()
