"""核心数学/数据不变量：TRS↔四元数同构、线性插值、clip extras 单源。"""
import math
import random
import unittest

from proc.model import (Unit, Node, _lerp_keys, anim_duration, anim_extras,
                        euler_to_quat, mat_apply, mat_trs, sample_anim)


def quat_to_matrix(q):
    """标准 Hamilton 四元数 [x,y,z,w] → 3x3 旋转矩阵。"""
    x, y, z, w = q
    return [
        [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
        [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
        [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
    ]


class ModelInvariants(unittest.TestCase):
    def test_trs_matches_quaternion(self):
        """mat_trs 的 Rz·Ry·Rx 必须与 euler_to_quat 同构（GLB 动画依赖这个等价）。"""
        rng = random.Random(20261227)
        for _ in range(200):
            rot = (rng.uniform(-180, 180), rng.uniform(-180, 180), rng.uniform(-180, 180))
            rot = (rot[0] + 1, rot[1] + 1, rot[2] + 1)   # 避开 ±180 边界
            m = mat_trs((0, 0, 0), rot, (1, 1, 1))
            qm = quat_to_matrix(euler_to_quat(rot))
            for i in range(3):
                for j in range(3):
                    self.assertAlmostEqual(m[i][j], qm[i][j], places=9,
                                           msg=f"rot={rot} [{i}][{j}]")

    def test_trs_applies_scale_before_rotation(self):
        m = mat_trs((1, 2, 3), (0, 90, 0), (2, 1, 1))
        # 局部 +x（已缩放 2）绕 y 转 90° → 指向 -z，再平移
        self.assertAlmostEqual(mat_apply(m, (1, 0, 0))[0], 1.0)
        self.assertAlmostEqual(mat_apply(m, (1, 0, 0))[2], 3.0 - 2.0)

    def test_lerp_clamps_and_interpolates(self):
        keys = [(0.0, 0.0), (1.0, 10.0)]
        self.assertEqual(_lerp_keys(keys, -1), 0.0)
        self.assertEqual(_lerp_keys(keys, 0.0), 0.0)
        self.assertEqual(_lerp_keys(keys, 0.5), 5.0)
        self.assertEqual(_lerp_keys(keys, 9.0), 10.0)

    def test_lerp_vector_values(self):
        keys = [(0.0, (0.0, 0.0)), (1.0, (2.0, 4.0))]
        self.assertEqual(_lerp_keys(keys, 0.25), (0.5, 1.0))

    def test_anim_duration_is_last_key(self):
        spec = {"a": {"rx": [(0, 0), (0.3, 1)]}, "b": {"ty": [(0, 0), (0.7, 2)]}}
        self.assertAlmostEqual(anim_duration(spec), 0.7)

    def test_anim_extras_single_source(self):
        unit = Unit("u", Node("root"), {}, meta={"walkCycleDistance": 1.26})
        walk = {"root": {"ty": [(0, 0), (0.7000000000000001, 0.02)]}}
        ex = anim_extras(unit, "Walk", walk)
        self.assertEqual(ex["duration"], 0.7)
        self.assertTrue(ex["loop"])
        self.assertEqual(ex["cycleDistance"], 1.26)
        fire = anim_extras(unit, "Fire", {"root": {"ty": [(0, 0), (0.3, 0)]}})
        self.assertFalse(fire["loop"])
        self.assertNotIn("cycleDistance", fire)

    def test_sample_anim_keeps_base_trs_for_unanimated(self):
        root = Node("root", pos=(1, 2, 3), rot=(0, 10, 0), scale=(2, 2, 2))
        child = root.add(Node("child"))
        unit = Unit("u", root, {"Idle": {"child": {"ty": [(0, 0), (1, 4)]}}})
        pose0 = sample_anim(unit, "Idle", 0.0)
        self.assertEqual(tuple(pose0["root"][0]), (1, 2, 3))
        self.assertEqual(tuple(pose0["child"][0]), (0, 0, 0))
        pose5 = sample_anim(unit, "Idle", 0.5)
        self.assertEqual(tuple(pose5["child"][0]), (0, 2.0, 0))


if __name__ == "__main__":
    unittest.main()
