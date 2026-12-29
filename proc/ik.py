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


def solve_two_bone(hip, knee, ankle, target, bend=-1.0):
    """返回 (a_deg, b_deg)：hip/knee 绕 x 的角度；bend=±1 选择膝盖朝向。"""
    l1 = _len_yz(hip, knee)
    l2 = _len_yz(knee, ankle)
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


def _translation(m):
    return (m[0][3], m[1][3], m[2][3])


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
                kp = _translation(bind[knee])
                target = targets_fn((hip, knee, ankle_pos), t, dur, globs)
                a, b = solve_two_bone(hp, kp, ankle_pos, target, bend=bend)
                per_chain[hip][0].append((round(t, 4), round(a, 3)))
                per_chain[hip][1].append((round(t, 4), round(b, 3)))
        for hip, knee, _ankle in chains:
            a_keys, b_keys = per_chain[hip]
            spec.setdefault(hip, {})["rx"] = a_keys
            spec.setdefault(knee, {})["rx"] = b_keys
        count += len(ts) * len(chains)
    return count


def bake_foot_ik(unit, chains, *, ground_y, stride=0.10, lift=0.09, samples=15,
                 anims=("Walk", "Idle"), bend=-1.0):
    """脚部贴地：目标踝 y = ground_y + 抬脚，z = 绑定踝 z + 步幅摆。"""
    bind = node_globals(unit.root)
    base_z = {c[0]: c[2][2] for c in chains}

    def targets(chain, t, dur, _globs):
        hip = chain[0]
        phase = 2 * math.pi * t / dur
        y = ground_y + max(0.0, lift * math.sin(phase))
        z = base_z[hip] + stride * math.sin(phase)
        return (0.0, y, z)

    return bake_chain_ik(unit, chains, targets, anims=anims, samples=samples, bend=bend)
