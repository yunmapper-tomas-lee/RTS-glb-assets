"""真实单位蒙皮：squid 的 6 条触手（连续蒙皮管 + 肘骨），不注册进 59 表。"""
import copy
import math

from . import geom
from .model import Node, Unit, mat_apply, node_globals
from .ra2_units import RA2_BUILDERS, S_RED
from .skinned_units import (_add, _combine, _find, _mul, _to_rig, _tube)

ELBOW_LOCAL = (1.05, -0.35, 0.0)
TIP_LOCAL = (1.85, -0.85, 0.0)


def _arm_samples(arm_m, elbow_name, arm_name, radius0=0.068, radius1=0.028, per_seg=4):
    """用 arm 的绑定矩阵把局部中心线转到根空间，生成采样点/权重/半径。"""
    p0 = (arm_m[0][3], arm_m[1][3], arm_m[2][3])
    p1 = mat_apply(arm_m, ELBOW_LOCAL)
    p2 = mat_apply(arm_m, TIP_LOCAL)
    pts, wts = [], []
    for i in range(per_seg):
        t = i / per_seg
        pts.append(_add(_mul(p0, 1 - t), _mul(p1, t)))
        wts.append({arm_name: 1 - t, elbow_name: t})
    for i in range(per_seg + 1):
        t = i / per_seg
        pts.append(_add(_mul(p1, 1 - t), _mul(p2, t)))
        wts.append({elbow_name: 1.0})
    n = len(pts)
    radii = [radius0 + (radius1 - radius0) * i / (n - 1) for i in range(n)]
    return pts, wts, radii


def build_squid_skinned():
    """squid 变体：身体/头刚性，6 条触手改成连续蒙皮（肩+肘），Idle 加肘部行波。"""
    base = RA2_BUILDERS["ra2_soviet_squid"]()
    root = _to_rig(base)
    bind = node_globals(base.root)          # 根仍身份；rig 内布局即绑定姿势
    joints, tubes = [], []
    for i in range(6):
        arm_name = f"arm{i}"
        elbow_name = f"arm{i}_elbow"
        arm = _find(root, arm_name)
        arm.parts = []
        arm.add(Node(elbow_name, pos=ELBOW_LOCAL))
        samples = _arm_samples(bind[arm_name], elbow_name, arm_name)
        tubes.append(_tube(*samples))
        joints.extend([arm_name, elbow_name])
    mesh = _combine(tubes, tuple(joints))
    root.part(mesh, S_RED)

    anims = copy.deepcopy(base.animations)
    for i in range(6):
        sign = 1 if i < 3 else -1
        anims["Idle"][f"arm{i}_elbow"] = {
            "rz": [(0.0, sign * 8), (1.5, sign * 26), (3.0, sign * 8)]}
    return Unit("ra2_soviet_squid_skinned", root, anims,
                meta=base.meta, loop_anims=base.loop_anims)


SKINNED_BUILDERS = {"ra2_soviet_squid_skinned": build_squid_skinned}
