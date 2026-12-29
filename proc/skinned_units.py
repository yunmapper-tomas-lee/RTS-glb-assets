"""在现有 RA2 单位上做"刚性件 + 蒙皮件混合"的变体（不注册进 `RA2_BUILDERS`）。

思路：直接复用现成 builder 的躯干/装备（刚性），只把腿改成连续蒙皮管：
  - 在每条腿的髋节点下补一根 `*_knee` 骨骼（子节点 = 关节层级）；
  - 用 `_tube` 沿 髋→膝→踝 生成连续管，权重在髋/膝之间线性混合；
  - 脚掌留在膝节点上（刚性），于是同一个单位里同时有 rigid 与 skinned 两类零件；
  - 动画沿用原 Walk，只追加膝关节通道。

这样 59 个正式单位的注册表、golden、文档快照都不变，变体只作为对照/验证。
"""
import copy
import math

from . import geom
from .model import Node, Unit
from .ra2_units import A_DARK, RUBBER, S_BODY, RA2_BUILDERS


def _sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _add(a, b):
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def _mul(a, k):
    return (a[0] * k, a[1] * k, a[2] * k)


def _norm(v):
    n = math.sqrt(v[0] ** 2 + v[1] ** 2 + v[2] ** 2) or 1.0
    return (v[0] / n, v[1] / n, v[2] / n)


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1],
            a[2] * b[0] - a[0] * b[2],
            a[0] * b[1] - a[1] * b[0])


def _signed_volume(verts, faces):
    total = 0.0
    for f in faces:
        for i in range(1, len(f) - 1):
            a, b, c = verts[f[0]], verts[f[i]], verts[f[i + 1]]
            total += (a[0] * (b[1] * c[2] - b[2] * c[1])
                      - a[1] * (b[0] * c[2] - b[2] * c[0])
                      + a[2] * (b[0] * c[1] - b[1] * c[0]))
    return total / 6.0


def _orient_outward(verts, faces):
    """按有符号体积判断环绕序；朝内则整体反转（glTF 引擎会按 CCW 背面剔除）。"""
    if _signed_volume(verts, faces) < 0:
        return [f[::-1] for f in faces]
    return faces


def _tube(points, weights, radii, segments=10):
    """沿折线生成连续管：points/weights/radii 一一对应（weight 为该环的骨骼权重）。

    环方向用平行传输（parallel transport）保持无扭转；返回 (verts, faces, wlist)。
    """
    n = len(points)
    dirs = []
    for i in range(n):
        a = points[max(i - 1, 0)]
        b = points[min(i + 1, n - 1)]
        dirs.append(_norm(_sub(b, a)))
    # 初始参考向量：尽量不平行的世界轴
    ref = (0.0, 0.0, 1.0) if abs(dirs[0][2]) < 0.9 else (0.0, 1.0, 0.0)
    up = _norm(_cross(_cross(dirs[0], ref), dirs[0]))
    if abs(up[0]) + abs(up[1]) + abs(up[2]) < 1e-6:
        up = (0.0, 1.0, 0.0)
    verts, faces, wlist = [], [], []
    prev_side = None
    for i in range(n):
        d = dirs[i]
        if prev_side is not None:
            # 把上一环的 up 投影到当前法平面，保持无扭转
            up = _sub(up, _mul(d, up[0] * d[0] + up[1] * d[1] + up[2] * d[2]))
            ln = math.sqrt(up[0] ** 2 + up[1] ** 2 + up[2] ** 2)
            if ln < 1e-6:
                up = _norm(_cross(_cross(d, ref), d))
            else:
                up = _mul(up, 1.0 / ln)
        else:
            up = _norm(_cross(_cross(d, ref), d))
        side = _norm(_cross(d, up))
        up = _norm(_cross(side, d))
        prev_side = side
        r = radii[i]
        base = len(verts)
        for k in range(segments):
            ang = 2 * math.pi * k / segments
            verts.append(_add(points[i], _add(_mul(side, math.cos(ang) * r),
                                              _mul(up, math.sin(ang) * r))))
            wlist.append(weights[i])
        for k in range(segments):
            k2 = (k + 1) % segments
            if i == 0:
                continue
            prev = base - segments
            faces.append([prev + k, prev + k2, base + k2, base + k])
    # 端盖
    faces.append(list(range(segments))[::-1])
    last = (n - 1) * segments
    faces.append([last + k for k in range(segments)])
    return verts, _orient_outward(verts, faces), wlist


def _combine(tubes, joints):
    """合并多根管为一个 mesh（统一 joints 集合），返回 skinned Mesh。"""
    verts, faces, weights = [], [], []
    for tube_verts, tube_faces, tube_w in tubes:
        off = len(verts)
        verts.extend(tube_verts)
        faces.extend([[off + i for i in f] for f in tube_faces])
        weights.extend(tube_w)
    mesh = geom.Mesh(verts, faces)
    return geom.skinned(mesh, joints, weights)


def _find(root, name):
    for n in root.walk():
        if n.name == name:
            return n
    raise KeyError(name)


def _limb_samples(hip, knee, ankle, hip_bone, knee_bone, r0, r1, per_seg=2):
    """髋→膝→踝 的采样点/权重/半径：髋段在两根骨骼间线性混合，膝段刚性跟随膝。"""
    pts, wts = [], []
    for i in range(per_seg):
        t = i / per_seg
        pts.append(_add(_mul(hip, 1 - t), _mul(knee, t)))
        wts.append({hip_bone: 1 - t, knee_bone: t})
    for i in range(per_seg + 1):
        t = i / per_seg
        pts.append(_add(_mul(knee, 1 - t), _mul(ankle, t)))
        wts.append({knee_bone: 1.0})
    total = len(pts)
    radii = [r0 + (r1 - r0) * i / (total - 1) for i in range(total)]
    return pts, wts, radii


def _leg_chain(root, leg_name, knee_name, hip, knee, ankle, colors, r0, r1):
    """把一条刚性腿改成：hip 骨骼 → knee 骨骼 + 连续蒙皮管 + 刚性脚掌。"""
    leg = _find(root, leg_name)
    old_foot = None
    for mesh, color, shiny in leg.parts:
        if color == RUBBER:                # 保留原来的脚掌（刚性）
            old_foot = (mesh, color, shiny)
    leg.parts = []
    knee_node = leg.add(Node(knee_name, pos=(0.0, -(hip[1] - knee[1]), 0.0)))
    if old_foot is not None:
        foot = old_foot[0]
        # 原脚掌是相对 hip 的局部坐标；改成相对 knee：v_knee = v_hip + (hip - knee)
        foot = geom.transformed(foot, (0.0, hip[1] - knee[1], 0.0))
        knee_node.part(foot, old_foot[1], old_foot[2])
    samples = _limb_samples(hip, knee, ankle, leg_name, knee_name, r0, r1)
    tube = _tube(*samples)
    return tube


def _skinned_legs(unit, legs, knee_suffix, colors, r0, r1):
    root = unit.root
    # glTF/validator：蒙皮 mesh 必须在场景根节点，且根节点不能被动画（否则父/自身 transform 会被忽略）。
    # 所以把原来的根动画/刚性躯干/骨骼全部挪到子节点 rig，根只留蒙皮 mesh。
    rig = Node("rig")
    for c in list(root.children):
        root.children.remove(c)
        rig.add(c)
    rigid = Node("rigid_body")
    rigid.parts = root.parts
    root.parts = []
    rig.add(rigid)
    root.add(rig)
    old_root_name = root.name
    for spec in unit.animations.values():
        if old_root_name in spec:
            spec["rig"] = spec.pop(old_root_name)

    joints = []
    tubes = []
    for leg_name, hip, knee, ankle in legs:
        knee_name = f"{leg_name}_{knee_suffix}"
        tubes.append(_leg_chain(root, leg_name, knee_name, hip, knee, ankle, colors, r0, r1))
        joints.extend([leg_name, knee_name])
    mesh = _combine(tubes, tuple(joints))
    root.part(mesh, colors)          # 根节点 = 蒙皮 mesh 所在节点（身份 TRS，且无动画）
    return joints


def build_gi_skinned(ik=True):
    """GI 变体：躯干/头/手臂/枪刚性，双腿连续蒙皮（髋+膝）；默认烘焙脚部 IK。"""
    base = RA2_BUILDERS["ra2_allies_gi"]()
    root = base.root
    legs = []
    for side, sgn in (("l", 1), ("r", -1)):
        z = sgn * 0.095
        hip = (0.0, 0.78, z)
        knee = (0.0, 0.40, z)
        ankle = (0.0, 0.05, z)
        legs.append((f"leg_{side}", hip, knee, ankle))
    joints = _skinned_legs(base, legs, "knee", A_DARK, 0.075, 0.05)

    anims = copy.deepcopy(base.animations)
    for side in ("l", "r"):
        anims["Walk"][f"leg_{side}_knee"] = {
            "rx": [(0.0, -6), (0.175, -38), (0.35, -6), (0.525, -38), (0.7, -6)]}
    unit = Unit("ra2_allies_gi_skinned", root, anims,
                meta=base.meta, loop_anims=base.loop_anims)
    if ik:
        from .ik import bake_foot_ik
        chains = [(f"leg_{s}", f"leg_{s}_knee", (0.0, 0.05, sgn * 0.095))
                  for s, sgn in (("l", 1), ("r", -1))]
        bake_foot_ik(unit, chains, ground_y=0.055, stride=0.10, lift=0.08)
    return unit


def build_dog_skinned(ik=True):
    """狗变体：身体/头/尾刚性，四条腿连续蒙皮（髋+膝）；默认烘焙脚部 IK。"""
    base = RA2_BUILDERS["ra2_soviet_dog"]()
    root = base.root
    legs = []
    for side, x, z in (("fl", 0.32, 0.14), ("fr", 0.32, -0.14),
                       ("bl", -0.32, 0.14), ("br", -0.32, -0.14)):
        hip = (x, 0.54, z)
        knee = (x, 0.28, z)
        ankle = (x, 0.04, z)
        legs.append((f"leg_{side}", hip, knee, ankle))
    joints = _skinned_legs(base, legs, "knee", S_BODY, 0.065, 0.045)

    anims = copy.deepcopy(base.animations)
    for side in ("fl", "fr", "bl", "br"):
        anims["Walk"][f"leg_{side}_knee"] = {
            "rx": [(0.0, -4), (0.175, -32), (0.35, -4), (0.525, -32), (0.7, -4)]}
    unit = Unit("ra2_soviet_dog_skinned", root, anims,
                meta=base.meta, loop_anims=base.loop_anims)
    if ik:
        from .ik import bake_foot_ik
        chains = [(f"leg_{s}", f"leg_{s}_knee", (x, 0.04, z))
                  for s, x, z in (("fl", 0.32, 0.14), ("fr", 0.32, -0.14),
                                  ("bl", -0.32, 0.14), ("br", -0.32, -0.14))]
        bake_foot_ik(unit, chains, ground_y=0.05, stride=0.10, lift=0.06)
    return unit


SKINNED_BUILDERS = {
    "ra2_allies_gi_skinned": build_gi_skinned,
    "ra2_soviet_dog_skinned": build_dog_skinned,
}
