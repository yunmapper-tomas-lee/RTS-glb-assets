"""GLB 结构与回归：门禁、4 字节对齐、名字唯一、golden 哈希、-O 下门禁仍生效。"""
import hashlib
import json
import subprocess
import sys
import unittest
from pathlib import Path

from proc.glb import COMPONENT_SIZE, GLBError, build_glb, verify_glb
from proc.model import Node, Unit
from tests.helpers import RA2_NAMES, glb, split_glb, unit

ROOT = Path(__file__).resolve().parent.parent
GOLDEN = Path(__file__).resolve().parent / "golden" / "glb_sha256.json"


class GLBStructure(unittest.TestCase):
    def test_verify_all_units(self):
        for name in RA2_NAMES:
            with self.subTest(unit=name):
                u = unit(name)
                expect = sum(1 for a in u.animations.values() if a)
                verify_glb(glb(name), expect_anims=expect)

    def test_buffer_views_are_4_byte_aligned(self):
        for name in RA2_NAMES:
            root, _bin = split_glb(glb(name))
            for i, bv in enumerate(root["bufferViews"]):
                with self.subTest(unit=name, view=i):
                    self.assertEqual(bv["byteOffset"] % 4, 0)
            for i, a in enumerate(root["accessors"]):
                with self.subTest(unit=name, accessor=i):
                    bv = root["bufferViews"][a["bufferView"]]
                    comp = COMPONENT_SIZE[a["componentType"]]
                    self.assertEqual((bv["byteOffset"] + a.get("byteOffset", 0)) % comp, 0)

    def test_wheel_geometry_shared(self):
        """18 个轮子几何相同 → primitive 共享 accessor（prim_cache 生效）。"""
        root, _bin = split_glb(glb("ra2_allies_grizzly"))
        pos_ids = [p["attributes"]["POSITION"]
                   for m in root["meshes"] for p in m["primitives"]]
        self.assertGreater(len(pos_ids), 10)
        self.assertLess(len(set(pos_ids)), len(pos_ids))
        total_pos = sum(root["accessors"][i]["count"] for i in set(pos_ids))
        self.assertGreater(total_pos, 500)

    def test_every_primitive_has_required_attributes(self):
        for name in RA2_NAMES:
            root, _bin = split_glb(glb(name))
            for m in root["meshes"]:
                for prim in m["primitives"]:
                    with self.subTest(unit=name, mesh=m["name"]):
                        self.assertTrue({"POSITION", "NORMAL", "TEXCOORD_0", "COLOR_0"}
                                        <= set(prim["attributes"]))

    def test_glb_extras_equals_unit_meta(self):
        for name in RA2_NAMES:
            with self.subTest(unit=name):
                root, _bin = split_glb(glb(name))
                self.assertEqual(root["extras"], dict(unit(name).meta))


class GLBValidation(unittest.TestCase):
    def _sample(self):
        return glb("ra2_allies_grizzly")

    def test_rejects_bad_magic(self):
        with self.assertRaises(GLBError):
            verify_glb(b"nope" + self._sample()[4:])

    def test_rejects_truncated(self):
        with self.assertRaises(GLBError):
            verify_glb(self._sample()[:-16])

    def test_rejects_wrong_anim_count(self):
        with self.assertRaises(GLBError):
            verify_glb(self._sample(), expect_anims=99)

    def test_duplicate_node_names_rejected(self):
        root = Node("root")
        root.add(Node("dup"))
        root.add(Node("dup"))
        with self.assertRaises(GLBError):
            build_glb(Unit("bad", root))

    def test_missing_animation_node_rejected(self):
        root = Node("root")
        with self.assertRaises(GLBError):
            build_glb(Unit("bad", root, {"Idle": {"ghost": {"rx": [(0, 0), (1, 1)]}}}))

    def test_verification_survives_python_optimized_mode(self):
        """P0-1 回归：`python -O` 下 assert 会被剥离，门禁必须仍然 raise。"""
        code = (
            "import sys; sys.path.insert(0, %r)\n"
            "from proc.glb import verify_glb, GLBError\n"
            "try:\n"
            "    verify_glb(b'not a glb')\n"
            "except GLBError:\n"
            "    print('CAUGHT')\n"
            "else:\n"
            "    print('SILENT')\n"
        ) % str(ROOT)
        out = subprocess.run([sys.executable, "-O", "-c", code], capture_output=True,
                             text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("CAUGHT", out.stdout)
        self.assertNotIn("AssertionError", out.stderr)


class GoldenHashes(unittest.TestCase):
    def test_golden_hashes_match(self):
        """二进制回归：任何几何/动画数值变化都必须显式更新 golden 文件。"""
        if not GOLDEN.exists():
            self.skipTest("尚未生成 tests/golden/glb_sha256.json")
        golden = json.loads(GOLDEN.read_text(encoding="utf-8"))
        self.assertEqual(set(golden), set(RA2_NAMES))
        for name in RA2_NAMES:
            with self.subTest(unit=name):
                self.assertEqual(hashlib.sha256(glb(name)).hexdigest(), golden[name])

    def test_generated_dir_matches_builders(self):
        """已入库的 generated/glb 必须是当前代码的产物（防止提交过期产物）。"""
        gen = ROOT / "generated" / "glb"
        if not gen.is_dir():
            self.skipTest("generated/glb 不存在")
        for name in RA2_NAMES:
            p = gen / f"{name}.glb"
            with self.subTest(unit=name):
                self.assertTrue(p.exists(), f"缺产物 {p.name}，请运行 python -m proc.build_ra2")
                self.assertEqual(hashlib.sha256(p.read_bytes()).hexdigest(),
                                 hashlib.sha256(glb(name)).hexdigest())


if __name__ == "__main__":
    unittest.main()
