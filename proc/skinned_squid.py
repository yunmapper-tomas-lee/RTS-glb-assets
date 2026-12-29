"""真实单位蒙皮：squid 的 6 条多骨触手（6 骨/条，逐段带相位行波），不注册进 59 表。"""
import copy
import math

from .model import Node, Unit, mat_apply, node_globals
from .ra2_units import RA2_BUILDERS, S_RED
from .skinned_units import (_add, _combine, _find, _mul, _to_rig, _tube)

# 触手中心线（arm 局部坐标）：6 根骨骼 + 一个末端点
PATH = [
    (0.00, 0.00, 0.0),
    (0.40, -0.12, 0.0),
    (0.75, -0.28, 0.0),
    (1.05, -0.35, 0.0),
    (1.40, -0.55, 0.0),
    (1.85, -0.85, 0.0),
    (2.35, -1.10, 0.0),
]
NBONES = len(PATH) - 1          # 6 根骨骼：arm, b1..b5
RADIUS0, RADIUS1 = 0.068, 0.018
PER_SEG = 3


def _arm_samples(arm_m, names):
    """沿 PATH 生成管：每段在相邻骨骼间混合，最后一段刚性跟末骨。"""
    pts, wts = [], []
    for k in range(NBONES):
        a = mat_apply(arm_m, PATH[k])
        b = mat_apply(arm_m, PATH[k + 1])
        for i in range(PER_SEG + (1 if k == NBONES - 1 else 0)):
            t = i / PER_SEG
            if k == NBONES - 1:
                pts.append(_add(_mul(a, 1 - t), _mul(b, t)))
                wts.append({names[k]: 1.0})
            else:
                pts.append(_add(_mul(a, 1 - t), _mul(b, t)))
                wts.append({names[k]: 1 - t, names[k + 1]: t})
    n = len(pts)
    radii = [RADIUS0 + (RADIUS1 - RADIUS0) * i / (n - 1) for i in range(n)]
    return pts, wts, radii


def build_squid_skinned():
    """squid 变体：身体/头刚性，6 条 6 骨触手；Idle 为沿长度传播的行波。"""
    base = RA2_BUILDERS["ra2_soviet_squid"]()
    root = _to_rig(base)
    bind = node_globals(base.root)
    joints, tubes, all_names = [], [], []
    for i in range(6):
        base_name = f"arm{i}"
        names = [base_name] + [f"arm{i}_b{k}" for k in range(1, NBONES)]
        arm = _find(root, base_name)
        arm.parts = []
        parent = arm
        for k in range(1, NBONES):
            local = _sub_local(PATH[k], PATH[k - 1])
            parent = parent.add(Node(names[k], pos=local))
        tubes.append(_tube(*_arm_samples(bind[base_name], names)))
        joints.extend(names)
        all_names.append(names)
    mesh = _combine(tubes, tuple(joints))
    root.part(mesh, S_RED)

    anims = copy.deepcopy(base.animations)
    for i, names in enumerate(all_names):
        sign = 1 if i < 3 else -1
        for k in range(1, NBONES):
            phase = 0.65 * k + 0.35 * i
            amp = 6 + 4 * k
            keys = []
            for j in range(5):
                t = 3.0 * j / 4
                keys.append((round(t, 4), round(sign * amp * math.sin(2 * math.pi * t / 3 + phase), 2)))
            keys[-1] = (3.0, keys[0][1])       # 首尾一致，循环
            anims["Idle"][names[k]] = {"rz": keys}
    return Unit("ra2_soviet_squid_skinned", root, anims,
                meta=base.meta, loop_anims=base.loop_anims)


def _sub_local(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


SKINNED_BUILDERS = {"ra2_soviet_squid_skinned": build_squid_skinned}
