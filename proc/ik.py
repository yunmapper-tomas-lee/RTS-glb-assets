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


def solve_two_bone_3d(shoulder, elbow, wrist, target, pole):
    """3D 两骨骼 IK（肩 3 自由度 + 肘铰链）：用于手/脚精确到位。

    关键：肘部铰链轴必须在“肩—目标—pole”平面法向上，否则 2 自由度肩无法把
    前臂送到目标。这里直接构造肩的完整旋转矩阵（局部 x=铰链法向、局部 -y=上臂方向），
    再反解 euler，因此手/脚目标都能精确到达。
    """
    return _solve_3d_len(shoulder, target, math.dist(shoulder, elbow),
                         math.dist(elbow, wrist), pole)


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


def _solve_3d_len(shoulder, target, l1, l2, pole):
    """给定骨骼长度与肩位置/目标，解 (shoulder_euler_deg, elbow_rx_deg)。"""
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


def bake_hand_ik_nodes(unit, grips, *, anim="Fire", samples=9, poles=None):
    """手 IK 跟随挂点（P3.8）：目标节点随时间移动（如枪的后坐/换弹），逐采样求解。

    grips: [(shoulder_name, elbow_name, wrist_node_name, target_node_name)]；
    wrist/target 节点都在根空间（绑定姿势 = 静态 TRS），每帧用 `node_globals`
    取当前姿势下的世界位置，再按绑定骨骼长度解 IK。
    采样时间 = 均匀采样 ∪ 目标节点（枪/握把）自身的关键帧时间：后坐峰值是尖峰，
    只按均匀采样会漏掉峰值，手就会短暂脱开握把。
    """
    bind = node_globals(unit.root)
    spec = unit.animations.setdefault(anim, {})
    dur = max((keys[-1][0] for props in spec.values() for keys in props.values()), default=0.3) or 0.3
    ts = {round(dur * i / (samples - 1), 4) for i in range(samples)}
    parent = {}
    for n in unit.root.walk():
        for c in n.children:
            parent[c.name] = n.name
    for _sh, _el, _w, target_node in grips:
        name = target_node
        while name is not None:                     # 目标自身及其祖先（gun→rig）的关键帧
            for keys in spec.get(name, {}).values():
                ts.update(round(t, 4) for t, _v in keys)
            name = parent.get(name)
    ts = sorted(ts)
    per = {g[0]: {"s": [], "e": []} for g in grips}
    for t in ts:
        pose = sample_anim(unit, anim, t)
        globs = node_globals(unit.root, pose)
        for i, (shoulder, elbow, wrist_node, target_node) in enumerate(grips):
            pole = poles[i] if poles else (0.0, 0.5, 1.0)
            bp = _translation(bind[shoulder])
            l1 = math.dist(bp, _translation(bind[elbow]))
            l2 = math.dist(_translation(bind[elbow]), _translation(bind[wrist_node]))
            se, bend = _solve_3d_len(_translation(globs[shoulder]),
                                     _translation(globs[target_node]), l1, l2, pole)
            per[shoulder]["s"].append((round(t, 4), [round(v, 3) for v in se]))
            per[shoulder]["e"].append((round(t, 4), round(bend, 3)))
    for shoulder, elbow, _w, _t in grips:
        ss = per[shoulder]["s"]
        spec[shoulder] = {
            "rx": [(t, v[0]) for t, v in ss],
            "ry": [(t, v[1]) for t, v in ss],
            "rz": [(t, v[2]) for t, v in ss],
        }
        spec[elbow] = {"rx": per[shoulder]["e"]}
    return None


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


def _sole_pitch(sole):
    """由脚跟/脚尖两个鞋底局部点求脚掌俯仰（绕 z）与选定点的 y 偏移。"""
    (hx, hy, _hz), (tx, ty, _tz) = sole
    phi = math.atan2(-(ty - hy), tx - hx)
    offset = hx * math.sin(phi) + hy * math.cos(phi)
    return phi, offset


def _rx3(deg):
    a = math.radians(deg)
    c, s = math.cos(a), math.sin(a)
    return [[1.0, 0.0, 0.0], [0.0, c, -s], [0.0, s, c]]


def _rz3(deg):
    a = math.radians(deg)
    c, s = math.cos(a), math.sin(a)
    return [[c, -s, 0.0], [s, c, 0.0], [0.0, 0.0, 1.0]]


def _mul3(a, b):
    return [[sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)] for i in range(3)]


def bake_foot_ik(unit, chains, *, ground_y, stride=0.10, lift=0.09, samples=33,
                 anims=("Walk", "Idle"), bend=-1.0,
                 sole=((-0.035, -0.08, 0.0), (0.10, -0.065, 0.0))):
    """脚部贴地 + planted foot + 脚底双点约束（P3.8）。

    chains: [(hip, knee, ankle, toe, phase)]。脚掌俯仰 φ 由鞋底前后两点求出：
      tanφ = -(toe_y-heel_y)/(toe_x-heel_x)，再令踝高 = ground - (heel 点旋转后的 y 偏移)。
    这样支撑相脚跟/脚尖同时贴地；摆动相抬脚，脚趾顺带下压。
    """
    bind = node_globals(unit.root)
    phi, offset = _sole_pitch(sole)
    ankle_target_y = ground_y - offset
    toe_bottom = (0.0, -0.02, 0.0)          # 脚趾盒底面（相对 toe 节点）
    for anim in anims:
        spec = unit.animations.get(anim)
        if not spec:
            continue
        dur = max((keys[-1][0] for props in spec.values() for keys in props.values()), default=0.0)
        if dur <= 0:
            continue
        ts = [dur * i / (samples - 1) for i in range(samples)]
        keys = {c[0]: {"hip": [], "knee": [], "ankle": [], "toe": []} for c in chains}
        for t in ts:
            pose = sample_anim(unit, anim, t)
            globs = node_globals(unit.root, pose)
            for hip, knee, ankle, toe, phase in chains:
                hp = _translation(globs[hip])
                kp = _translation(bind[knee])
                ap = _translation(bind[ankle])
                if anim == "Idle":
                    target = (hp[0], ankle_target_y, ap[2])
                    toe_rz = 0.0
                else:
                    p = (2 * math.pi * t / dur + phase) % (2 * math.pi)
                    if p < math.pi:                       # 支撑相：钉在原地
                        target = (hp[0], ankle_target_y, ap[2])
                        toe_rz = 0.0
                    else:                                  # 摆动相：抬脚 + 前后摆
                        s = (p - math.pi) / math.pi
                        target = (hp[0], ankle_target_y + lift * math.sin(math.pi * s),
                                  ap[2] + stride * math.sin(math.pi * s))
                        toe_rz = -12.0 * math.sin(math.pi * s)
                bp = _translation(bind[hip])
                a, b = _solve_len(hp, target, _len_yz(bp, kp), _len_yz(kp, ap), bend=bend)
                # 脚掌世界俯仰 = Rz(φ)：ankle 本地旋转 = Rx(-(a+b)) · Rz(φ)
                local = _mul3(_rx3(-(a + b)), _rz3(math.degrees(phi)))
                arx, ary, arz = _matrix_to_euler(local)
                keys[hip]["hip"].append((round(t, 4), round(a, 3)))
                keys[hip]["knee"].append((round(t, 4), round(b, 3)))
                keys[hip]["ankle"].append((round(t, 4), round(arx, 3)))
                keys[hip]["toe"].append((round(t, 4), round(toe_rz, 3)))
                keys[hip].setdefault("ay", []).append((round(t, 4), round(ary, 3)))
                keys[hip].setdefault("az", []).append((round(t, 4), round(arz, 3)))
        for hip, knee, ankle, toe, _phase in chains:
            spec.setdefault(hip, {})["rx"] = keys[hip]["hip"]
            spec.setdefault(knee, {})["rx"] = keys[hip]["knee"]
            spec.setdefault(ankle, {})["rx"] = keys[hip]["ankle"]
            spec.setdefault(ankle, {})["ry"] = keys[hip]["ay"]
            spec.setdefault(ankle, {})["rz"] = keys[hip]["az"]
            spec.setdefault(toe, {})["rz"] = keys[hip]["toe"]
    return None
