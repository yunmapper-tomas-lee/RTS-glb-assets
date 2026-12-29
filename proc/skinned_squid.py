"""真实单位蒙皮：squid 的 6 条三段触手（arm→elbow→tip），不注册进 59 表。"""
import copy
import math

from . import geom
from .model import Node, Unit, mat_apply, node_globals
from .ra2_units import RA2_BUILDERS, S_RED
from .skinned_units import (_add, _combine, _find, _mul, _to_rig, _tube)

ELBOW_LOCAL = (1.05, -0.35, 0.0)
TIP_LOCAL = (1.85, -0.85, 0.0)
END_LOCAL = (2.35, -1.10, 0.0)


def _arm_samples(arm_m, arm_name, elbow_name, tip_name,
                 radius0=0.068, radius1=0.02, per_seg=3):
    """三段触手：arm→elbow、elbow→tip、tip→末端；中心线转到根空间。"""
    p0 = (arm_m[0][3], arm_m[1][3], arm_m[2][3])
    p1 = mat_apply(arm_m, ELBOW_LOCAL)
    p2 = mat_apply(arm_m, TIP_LOCAL)
    p3 = mat_apply(arm_m, END_LOCAL)
    pts, wts = [], []

    def seg(a, b, wa, wb):
        for i in range(per_seg):
            t = i / per_seg
            pts.append(_add(_mul(a, 1 - t), _mul(b, t)))
            wts.append({wa: 1 - t, wb: t})

    seg(p0, p1, arm_name, elbow_name)
    seg(p1, p2, elbow_name, tip_name)
    for i in range(per_seg + 1):
        t = i / per_seg
        pts.append(_add(_mul(p2, 1 - t), _mul(p3, t)))
        wts.append({tip_name: 1.0})
    n = len(pts)
    radii = [radius0 + (radius1 - radius0) * i / (n - 1) for i in range(n)]
    return pts, wts, radii


def build_squid_skinned():
    """squid 变体：身体/头刚性，6 条三段触手连续蒙皮，Idle 行波传得更远。"""
    base = RA2_BUILDERS["ra2_soviet_squid"]()
    root = _to_rig(base)
    bind = node_globals(base.root)
    joints, tubes = [], []
    for i in range(6):
        arm_name = f"arm{i}"
        elbow_name = f"arm{i}_elbow"
        tip_name = f"arm{i}_tip"
        arm = _find(root, arm_name)
        arm.parts = []
        elbow = arm.add(Node(elbow_name, pos=ELBOW_LOCAL))
        elbow.add(Node(tip_name, pos=(TIP_LOCAL[0] - ELBOW_LOCAL[0],
                                      TIP_LOCAL[1] - ELBOW_LOCAL[1], 0.0)))
        tubes.append(_tube(*_arm_samples(bind[arm_name], arm_name, elbow_name, tip_name)))
        joints.extend([arm_name, elbow_name, tip_name])
    mesh = _combine(tubes, tuple(joints))
    root.part(mesh, S_RED)

    anims = copy.deepcopy(base.animations)
    for i in range(6):
        sign = 1 if i < 3 else -1
        phase = 0.4 * i
        anims["Idle"][f"arm{i}_elbow"] = {
            "rz": [(0.0, sign * (10 + 5 * phase)), (1.5, sign * (30 + 5 * phase)),
                   (3.0, sign * (10 + 5 * phase))]}
        anims["Idle"][f"arm{i}_tip"] = {
            "rz": [(0.0, sign * (14 + 7 * phase)), (1.5, sign * (46 + 7 * phase)),
                   (3.0, sign * (14 + 7 * phase))]}
    return Unit("ra2_soviet_squid_skinned", root, anims,
                meta=base.meta, loop_anims=base.loop_anims)


SKINNED_BUILDERS = {"ra2_soviet_squid_skinned": build_squid_skinned}
