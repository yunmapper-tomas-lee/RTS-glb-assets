"""P3.5：两骨骼解析 IK（作者期烘焙到动画通道）。

当前骨架的腿/臂都绕节点 x 轴旋转（`rx`），所以 IK 在 y-z 平面内解析求解：
  thigh 角 a：从"向下 -y"绕 +x 旋转（a<0 → 脚朝 +z 摆）
  shin 相对角 b：膝弯曲
给定髋世界位置与目标踝位置，解出 (a, b) 后写回 hip/knee 的 `rx` 关键帧。

`solve_two_bone` 是纯函数；`bake_chain_ik` 可对任意 2 骨骼链（脚/手）使用，
`bake_foot_ik` 是脚部贴地的封装（目标 y = 地面 + 抬脚曲线，z 给一点步幅）。
"""
import math

from .model import node_globals, sample_anim


def _len_yz(a, b):
    return math.hypot(b[1] - a[1], b[2] - a[2])


def _solve_len(hip, target, l1, l2, bend=-1.0):
    dy = target[1] - hip[1]
    dz = target[2] - hip[2]
    dist = math.hypot(dy, dz)
    lo, hi = abs(l1 - l2) + 1e-4, l1 + l2 - 1e-4
    dist = max(lo, min(hi, dist))
    phi_t = math.atan2(dz, -dy)
    cos_d = (dist * dist - l1 * l1 - l2 * l2) / (2 * l1 * l2)
    cos_d = max(-1.0, min(1.0, cos_d))
    delta = bend * math.acos(cos_d)
    phi1 = phi_t - math.atan2(l2 * math.sin(delta), l1 + l2 * math.cos(delta))
    return math.degrees(-phi1), math.degrees(-delta)


def solve_two_bone(hip, knee, ankle, target, bend=-1.0):
    """返回 (a_deg, b_deg)：hip/knee 绕 x 的角度；bend=±1 选择膝盖朝向。

    腿长按传入的静息位置计算；运行时髋部位置可以变（rig 下沉/浮动），
    但骨骼长度不变——烘焙时请用 `_solve_len(bind 长度)` 版本。
    """
    return _solve_len(hip, target, _len_yz(hip, knee), _len_yz(knee, ankle), bend)


def _translation(m):
    return (m[0][3], m[1][3], m[2][3])


def _matrix_to_euler(m):
    """R = Rz·Ry·Rx 的逆解（度）；万向锁时 rz=0。"""
    sy = -m[2][0]
    sy = max(-1.0, min(1.0, sy))
    ry = math.asin(sy)
    if abs(math.cos(ry)) > 1e-6:
        rx = math.atan2(m[2][1], m[2][2])
        rz = math.atan2(m[1][0], m[0][0])
    else:
        rx = math.atan2(-m[1][2], m[1][1])
        rz = 0.0
    return math.degrees(rx), math.degrees(ry), math.degrees(rz)


def solve_two_bone_3d(shoulder, elbow, wrist, target, pole):
    """3D 两骨骼 IK：返回 (shoulder_euler_deg, elbow_rx_deg)。

    关键：肘部铰链轴必须在“肩—目标—pole”平面法向上，否则 2 自由度肩无法把
    前臂送到目标。这里直接构造肩的完整旋转矩阵（局部 x=铰链法向、局部 -y=上臂方向），
    再反解 euler，因此手/脚目标都能精确到达。
    """
    l1 = math.dist(shoulder, elbow)
    l2 = math.dist(elbow, wrist)
    dx, dy, dz = target[0] - shoulder[0], target[1] - shoulder[1], target[2] - shoulder[2]
    dist = math.sqrt(dx * dx + dy * dy + dz * dz)
    dist = max(abs(l1 - l2) + 1e-4, min(l1 + l2 - 1e-4, dist))
    base = (dx / dist, dy / dist, dz / dist)
    cos_a = (l1 * l1 + dist * dist - l2 * l2) / (2 * l1 * dist)
    cos_a = max(-1.0, min(1.0, cos_a))
    a = math.acos(cos_a)
    dot = pole[0] * base[0] + pole[1] * base[1] + pole[2] * base[2]
    p = (pole[0] - base[0] * dot, pole[1] - base[1] * dot, pole[2] - base[2] * dot)
    ln = math.sqrt(p[0] ** 2 + p[1] ** 2 + p[2] ** 2)
    if ln < 1e-9:
        p = (0.0, 1.0, 0.0)
        dot = p[1] * base[1]
        p = (p[0] - base[0] * dot, p[1] - base[1] * dot, p[2] - base[2] * dot)
        ln = math.sqrt(p[0] ** 2 + p[1] ** 2 + p[2] ** 2) or 1.0
    p = (p[0] / ln, p[1] / ln, p[2] / ln)
    dir1 = (base[0] * cos_a + p[0] * math.sin(a),
            base[1] * cos_a + p[1] * math.sin(a),
            base[2] * cos_a + p[2] * math.sin(a))
    # 局部 x（肘铰链）= 平面法向；局部 +y = -dir1；局部 z = x × y
    n = (base[1] * p[2] - base[2] * p[1],
         base[2] * p[0] - base[0] * p[2],
         base[0] * p[1] - base[1] * p[0])
    nl = math.sqrt(n[0] ** 2 + n[1] ** 2 + n[2] ** 2) or 1.0
    x_axis = (n[0] / nl, n[1] / nl, n[2] / nl)
    y_axis = (-dir1[0], -dir1[1], -dir1[2])
    z_axis = (x_axis[1] * y_axis[2] - x_axis[2] * y_axis[1],
              x_axis[2] * y_axis[0] - x_axis[0] * y_axis[2],
              x_axis[0] * y_axis[1] - x_axis[1] * y_axis[0])
    rm = [[x_axis[0], y_axis[0], z_axis[0]],
          [x_axis[1], y_axis[1], z_axis[1]],
          [x_axis[2], y_axis[2], z_axis[2]]]
    ex, ey, ez = target[0] - (shoulder[0] + l1 * dir1[0]), \
                 target[1] - (shoulder[1] + l1 * dir1[1]), \
                 target[2] - (shoulder[2] + l1 * dir1[2])
    en = math.sqrt(ex * ex + ey * ey + ez * ez) or 1.0
    ex, ey, ez = ex / en, ey / en, ez / en
    # v = R^T · dir2
    vx = rm[0][0] * ex + rm[1][0] * ey + rm[2][0] * ez
    vy = rm[0][1] * ex + rm[1][1] * ey + rm[2][1] * ez
    vz = rm[0][2] * ex + rm[1][2] * ey + rm[2][2] * ez
    bend = math.degrees(math.atan2(-vz, -vy))
    return _matrix_to_euler(rm), bend


def bake_hand_ik(unit, grips, *, anim="Fire", poles=None):
    """把手（wrist）IK 到固定目标并写入一段动画（常量关键帧）。

    grips: [(shoulder_name, elbow_name, wrist_pos, target_pos)]；wrist_pos 是绑定姿势
    下腕关节的世界坐标（手不在独立骨骼上，用手掌中心近似）。
    """
    bind = node_globals(unit.root)
    spec = unit.animations.setdefault(anim, {})
    dur = max((keys[-1][0] for props in spec.values() for keys in props.values()), default=0.3) or 0.3
    out = []
    for i, (shoulder, elbow, wrist_pos, target) in enumerate(grips):
        pole = (poles[i] if poles else (0.0, 0.5, 1.0))
        se, bend = solve_two_bone_3d(_translation(bind[shoulder]),
                                     _translation(bind[elbow]), wrist_pos, target, pole)
        spec[shoulder] = {"rx": [(0.0, round(se[0], 3)), (round(dur, 3), round(se[0], 3))],
                          "ry": [(0.0, round(se[1], 3)), (round(dur, 3), round(se[1], 3))],
                          "rz": [(0.0, round(se[2], 3)), (round(dur, 3), round(se[2], 3))]}
        spec[elbow] = {"rx": [(0.0, round(bend, 3)), (round(dur, 3), round(bend, 3))]}
        out.append((shoulder, se, bend))
    return out


def bake_chain_ik(unit, chains, targets_fn, *, anims=("Walk", "Idle"), samples=15, bend=-1.0):
    """把 2 骨骼 IK 烘焙进动画通道。

    chains: [(hip_name, knee_name, ankle_pos)]；ankle_pos 是绑定姿势下踝关节的世界坐标
            （踝不是独立节点，脚掌挂在 knee 上）。targets_fn(chain, t, duration, pose_globals)
            返回目标踝世界坐标 (x, y, z)。
    覆盖 hip/knee 的 rx 通道（原通道被替换），返回写入的关键帧数。
    """
    bind = node_globals(unit.root)
    count = 0
    for anim_name in anims:
        spec = unit.animations.get(anim_name)
        if not spec:
            continue
        dur = max((keys[-1][0] for props in spec.values() for keys in props.values()), default=0.0)
        if dur <= 0:
            continue
        ts = [dur * i / (samples - 1) for i in range(samples)]
        per_chain = {hip: ([], []) for hip, _k, _a in chains}
        for t in ts:
            pose = sample_anim(unit, anim_name, t)
            globs = node_globals(unit.root, pose)
            for hip, knee, ankle_pos in chains:
                hp = _translation(globs[hip])
                bp = _translation(bind[hip])
                l1 = _len_yz(bp, _translation(bind[knee]))
                l2 = _len_yz(_translation(bind[knee]), ankle_pos)
                target = targets_fn((hip, knee, ankle_pos), t, dur, globs)
                a, b = _solve_len(hp, target, l1, l2, bend=bend)
                per_chain[hip][0].append((round(t, 4), round(a, 3)))
                per_chain[hip][1].append((round(t, 4), round(b, 3)))
        for hip, knee, _ankle in chains:
            a_keys, b_keys = per_chain[hip]
            spec.setdefault(hip, {})["rx"] = a_keys
            spec.setdefault(knee, {})["rx"] = b_keys
        count += len(ts) * len(chains)
    return count


def bake_foot_ik(unit, chains, *, ground_y, stride=0.10, lift=0.09, samples=33,
                 anims=("Walk", "Idle"), bend=-1.0):
    """脚部贴地 + planted foot（P3.6）。

    chains: [(hip, knee, ankle_bone, phase)]。Walk 用交替相位：
      - 支撑相（半周期）：脚踝固定在 (base_z, ground_y)，不滑步；
      - 摆动相：抬起 + 前后摆，脚掌按 `-(hip+knee)` 保持水平。
    Idle：双脚静止贴地。所有角度写入 hip/knee/ankle 的 `rx` 关键帧。
    """
    bind = node_globals(unit.root)
    for anim in anims:
        spec = unit.animations.get(anim)
        if not spec:
            continue
        dur = max((keys[-1][0] for props in spec.values() for keys in props.values()), default=0.0)
        if dur <= 0:
            continue
        ts = [dur * i / (samples - 1) for i in range(samples)]
        keys = {c[0]: {"hip": [], "knee": [], "ankle": []} for c in chains}
        for t in ts:
            pose = sample_anim(unit, anim, t)
            globs = node_globals(unit.root, pose)
            for hip, knee, ankle, phase in chains:
                hp = _translation(globs[hip])
                kp = _translation(bind[knee])
                ap = _translation(bind[ankle])
                if anim == "Idle":
                    target = (hp[0], ground_y, ap[2])
                    extra = 0.0
                else:
                    p = (2 * math.pi * t / dur + phase) % (2 * math.pi)
                    if p < math.pi:                       # 支撑相：钉在原地
                        target = (hp[0], ground_y, ap[2])
                        extra = 0.0
                    else:                                  # 摆动相：抬脚 + 前后摆
                        s = (p - math.pi) / math.pi
                        y = ground_y + lift * math.sin(math.pi * s)
                        z = ap[2] + stride * math.sin(math.pi * s)
                        target = (hp[0], y, z)
                        extra = 10.0 * math.sin(math.pi * s)   # 脚尖上翘
                bp = _translation(bind[hip])
                a, b = _solve_len(hp, target, _len_yz(bp, kp), _len_yz(kp, ap), bend=bend)
                keys[hip]["hip"].append((round(t, 4), round(a, 3)))
                keys[hip]["knee"].append((round(t, 4), round(b, 3)))
                keys[hip]["ankle"].append((round(t, 4), round(-(a + b) + extra, 3)))
        for hip, knee, ankle, _phase in chains:
            spec.setdefault(hip, {})["rx"] = keys[hip]["hip"]
            spec.setdefault(knee, {})["rx"] = keys[hip]["knee"]
            spec.setdefault(ankle, {})["rx"] = keys[hip]["ankle"]
    return None

