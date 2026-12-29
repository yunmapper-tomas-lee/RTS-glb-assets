"""P3.5：DQS、脚部 IK、蒙皮+贴图、向量化蒙皮、多进程出图。"""
import math
import unittest

import numpy as np

from proc import render, skinning
from proc.ik import solve_two_bone
from proc.model import mat_apply, mat_trs
from proc.skin_demo import (BONES, build_demo_tentacle_bend,
                            build_demo_tentacle_skinned, build_demo_tentacle_textured)
from proc.skinned_units import build_dog_skinned, build_gi_skinned


def _skinned_mesh(unit):
    for n in unit.nodes():
        for mesh, _c, _s in n.parts:
            if mesh.weights is not None:
                return mesh
    raise AssertionError("unit has no skinned mesh")


def _bone_parts(unit, knee_names):
    out = []
    for n in unit.nodes():
        if n.name in knee_names:
            out.extend(n.parts)
    return out


class DualQuaternion(unittest.TestCase):
    def test_single_bone_matches_matrix(self):
        m = mat_trs((0.4, -1.2, 0.7), (25, -35, 60), (1, 1, 1))
        q, d = skinning.matrix_to_dq(m)
        v = (0.3, 0.6, -0.2)
        qv = np.array(q[1:]); w = q[0]
        t = 2 * np.cross(qv, v)
        r = np.array(v) + w * t + np.cross(qv, t)
        qc = np.array([q[0], -q[1], -q[2], -q[3]])
        dw, dx, dy, dz = d
        cw, cx, cy, cz = qc
        tt = 2 * np.array([dw * cx + dx * cw + dy * cz - dz * cy,
                           dw * cy - dx * cz + dy * cw + dz * cx,
                           dw * cz + dx * cy - dy * cx + dz * cw])
        got = r + tt
        want = np.array(mat_apply(m, v))
        self.assertTrue(np.allclose(got, want, atol=1e-9))

    def test_vectorized_lbs_matches_loop(self):
        mesh = _skinned_mesh(build_demo_tentacle_skinned())
        mats = [mat_trs((0.1 * i, 0.02 * i, 0.0), (0, 0, 5 * i), (1, 1, 1)) for i in range(len(mesh.joints))]
        got = skinning.lbs(mesh, mats)
        idx = {n: i for i, n in enumerate(mesh.joints)}
        for vi, w in enumerate(mesh.weights):
            acc = [0.0, 0.0, 0.0]
            for name, val in w.items():
                p = mat_apply(mats[idx[name]], mesh.verts[vi])
                for k in range(3):
                    acc[k] += val * p[k]
            for k in range(3):
                self.assertAlmostEqual(got[vi][k], acc[k], places=6)

    def test_dqs_reduces_collapse(self):
        unit = build_demo_tentacle_bend()
        mesh = _skinned_mesh(unit)
        from proc.model import sample_anim
        pose = sample_anim(unit, "Idle", 1.0)

        def minor_axis_mean(mode):
            parts = render._world_parts(unit, pose, mode)
            verts = next(v for c, v, _f, _s, m, _u in parts if m is mesh)
            vals = []
            for i in range(0, len(verts) - 12, 12):
                ring = np.array(verts[i:i + 12])
                ring = ring - ring.mean(axis=0)
                ev = np.sort(np.linalg.eigvalsh(np.cov(ring.T)))[::-1]
                vals.append(math.sqrt(max(ev[1], 0.0)))
            return float(np.mean(vals))

        self.assertGreater(minor_axis_mean("dqs"), minor_axis_mean("lbs") * 1.03)


class WeaponIK(unittest.TestCase):
    def test_hands_follow_gun_recoil_and_reload(self):
        from proc.model import node_globals, sample_anim
        unit = build_gi_skinned()
        self.assertIn("Reload", unit.animations)
        for anim, times in (("Fire", (0.0, 0.05, 0.14, 0.3)),
                            ("Reload", (0.0, 0.2, 0.32, 0.6, 1.0))):
            for t in times:
                globs = node_globals(unit.root, sample_anim(unit, anim, t))
                for side, grip in (("l", "grip_front"), ("r", "grip_rear")):
                    target = tuple(globs[grip][i][3] for i in range(3))
                    wrist = tuple(globs[f"hand_{side}"][i][3] for i in range(3))
                    self.assertLess(math.dist(wrist, target), 2e-3, f"{anim} {side} t={t}")

    def test_gun_and_magazine_animated(self):
        from proc.model import node_globals, sample_anim
        unit = build_gi_skinned()
        g0 = node_globals(unit.root, sample_anim(unit, "Reload", 0.0))
        g1 = node_globals(unit.root, sample_anim(unit, "Reload", 0.35))
        self.assertGreater(abs(g1["mag"][1][3] - g0["mag"][1][3]), 0.1)   # 弹匣下坠
        p0 = tuple(g0["grip_front"][i][3] for i in range(3))
        p1 = tuple(g1["grip_front"][i][3] for i in range(3))
        self.assertGreater(math.dist(p0, p1), 0.02)                       # 枪上抬/握把移动


class FootIK(unittest.TestCase):
    def test_solver_reaches_target(self):
        hip, knee, ankle = (0.0, 0.8, 0.0), (0.0, 0.45, 0.0), (0.0, 0.1, 0.0)
        target = (0.0, 0.15, 0.12)
        a, b = solve_two_bone(hip, knee, ankle, target)
        a, b = math.radians(a), math.radians(b)
        l1 = hip[1] - knee[1]
        l2 = knee[1] - ankle[1]
        # 腿局部点 (0,-L,0)；rx(a) → (0, -L cos a, -L sin a)
        knee_w = (0.0, hip[1] - l1 * math.cos(a), -l1 * math.sin(a))
        ank = (0.0, knee_w[1] - l2 * math.cos(a + b),
               knee_w[2] - l2 * math.sin(a + b))
        self.assertAlmostEqual(ank[1], target[1], places=3)
        self.assertAlmostEqual(ank[2], target[2], places=3)

    def test_hand_ik_reaches_weapon(self):
        from proc.model import node_globals, sample_anim
        unit = build_gi_skinned()
        for t in (0.0, 0.05, 0.12, 0.3):
            globs = node_globals(unit.root, sample_anim(unit, "Fire", t))
            for side, grip in (("l", "grip_front"), ("r", "grip_rear")):
                target = tuple(globs[grip][i][3] for i in range(3))
                wrist = tuple(globs[f"hand_{side}"][i][3] for i in range(3))
                self.assertLess(math.dist(wrist, target), 2e-3, f"{side} t={t}")

    def test_gun_recoil_moves_grips(self):
        from proc.model import node_globals, sample_anim
        unit = build_gi_skinned()
        g0 = node_globals(unit.root, sample_anim(unit, "Fire", 0.0))["gun"]
        g1 = node_globals(unit.root, sample_anim(unit, "Fire", 0.05))["gun"]
        self.assertLess(g1[0][3] - g0[0][3], -0.05)     # 后坐：枪沿 -x 退
        self.assertIn("gun", unit.animations["Fire"])

    def test_planted_foot_stays_in_place(self):
        from proc.model import node_globals, sample_anim
        from proc.skinned_units import GI_SOLE
        (hx, hy, _), (tx, ty, _) = GI_SOLE
        phi = math.atan2(-(ty - hy), tx - hx)
        expect_y = -(hx * math.sin(phi) + hy * math.cos(phi))
        unit = build_gi_skinned()
        dur = max(k[-1][0] for spec in unit.animations["Walk"].values() for k in spec.values())
        zs, ys = [], []
        for i in range(4):                       # 左腿支撑相：phase < π
            t = dur * 0.25 * i / 3
            globs = node_globals(unit.root, sample_anim(unit, "Walk", t))
            g = globs["leg_l_ankle"]
            zs.append(g[2][3])
            ys.append(g[1][3])
        self.assertLess(max(zs) - min(zs), 1e-3)
        self.assertLess(max(abs(y - expect_y) for y in ys), 1e-3)

    def test_sole_heel_and_toe_touch_ground(self):
        """脚底双点 IK：支撑相脚跟/脚尖同时贴地。"""
        from proc.model import mat_apply, node_globals, sample_anim
        from proc.skinned_units import GI_SOLE
        unit = build_gi_skinned()
        ys = {"heel": [], "toe": []}
        for i in range(4):
            t = 0.7 * 0.25 * i / 3
            g = node_globals(unit.root, sample_anim(unit, "Walk", t))["leg_l_ankle"]
            ys["heel"].append(mat_apply(g, GI_SOLE[0])[1])
            ys["toe"].append(mat_apply(g, GI_SOLE[1])[1])
        for name, vals in ys.items():
            self.assertLess(max(abs(y) for y in vals), 1e-3, name)

    def test_ik_keeps_foot_near_ground(self):
        for build in (build_gi_skinned, build_dog_skinned):
            for ik in (True, False):
                unit = build(ik=ik)
                knee_names = {n.name for n in unit.nodes() if n.name.endswith(("_ankle", "_toe"))}
                foot_meshes = {id(m) for m, _c, _s in _bone_parts(unit, knee_names)}
                from proc.model import sample_anim
                ys = []
                for i in range(9):
                    pose = sample_anim(unit, "Walk", 0.7 * i / 8)
                    for c, v, _f, _s, m, _u in render._world_parts(unit, pose):
                        if id(m) in foot_meshes:
                            ys.extend(p[1] for p in v)
                lo = min(ys)
                if ik:
                    self.assertGreater(lo, -0.02, f"{unit.name} IK 脚底穿地 {lo:.3f}")
                else:
                    self.assertLess(lo, 0.03)


class SkinnedTexture(unittest.TestCase):
    def test_texture_uv_uses_bind_space(self):
        unit = build_demo_tentacle_textured()
        mesh = _skinned_mesh(unit)
        from proc.model import sample_anim
        pose = sample_anim(unit, "Idle", 0.6)
        parts = render._world_parts(unit, pose)
        verts = uv = None
        for _c, v, _f, _s, m, u in parts:
            if m is mesh:
                verts, uv = v, u
                break
        self.assertIsNotNone(uv)
        # UV 锚在绑定姿势：uv_verts 应等于 mesh.verts（root 身份），且与当前形变无关
        for a, b in zip(uv, mesh.verts):
            self.assertAlmostEqual(a[0], b[0], places=9)
            self.assertAlmostEqual(a[1], b[1], places=9)
            self.assertAlmostEqual(a[2], b[2], places=9)
        self.assertGreater(max(abs(a[1] - b[1]) for a, b in zip(verts, mesh.verts)), 0.01)

    def test_textured_render_differs(self):
        tex = build_demo_tentacle_textured()
        plain = build_demo_tentacle_skinned()
        a = render.render_unit(plain, yaw_deg=20, cell=96, anim_name="Idle", t=0.6)
        b = render.render_unit(tex, yaw_deg=20, cell=96, anim_name="Idle", t=0.6)
        self.assertGreater(int(np.any(np.array(a) != np.array(b), axis=-1).sum()), 200)


class Multiprocess(unittest.TestCase):
    def test_jobs_match_sequential(self):
        unit = build_gi_skinned()
        seq = render.render_dirs(unit, dirs=4, cell=64, jobs=1)
        par = render.render_dirs(unit, dirs=4, cell=64, jobs=2)
        self.assertEqual([t.tobytes() for t in seq], [t.tobytes() for t in par])
        s1 = render.anim_strip(unit, "Walk", frames=3, cell=64, jobs=1)
        s2 = render.anim_strip(unit, "Walk", frames=3, cell=64, jobs=2)
        self.assertEqual(s1.tobytes(), s2.tobytes())


if __name__ == "__main__":
    unittest.main()
