"""参数化单位模型核心：节点树 + 几何体 + 动画采样（y-up，与 glTF 一致）。

约定：
- 坐标系 y-up，+x 为模型前方，单位"格"≈ 1 米；
- 节点 TRS：pos(平移) / rot(欧拉角, 度, 应用顺序 x→y→z) / scale；
- 动画为节点属性覆盖：{"节点名": {"rx": [(t, 角度), ...], "ty": [...], "s": [...]}}；
- 渲染器与 GLB 导出共用同一采样语义。
"""
import math

from . import dmath
from typing import TypedDict

# 动画数据结构别名（供类型标注与阅读；运行时仍是普通 dict/list）
Keyframe = tuple[float, float]
Keys = list[Keyframe]                      # 单通道关键帧，t 升序
NodeChannels = dict[str, Keys]             # {"rx": [...], "ty": [...]}
AnimationSpec = dict[str, NodeChannels]    # {节点名: 通道}
AnimationSet = dict[str, AnimationSpec]    # {"Idle": {...}, "Walk": {...}, "Fire": {...}}


class UnitMeta(TypedDict, total=False):
    """引擎读取的 RTS 元数据（写进 GLB 根 extras 与 sprite meta.json）。"""

    unitType: str            # infantry/dog/tracked/wheeled/air/sea/building
    speed: float             # 建议移速（格/秒）
    walkCycleDistance: float  # Walk 每循环位移（格），用于算播放速率
    footprint: list[float]   # 预留：占地尺寸


# 循环播放的动画轨：其余（Fire 等）为一次性动作
LOOP_ANIM_NAMES = frozenset({"Idle", "Walk", "Move"})


# ---------- 4x4 矩阵（行主序，点右乘） ----------

def mat_identity():
    return [[1.0 if i == j else 0.0 for j in range(4)] for i in range(4)]


# 跨平台确定性：Windows(UCRT) 与 glibc 的 sin/cos 可能差 1 ulp，直接进入 GLB 会让
# 同一单位在 Linux CI 上算出不同字节。所有 libm 结果先量化到 1e-6（几何精度 1 微米），
# 下游只用四则运算/sqrt（IEEE 正确舍入），从而 Windows 与 Linux 产物逐字节一致。
QUANT = 1e-6


def quantize(x):
    """量化到 1e-6 并把 -0.0 归一成 0.0（否则 struct.pack 字节不同）。"""
    r = round(x, 6)
    return 0.0 if r == 0.0 else r


def mat_mul(a, b):
    return [[sum(a[i][k] * b[k][j] for k in range(4)) for j in range(4)] for i in range(4)]


def mat_trs(pos, rot_deg, scale):
    """T·Rz·Ry·Rx·S"""
    rx, ry, rz = (math.radians(v) for v in rot_deg)
    cx, sx = dmath.cos(rx), dmath.sin(rx)
    cy, sy = dmath.cos(ry), dmath.sin(ry)
    cz, sz = dmath.cos(rz), dmath.sin(rz)
    # R = Rz @ Ry @ Rx
    r = [
        [cz * cy, cz * sy * sx - sz * cx, cz * sy * cx + sz * sx],
        [sz * cy, sz * sy * sx + cz * cx, sz * sy * cx - cz * sx],
        [-sy, cy * sx, cy * cx],
    ]
    m = mat_identity()
    for i in range(3):
        for j in range(3):
            m[i][j] = quantize(r[i][j] * scale[j])
        m[i][3] = quantize(pos[i])
    return m


def mat_apply(m, v):
    x, y, z = v
    return (
        m[0][0] * x + m[0][1] * y + m[0][2] * z + m[0][3],
        m[1][0] * x + m[1][1] * y + m[1][2] * z + m[1][3],
        m[2][0] * x + m[2][1] * y + m[2][2] * z + m[2][3],
    )


def mat_inv(m):
    """4x4 逆（高斯-约当）；矩阵奇异时抛 ValueError（如节点 scale 含 0）。"""
    n = 4
    a = [row[:] + [1.0 if i == j else 0.0 for j in range(n)] for i, row in enumerate(m)]
    for col in range(n):
        piv = max(range(col, n), key=lambda r: abs(a[r][col]))
        if abs(a[piv][col]) < 1e-12:
            raise ValueError("矩阵奇异：含 0 缩放，无法求逆")
        a[col], a[piv] = a[piv], a[col]
        d = a[col][col]
        a[col] = [v / d for v in a[col]]
        for r in range(n):
            if r != col and a[r][col]:
                f = a[r][col]
                a[r] = [rv - f * cv for rv, cv in zip(a[r], a[col])]
    return [row[n:] for row in a]


def node_globals(root, pose=None):
    """节点名 → 4x4 世界矩阵。pose=None 时用静态 TRS（即绑定姿势）。"""
    out = {}

    def rec(node, pm):
        if pose is not None and node.name in pose:
            pos, rot, sc = pose[node.name]
        else:
            pos, rot, sc = node.pos, node.rot, node.scale
        m = mat_mul(pm, mat_trs(pos, rot, sc))
        out[node.name] = m
        for c in node.children:
            rec(c, m)

    rec(root, mat_identity())
    return out


# ---------- 四元数（GLB 动画输出用） ----------

def quat_axis(axis, deg):
    h = math.radians(deg) * 0.5
    s = dmath.sin(h)
    return [quantize(axis[0] * s), quantize(axis[1] * s), quantize(axis[2] * s),
            quantize(dmath.cos(h))]


def quat_mul(a, b):
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    return [
        aw * bx + ax * bw + ay * bz - az * by,
        aw * by - ax * bz + ay * bw + az * bx,
        aw * bz + ax * by - ay * bx + az * bw,
        aw * bw - ax * bx - ay * by - az * bz,
    ]


def euler_to_quat(rot_deg):
    """与 mat_trs 一致：先 x 后 y 再 z，即 q = qz ⊗ qy ⊗ qx。"""
    qx = quat_axis((1, 0, 0), rot_deg[0])
    qy = quat_axis((0, 1, 0), rot_deg[1])
    qz = quat_axis((0, 0, 1), rot_deg[2])
    q = quat_mul(qz, quat_mul(qy, qx))
    return [quantize(c) for c in q]


# ---------- 模型结构 ----------

class Node:
    __slots__ = ("name", "pos", "rot", "scale", "parts", "children")

    def __init__(self, name, pos=(0.0, 0.0, 0.0), rot=(0.0, 0.0, 0.0), scale=(1.0, 1.0, 1.0)):
        self.name = name
        self.pos = list(pos)
        self.rot = list(rot)
        self.scale = list(scale)
        self.parts = []       # list[(Mesh, rgb, shiny)]，mesh 已用 transformed() 摆好局部位置
        self.children = []

    def add(self, child):
        self.children.append(child)
        return child

    def part(self, mesh, color, shiny=False):
        """shiny=True 的部件在渲染中带高光、在 GLB 中使用金属/低粗糙度材质。"""
        self.parts.append((mesh, tuple(color), bool(shiny)))
        return self

    def walk(self):
        yield self
        for c in self.children:
            yield from c.walk()


class Unit:
    __slots__ = ("name", "root", "animations", "meta", "loop_anims")

    def __init__(self, name: str, root: Node, animations: AnimationSet | None = None,
                 meta: UnitMeta | None = None, loop_anims=None):
        self.name = name
        self.root = root
        self.animations: AnimationSet = animations or {}
        self.meta: UnitMeta = meta or {}
        # 循环播放的动画名集合；None = 走 RTS 默认（LOOP_ANIM_NAMES）。
        # legacy 写实单位用 LEGACY_LOOP_ANIMS，保证 GLB extras 与 meta.json 一致。
        self.loop_anims = frozenset(loop_anims) if loop_anims is not None else LOOP_ANIM_NAMES

    def find(self, name):
        for n in self.root.walk():
            if n.name == name:
                return n
        raise KeyError(f"节点不存在: {name}")

    def nodes(self):
        return list(self.root.walk())


# ---------- 动画采样 ----------

def _lerp_keys(keys, t):
    """keys: [(t, v)] 已按 t 升序；返回线性插值（clamp 两端）。"""
    if t <= keys[0][0]:
        return keys[0][1]
    if t >= keys[-1][0]:
        return keys[-1][1]
    for i in range(len(keys) - 1):
        t0, v0 = keys[i]
        t1, v1 = keys[i + 1]
        if t0 <= t <= t1:
            f = (t - t0) / (t1 - t0) if t1 > t0 else 0.0
            if isinstance(v0, (tuple, list)):
                return tuple(a + (b - a) * f for a, b in zip(v0, v1))
            return v0 + (v1 - v0) * f
    return keys[-1][1]


def sample_anim(unit, anim_name, t):
    """返回 {node_name: (pos, rot, scale)} 在 t 时刻的完整 TRS（含未动画属性的基础值）。"""
    spec = unit.animations[anim_name]
    out = {}
    for node in unit.nodes():
        pos = list(node.pos)
        rot = list(node.rot)
        sc = list(node.scale)
        props = spec.get(node.name)
        if props:
            for prop, keys in props.items():
                v = _lerp_keys(keys, t)
                if prop == "tx":
                    pos[0] = v
                elif prop == "ty":
                    pos[1] = v
                elif prop == "tz":
                    pos[2] = v
                elif prop == "rx":
                    rot[0] = v
                elif prop == "ry":
                    rot[1] = v
                elif prop == "rz":
                    rot[2] = v
                elif prop == "s":
                    sc = [v, v, v]
                elif prop in ("sx", "sy", "sz"):
                    sc["xyz".index(prop[-1])] = v
        out[node.name] = (pos, rot, sc)
    return out


def anim_duration(spec):
    """动画时长 = 全部通道最后一帧时间的最大值。"""
    dur = 0.0
    for props in spec.values():
        for keys in props.values():
            dur = max(dur, keys[-1][0])
    return dur


def anim_extras(unit, name, spec, *, loop_names=None):
    """clip extras 的唯一来源：GLB（glb.py）与 sprite meta.json（main.py）共用。

    之前这里是两份副本（"新增第四轨必须改两处"）：现在只改这一处。
    duration 统一保留 3 位小数，保证 GLB 与 meta.json 的数值一致。
    loop 集合优先用 unit.loop_anims（legacy 单位自带 LEGACY_LOOP_ANIMS），
    这样 GLB extras 与 meta.json 对同一单位永远一致。
    """
    if loop_names is None:
        loop_names = getattr(unit, "loop_anims", None) or LOOP_ANIM_NAMES
    extras = {"duration": round(anim_duration(spec), 3),
              "loop": name in loop_names}
    cycle = (unit.meta or {}).get("walkCycleDistance")
    if name == "Walk" and cycle:
        extras["cycleDistance"] = cycle
    return extras
