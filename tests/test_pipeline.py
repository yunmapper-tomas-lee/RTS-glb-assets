"""流水线契约：注册表隔离、meta 与 GLB extras 同源、CLI 端到端产物。"""
import json
import tempfile
import unittest
from pathlib import Path

from proc import main as main_mod
from proc.glb import verify_glb
from proc.ra2_units import RA2_BUILDERS
from proc.units import BUILDERS as LEGACY_BUILDERS
from tests.helpers import glb, split_glb, unit


class Registry(unittest.TestCase):
    def test_default_registry_is_ra2_only(self):
        reg = main_mod._registry(False)
        self.assertEqual(set(reg), set(RA2_BUILDERS))
        self.assertFalse(set(reg) & set(LEGACY_BUILDERS))

    def test_legacy_registry_adds_units(self):
        reg = main_mod._registry(True)
        self.assertEqual(set(reg), set(RA2_BUILDERS) | set(LEGACY_BUILDERS))

    def test_parse_args(self):
        opt = main_mod._parse_args(["--dirs", "16", "--anim", "-v", "a", "b"])
        self.assertEqual(opt.dirs, 16)
        self.assertTrue(opt.with_anim)
        self.assertTrue(opt.verbose)
        self.assertEqual(opt.names, ["a", "b"])

    def test_parse_rejects_bad_dirs(self):
        for argv in (["--dirs", "12"], ["--dirs=3"], ["--dirs", "abc"]):
            with self.subTest(argv=argv), self.assertRaises(SystemExit):
                main_mod._parse_args(argv)

    def test_parse_rejects_unknown_flag(self):
        with self.assertRaises(SystemExit):
            main_mod._parse_args(["--nope"])


class MetaConsistency(unittest.TestCase):
    def test_sprite_meta_anims_equal_glb_extras(self):
        """P1-2 回归：meta.json 的 anims 必须逐字段等于 GLB clip extras。"""
        for name in ("ra2_allies_grizzly", "ra2_soviet_squid", "ra2_allies_pillbox"):
            with self.subTest(unit=name):
                u = unit(name)
                meta = main_mod._meta_of(u, 32, 512)
                root, _bin = split_glb(glb(name))
                glb_extras = {a["name"]: a["extras"] for a in root["animations"]}
                self.assertEqual(meta["anims"], glb_extras)
                self.assertTrue(meta["rtsCompliant"])
                self.assertEqual(meta["sprite"]["dirs"], 32)

    def test_legacy_meta_is_marked_not_compliant(self):
        u = LEGACY_BUILDERS["attack_dog"]()
        meta = main_mod._meta_of(u, 8, 512, legacy=True)
        self.assertFalse(meta["rtsCompliant"])
        self.assertTrue(meta["anims"]["Run"]["loop"])

    def test_legacy_glb_extras_equal_meta_anims(self):
        """legacy 也不应有双份 loop 契约：GLB extras 与 meta.json 逐字段一致。"""
        from proc.glb import build_glb
        for name in ("attack_dog", "carrier", "gi_soldier", "grizzly_tank", "howitzer", "intruder"):
            with self.subTest(unit=name):
                u = LEGACY_BUILDERS[name]()
                meta = main_mod._meta_of(u, 8, 512, legacy=True)
                root, _bin = split_glb(build_glb(u))
                glb_extras = {a["name"]: a["extras"] for a in root["animations"]}
                self.assertEqual(meta["anims"], glb_extras)


class PipelineEndToEnd(unittest.TestCase):
    def test_main_writes_glb_sprites_meta(self):
        with tempfile.TemporaryDirectory() as tmp:
            code = main_mod.main(["--dirs", "4", "--out", tmp, "ra2_soviet_mine"])
            self.assertEqual(code, 0)
            out = Path(tmp)
            glb_path = out / "glb" / "ra2_soviet_mine.glb"
            self.assertTrue(glb_path.exists())
            verify_glb(glb_path.read_bytes(), expect_anims=1)
            spr = out / "sprites" / "ra2_soviet_mine"
            names = sorted(p.name for p in spr.glob("*.png"))
            self.assertEqual(names, ["dir_0.png", "dir_1.png", "dir_2.png", "dir_3.png"])
            self.assertTrue((out / "sprites" / "ra2_soviet_mine_sheet.png").exists())
            meta = json.loads((spr / "meta.json").read_text(encoding="utf-8"))
            self.assertTrue(meta["rtsCompliant"])
            self.assertEqual(meta["sprite"]["dirs"], 4)
            self.assertEqual(meta["unitType"], "building")

    def test_main_isolates_legacy_units(self):
        with tempfile.TemporaryDirectory() as tmp:
            code = main_mod.main(["--legacy", "--dirs", "4", "--out", tmp, "attack_dog"])
            self.assertEqual(code, 0)
            out = Path(tmp)
            self.assertTrue((out / "legacy" / "glb" / "attack_dog.glb").exists())
            spr = out / "legacy" / "sprites" / "attack_dog"
            self.assertTrue((spr / "dir_0.png").exists())
            meta = json.loads((spr / "meta.json").read_text(encoding="utf-8"))
            self.assertFalse(meta["rtsCompliant"])
            self.assertFalse((out / "glb" / "attack_dog.glb").exists())

    def test_main_unknown_unit_fails_cleanly(self):
        with tempfile.TemporaryDirectory() as tmp:
            code = main_mod.main(["--out", tmp, "no_such_unit"])
            self.assertEqual(code, 1)

    def test_main_without_legacy_does_not_export_legacy(self):
        with tempfile.TemporaryDirectory() as tmp:
            code = main_mod.main(["--dirs", "4", "--out", tmp, "attack_dog"])
            self.assertEqual(code, 1)
            self.assertFalse((Path(tmp) / "glb").exists())


if __name__ == "__main__":
    unittest.main()
