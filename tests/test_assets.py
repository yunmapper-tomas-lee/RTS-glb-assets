"""单位契约：三轨动画、Walk 归一、meta 合法、节点名唯一、已知类型覆盖。"""
import unittest

from proc.model import anim_duration
from proc.rts import CYCLE_DISTANCE_BY_TYPE, SPEED_BY_TYPE, UNIT_TYPES, WALK_DURATION
from tests.helpers import RA2_NAMES, unit

# 类型推断容易失手的单位：这些必须靠 finalize(unit_type=...) 显式覆盖
EXPECTED_TYPES = {
    "ra2_soviet_squid": "sea",
    "ra2_soviet_terror_drone": "air",
    "ra2_allies_gi": "infantry",
    "ra2_allies_dog": "dog",
    "ra2_allies_grizzly": "tracked",
    "ra2_soviet_kirov": "air",
    "ra2_allies_pillbox": "building",
}


class UnitContract(unittest.TestCase):
    def test_three_tracks_for_all(self):
        for name in RA2_NAMES:
            with self.subTest(unit=name):
                u = unit(name)
                self.assertTrue({"Idle", "Walk", "Fire"} <= set(u.animations),
                                f"{name} 缺三轨：{sorted(u.animations)}")

    def test_node_names_unique(self):
        for name in RA2_NAMES:
            with self.subTest(unit=name):
                names = [n.name for n in unit(name).nodes()]
                self.assertEqual(len(names), len(set(names)), f"{name} 节点重名")

    def test_walk_normalized_to_contract_duration(self):
        for name in RA2_NAMES:
            u = unit(name)
            if u.animations.get("Walk"):
                with self.subTest(unit=name):
                    self.assertAlmostEqual(anim_duration(u.animations["Walk"]), WALK_DURATION,
                                           places=9)

    def test_meta_valid(self):
        for name in RA2_NAMES:
            with self.subTest(unit=name):
                meta = unit(name).meta
                self.assertIn(meta.get("unitType"), UNIT_TYPES)
                self.assertGreaterEqual(meta.get("speed", -1), 0.0)
                self.assertAlmostEqual(meta["speed"], SPEED_BY_TYPE[meta["unitType"]])
                if unit(name).animations.get("Walk") and meta["unitType"] in CYCLE_DISTANCE_BY_TYPE:
                    self.assertIn("walkCycleDistance", meta)
                else:
                    self.assertNotIn("walkCycleDistance", meta)

    def test_known_type_overrides(self):
        for name, expected in EXPECTED_TYPES.items():
            with self.subTest(unit=name):
                self.assertEqual(unit(name).meta["unitType"], expected)

    def test_animation_channels_reference_existing_nodes(self):
        for name in RA2_NAMES:
            u = unit(name)
            node_names = {n.name for n in u.nodes()}
            for anim, spec in u.animations.items():
                for node_name in spec:
                    with self.subTest(unit=name, anim=anim, node=node_name):
                        self.assertIn(node_name, node_names)

    def test_no_legacy_wheel_naming(self):
        for name in RA2_NAMES:
            for node in unit(name).nodes():
                with self.subTest(unit=name, node=node.name):
                    self.assertFalse(node.name.startswith(("wl", "wr")) and node.name[2:3].isdigit(),
                                     f"{name}: 旧轮命名 {node.name}")

    def test_expected_parts_by_type(self):
        for name in RA2_NAMES:
            u = unit(name)
            names = {n.name for n in u.nodes()}
            t = u.meta["unitType"]
            with self.subTest(unit=name):
                if t == "tracked":
                    self.assertTrue(any(n.startswith("wheel") for n in names), f"{name} 缺 wheel_*")
                if t in ("tracked", "wheeled") and name not in (
                        "ra2_soviet_demolition_truck", "ra2_soviet_war_miner"):
                    self.assertTrue("hull" in names, f"{name} 根节点应为 hull")


if __name__ == "__main__":
    unittest.main()
