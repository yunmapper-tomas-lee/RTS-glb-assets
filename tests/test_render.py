"""渲染器：方向数校验、共享视窗、世界坐标复用、RGB bleed 等价性、确定性。"""
import unittest
from unittest import mock

import numpy as np
from PIL import Image, ImageDraw

from proc import render
from proc.model import Node, Unit
from proc.ra2_units import RA2_BUILDERS


class RendererContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.unit = RA2_BUILDERS["ra2_allies_grizzly"]()

    def test_validate_dirs_accepts_powers_of_two(self):
        for dirs in (4, 8, 16, 32, 64):
            self.assertEqual(render.validate_dirs(dirs), dirs)

    def test_validate_dirs_rejects_other_counts(self):
        for dirs in (0, 3, 12, 24, 128, "16", 16.0):
            with self.subTest(dirs=dirs), self.assertRaises(render.RenderError):
                render.validate_dirs(dirs)

    def test_render_dirs_count_and_format(self):
        tiles = render.render_dirs(self.unit, dirs=8, cell=64)
        self.assertEqual(len(tiles), 8)
        for tile in tiles:
            self.assertEqual(tile.size, (64, 64))
            self.assertEqual(tile.mode, "RGBA")
            self.assertGreater(np.array(tile)[:, :, 3].max(), 0)

    def test_render_dirs_uses_one_shared_lock(self):
        """P1-5：所有方向必须共用同一个视窗 lock（换向不缩放跳动）。"""
        with mock.patch.object(render, "_lock_of", wraps=render._lock_of) as spy:
            render.render_dirs(self.unit, dirs=8, cell=64)
        self.assertEqual(spy.call_count, 1)

    def test_render_dirs_walks_node_tree_once(self):
        """P1-6：世界坐标一帧只算一次，32 方向复用（旧实现每方向重算）。"""
        with mock.patch.object(render, "_world_parts", wraps=render._world_parts) as spy:
            render.render_dirs(self.unit, dirs=8, cell=64)
        self.assertEqual(spy.call_count, 1)

    def test_render_is_deterministic(self):
        a = render.render_unit(self.unit, yaw_deg=23.0, cell=64)
        b = render.render_unit(self.unit, yaw_deg=23.0, cell=64)
        self.assertEqual(a.tobytes(), b.tobytes())

    def test_empty_unit_raises_render_error(self):
        with self.assertRaises(render.RenderError):
            render.render_unit(Unit("empty", Node("root")), cell=32)

    def test_render_sheet_layout(self):
        sheet = render.render_sheet(self.unit, cell=32, dirs=4, gap=4)
        self.assertEqual(sheet.size, (4 * 32 + 5 * 4, 32 + 2 * 4))


def _bleed_reference(img, iters=12):
    """重构前的逐次全图扩散实现（作为等价性基准，勿改）。"""
    arr = np.array(img)
    rgb = arr[:, :, :3].astype(np.float32)
    known = arr[:, :, 3] > 0
    if known.all() or not known.any():
        return img

    def shift(a, dy, dx):
        out = np.zeros_like(a)
        h = a.shape[0]
        w = a.shape[1]
        ys = slice(max(0, dy), h + min(0, dy))
        yd = slice(max(0, -dy), h + min(0, -dy))
        xs = slice(max(0, dx), w + min(0, dx))
        xd = slice(max(0, -dx), w + min(0, -dx))
        out[yd, xd] = a[ys, xs]
        return out

    known_f = known.astype(np.float32)
    for _ in range(iters):
        weight = np.zeros(rgb.shape[:2], np.float32)
        acc = np.zeros_like(rgb)
        for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            weight += shift(known_f, dy, dx)
            acc += shift(rgb * known_f[..., None], dy, dx)
        fill = (~known) & (weight > 0)
        if not fill.any():
            break
        rgb[fill] = (acc / np.maximum(weight, 1e-6)[..., None])[fill]
        known |= fill
        known_f = known.astype(np.float32)
    arr[:, :, :3] = np.clip(rgb, 0, 255).astype(np.uint8)
    return Image.fromarray(arr, "RGBA")


class BleedEquivalence(unittest.TestCase):
    def _shapes(self):
        img = Image.new("RGBA", (48, 40), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        draw.ellipse([4, 4, 20, 22], fill=(200, 30, 40, 255))
        draw.rectangle([26, 10, 44, 16], fill=(20, 200, 60, 255))
        draw.polygon([(10, 30), (40, 34), (30, 39)], fill=(30, 60, 220, 255))
        # 内部透明小洞（腿之间）也要覆盖
        draw.ellipse([22, 24, 26, 30], fill=(0, 0, 0, 255))
        return img

    def test_fast_bleed_matches_reference(self):
        img = self._shapes()
        expected = np.array(_bleed_reference(img))
        actual = np.array(render._bleed_rgb(img))
        self.assertTrue(np.array_equal(expected, actual))

    def test_fully_opaque_and_fully_transparent_shortcut(self):
        opaque = Image.new("RGBA", (8, 8), (10, 20, 30, 255))
        self.assertEqual(np.array(render._bleed_rgb(opaque)).tolist(), np.array(opaque).tolist())
        clear = Image.new("RGBA", (8, 8), (0, 0, 0, 0))
        self.assertEqual(np.array(render._bleed_rgb(clear)).tolist(), np.array(clear).tolist())


if __name__ == "__main__":
    unittest.main()
