"""参数化单位模型核心：节点树 + 几何体 + 动画采样（y-up，与 glTF 一致）。

约定：
- 坐标系 y-up，+x 为模型前方，单位"格"≈ 1 米；
- 节点 TRS：pos(平移) / rot(欧拉角, 度, 应用顺序 x→y→z) / scale；
- 动画为节点属性覆盖：{"节点名": {"rx": [(t, 角度), ...], "ty": [...], "s": [...]}}；
- 渲染器与 GLB 导出共用同一采样语义。
"""
import math


# ---------- 4x4 矩阵（行主序，点右乘） ----------

def mat_identity():
    return [[1.0 if i == j else 0.0 for j in range(4)] for i in range(4)]


def mat_mul(a, b):
    return [[sum(a[i][k] * b[k][j] for k in range(4)) for j in range(4)] for i in range(4)]


def mat_trs(pos, rot_deg, scale):
    """T·Rz·Ry·Rx·S"""
    rx, ry, rz = (math.radians(v) for v in rot_deg)
    cx, sx = math.cos(rx), math.sin(rx)
    cy, sy = math.cos(ry), math.sin(ry)
    cz, sz = math.cos(rz), math.sin(rz)
    # R = Rz @ Ry @ Rx
    r = [
        [cz * cy, cz * sy * sx - sz * cx, cz * sy * cx + sz * sx],
        [sz * cy, sz * sy * sx + cz * cx, sz * sy * cx - cz * sx],
        [-sy, cy * sx, cy * cx],
    ]
    m = mat_identity()
    for i in range(3):
        for j in range(3):
            m[i][j] = r[i][j] * scale[j]
        m[i][3] = pos[i]
    return m


def mat_apply(m, v):
    x, y, z = v
    return (
        m[0][0] * x + m[0][1] * y + m[0][2] * z + m[0][3],
        m[1][0] * x + m[1][1] * y + m[1][2] * z + m[1][3],
        m[2][0] * x + m[2][1] * y + m[2][2] * z + m[2][3],
    )


# ---------- 四元数（GLB 动画输出用） ----------

def quat_axis(axis, deg):
    h = math.radians(deg) * 0.5
    s = math.sin(h)
    return [axis[0] * s, axis[1] * s, axis[2] * s, math.cos(h)]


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
    return quat_mul(qz, quat_mul(qy, qx))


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
    __slots__ = ("name", "root", "animations", "meta")

    def __init__(self, name, root, animations=None, meta=None):
        self.name = name
        self.root = root
        self.animations = animations or {}
        self.meta = meta or {}   # RTS 元数据：unitType/speed/walkCycleDistance/footprint…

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
