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
from .ra2_units import A_DARK, GREEN, RUBBER, S_BODY, RA2_BUILDERS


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


def _to_rig(unit):
    """把原根节点的动画/刚性零件/骨骼挪到子节点 rig，根只留蒙皮 mesh。"""
    root = unit.root
    if any(c.name == "rig" for c in root.children):
        return root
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
    return root


def _finish_skin(root, tubes, joints, color):
    mesh = _combine(tubes, tuple(joints))
    root.part(mesh, color)
    return mesh


GI_SOLE = ((-0.035, -0.080, 0.0), (0.100, -0.065, 0.0))   # heel/toe 鞋底局部点（ankle 系）
DOG_SOLE = ((-0.030, -0.065, 0.0), (0.090, -0.0525, 0.0))


def _leg_chain(root, leg_name, knee_name, ankle_name, hip, knee, ankle, r0, r1,
               heel_size=(0.11, 0.04, 0.13), heel_center=(-0.035, -0.06, 0.0),
               toe_center=(0.10, -0.045, 0.0), toe_size=(0.09, 0.04, 0.12)):
    """hip → knee → ankle(+toe) 骨骼 + 连续蒙皮管；脚跟/脚尖两段鞋底挂在 ankle/toe 上。"""
    leg = _find(root, leg_name)
    leg.parts = []
    knee_node = leg.add(Node(knee_name, pos=(0.0, -(hip[1] - knee[1]), 0.0)))
    ankle_node = knee_node.add(Node(ankle_name, pos=(0.0, -(knee[1] - ankle[1]), 0.0)))
    ankle_node.part(geom.transformed(geom.box(heel_size), heel_center), RUBBER)
    toe = ankle_node.add(Node(f"{leg_name}_toe", pos=toe_center))
    toe.part(geom.box(toe_size), RUBBER)
    samples = _limb_samples(hip, knee, ankle, leg_name, knee_name, r0, r1)
    return _tube(*samples)


def _arm_chain(root, arm_name, elbow_name, shoulder, elbow, wrist, r0, r1):
    """shoulder → elbow 骨骼 + 连续蒙皮管；手掌/手指刚性挂在 wrist 的 hand 节点上。"""
    side = arm_name.rsplit("_", 1)[-1]
    hand_name = f"hand_{side}"
    arm = _find(root, arm_name)
    old_hand = None
    for mesh, color, shiny in arm.parts:
        if color == (208, 160, 128):          # SKIN：保留手掌（刚性）
            old_hand = (mesh, color, shiny)
    arm.parts = []
    elbow_node = arm.add(Node(elbow_name, pos=(0.0, -(shoulder[1] - elbow[1]), 0.0)))
    hand = elbow_node.add(Node(hand_name, pos=(0.0, -(elbow[1] - wrist[1]), 0.0)))
    if old_hand is not None:
        hand.part(geom.transformed(old_hand[0], (0.0, shoulder[1] - wrist[1], 0.0)),
                  old_hand[1], old_hand[2])
    fingers = []
    for k, zoff in enumerate((-0.032, 0.0, 0.032)):
        f = hand.add(Node(f"finger_{side}_{k}", pos=(0.02, -0.055, zoff)))
        f.part(geom.box((0.032, 0.09, 0.024)), (208, 160, 128))
        fingers.append(f.name)
    samples = _limb_samples(shoulder, elbow, wrist, arm_name, elbow_name, r0, r1)
    return _tube(*samples), hand_name, fingers


def _skinned_legs(unit, legs, knee_suffix, colors, r0, r1):
    """兼容旧调用：只做腿（返回 joints，方便测试/演示）。"""
    root = _to_rig(unit)
    joints, tubes = [], []
    for leg_name, hip, knee, ankle in legs:
        knee_name = f"{leg_name}_{knee_suffix}"
        ankle_name = f"{leg_name}_ankle"
        tubes.append(_leg_chain(root, leg_name, knee_name, ankle_name, hip, knee, ankle, r0, r1))
        joints.extend([leg_name, knee_name])
    _finish_skin(root, tubes, joints, colors)
    return joints


def _dip_rig(unit, anim, dip):
    """把原 root 的抬升 bob 改成下沉：腿长有限，髋部上抬会让脚无法贴地（IK 不可达）。"""
    spec = unit.animations.get(anim)
    if not spec or "rig" not in spec:
        return
    keys = spec["rig"].get("ty")
    if not keys:
        return
    dur = keys[-1][0]
    spec["rig"]["ty"] = [(0.0, 0.0), (round(dur / 2, 4), -dip), (dur, 0.0)]


def _gun_fire_anim(unit, gun_name="gun", dur=0.3):
    """枪的独立 Fire 动画：后坐 + 上跳，再回到静止。

    注意本管线的关键帧是**绝对值**（不是相对偏移）：tx/ty 必须写成 base + 偏移。
    """
    node = _find(unit.root, gun_name)
    bx, by = node.pos[0], node.pos[1]
    unit.animations["Fire"][gun_name] = {
        "tx": [(0.0, bx), (0.05, bx - 0.12), (0.14, bx - 0.06), (dur, bx)],
        "ty": [(0.0, by), (0.05, by + 0.015), (0.14, by + 0.008), (dur, by)],
        "rz": [(0.0, 0.0), (0.05, 2.5), (0.14, 1.2), (dur, 0.0)],
    }


def _gun_reload_anim(unit, gun_name="gun", mag_name="mag", dur=1.0):
    """换弹：枪上抬、弹匣下坠再插回；手 IK 会跟随枪的握把关键帧重新烘焙。"""
    gun = _find(unit.root, gun_name)
    mag = _find(unit.root, mag_name)
    bx, by, bz = gun.pos
    mx, my, mz = mag.pos
    unit.animations["Reload"] = {
        gun_name: {
            "tx": [(0.0, bx), (0.2, bx - 0.03), (0.55, bx - 0.03), (0.85, bx)],
            "ty": [(0.0, by), (0.2, by + 0.03), (0.55, by + 0.03), (0.85, by)],
            "rz": [(0.0, 0.0), (0.2, -24.0), (0.55, -24.0), (0.85, 0.0)],
        },
        mag_name: {
            "ty": [(0.0, my), (0.22, my), (0.32, my - 0.2),
                   (0.6, my - 0.2), (0.7, my), (1.0, my)],
        },
    }


def build_gi_skinned(ik=True, hand_ik=True):
    """GI 变体：躯干/头/枪刚性；双腿 + 双臂连续蒙皮；脚部双点 IK、Fire 枪独立动画 + 手跟随握把。"""
    base = RA2_BUILDERS["ra2_allies_gi"]()
    root = _to_rig(base)
    rig = _find(root, "rig")
    gun = rig.add(Node("gun", pos=(0.28, 1.08, 0.12)))
    gun.add(Node("grip_rear", pos=(-0.18, -0.04, 0.0)))
    gun.add(Node("grip_front", pos=(0.07, -0.04, 0.0)))
    mag = gun.add(Node("mag", pos=(0.04, -0.12, 0.0)))
    mag.part(geom.box((0.06, 0.16, 0.08)), A_DARK)
    leg_tubes, arm_tubes, joints, fingers = [], [], [], []
    legs = []
    for side, sgn in (("l", 1), ("r", -1)):
        z = sgn * 0.095
        hip, knee, ankle = (0.0, 0.78, z), (0.0, 0.40, z), (0.0, 0.05, z)
        legs.append((f"leg_{side}", hip, knee, ankle))
        knee_name, ankle_name = f"leg_{side}_knee", f"leg_{side}_ankle"
        leg_tubes.append(_leg_chain(root, f"leg_{side}", knee_name, ankle_name,
                                    hip, knee, ankle, 0.075, 0.05))
        joints.extend([f"leg_{side}", knee_name])
    for side, sgn in (("l", 1), ("r", -1)):
        z = sgn * 0.235
        shoulder, elbow, wrist = (0.0, 1.32, z), (0.0, 1.10, z), (0.0, 0.82, z)
        elbow_name = f"arm_{side}_elbow"
        tube, _hand, fs = _arm_chain(root, f"arm_{side}", elbow_name,
                                     shoulder, elbow, wrist, 0.058, 0.045)
        arm_tubes.append(tube)
        fingers.extend(fs)
        joints.extend([f"arm_{side}", elbow_name])
    _finish_skin(root, leg_tubes, joints, A_DARK)
    _finish_skin(root, arm_tubes, joints, GREEN)

    anims = copy.deepcopy(base.animations)
    unit = Unit("ra2_allies_gi_skinned", root, anims,
                meta=base.meta, loop_anims=base.loop_anims)
    if ik:
        from .ik import bake_foot_ik
        _dip_rig(unit, "Walk", 0.012)
        _dip_rig(unit, "Idle", 0.005)
        chains = [(f"leg_{s}", f"leg_{s}_knee", f"leg_{s}_ankle", f"leg_{s}_toe",
                   0.0 if s == "l" else math.pi) for s in ("l", "r")]
        bake_foot_ik(unit, chains, ground_y=0.0, stride=0.09, lift=0.07,
                     sole=GI_SOLE)
    if hand_ik:
        from .ik import bake_hand_ik_nodes
        _gun_fire_anim(unit)                        # 先写枪的独立动画
        grips = [("arm_l", "arm_l_elbow", "hand_l", "grip_front"),
                 ("arm_r", "arm_r_elbow", "hand_r", "grip_rear")]
        bake_hand_ik_nodes(unit, grips, anim="Fire", samples=9,
                           poles=[(0.0, 0.4, 1.0), (0.0, 0.4, -1.0)])
        _gun_reload_anim(unit)
        bake_hand_ik_nodes(unit, grips, anim="Reload", samples=9,
                           poles=[(0.0, 0.4, 1.0), (0.0, 0.4, -1.0)])
        for name in fingers:                        # Fire 时手指收拢；Reload 半松
            unit.animations["Fire"][name] = {"rx": [(0.0, -70), (0.3, -70)]}
            unit.animations["Reload"][name] = {
                "rx": [(0.0, -20), (0.25, -5), (0.55, -5), (0.85, -20), (1.0, -20)]}
    return unit


def build_dog_skinned(ik=True):
    """狗变体：身体/头/尾刚性，四条腿连续蒙皮（髋+膝+踝）；默认 planted-foot IK。"""
    base = RA2_BUILDERS["ra2_soviet_dog"]()
    root = _to_rig(base)
    tubes, joints = [], []
    legs = []
    for side, x, z in (("fl", 0.32, 0.14), ("fr", 0.32, -0.14),
                       ("bl", -0.32, 0.14), ("br", -0.32, -0.14)):
        hip, knee, ankle = (x, 0.54, z), (x, 0.28, z), (x, 0.04, z)
        legs.append((f"leg_{side}", hip, knee, ankle))
        knee_name, ankle_name = f"leg_{side}_knee", f"leg_{side}_ankle"
        tubes.append(_leg_chain(root, f"leg_{side}", knee_name, ankle_name,
                                hip, knee, ankle, 0.065, 0.045,
                                heel_size=(0.10, 0.04, 0.11), heel_center=(-0.03, -0.045, 0.0),
                                toe_center=(0.09, -0.035, 0.0), toe_size=(0.08, 0.035, 0.10)))
        joints.extend([f"leg_{side}", knee_name])
    _finish_skin(root, tubes, joints, S_BODY)

    anims = copy.deepcopy(base.animations)
    unit = Unit("ra2_soviet_dog_skinned", root, anims,
                meta=base.meta, loop_anims=base.loop_anims)
    if ik:
        from .ik import bake_foot_ik
        _dip_rig(unit, "Walk", 0.02)
        _dip_rig(unit, "Idle", 0.008)
        phases = {"fl": 0.0, "br": 0.0, "fr": math.pi, "bl": math.pi}   # 对角小跑
        chains = [(f"leg_{s}", f"leg_{s}_knee", f"leg_{s}_ankle", f"leg_{s}_toe", phases[s])
                  for s in phases]
        bake_foot_ik(unit, chains, ground_y=0.0, stride=0.10, lift=0.06,
                     sole=DOG_SOLE)
    return unit


SKINNED_BUILDERS = {
    "ra2_allies_gi_skinned": build_gi_skinned,
    "ra2_soviet_dog_skinned": build_dog_skinned,
}
