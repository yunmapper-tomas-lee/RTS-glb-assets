"""几何原语：通用凸多面体 mesh（顶点 + 环绕序多边形面）。

所有原语以局部原点为中心、y-up；size 类参数均为全长（非半径）。
face 顶点环绕序统一为"从面外侧看逆时针"（outward 校准时用于法线方向）。
"""
import math


class Mesh:
    __slots__ = ("verts", "faces")

    def __init__(self, verts, faces):
        self.verts = verts          # list[(x, y, z)]
        self.faces = faces          # list[list[int]]


def box(size):
    sx, sy, sz = size
    hx, hy, hz = sx / 2, sy / 2, sz / 2
    verts = [(-hx, -hy, -hz), (hx, -hy, -hz), (hx, hy, -hz), (-hx, hy, -hz),
             (-hx, -hy, hz), (hx, -hy, hz), (hx, hy, hz), (-hx, hy, hz)]
    faces = [
        [4, 5, 6, 7],        # +z 前
        [1, 0, 3, 2],        # -z 后
        [3, 7, 6, 2],        # +y 顶
        [0, 1, 5, 4],        # -y 底
        [7, 3, 0, 4],        # -x 左
        [2, 6, 5, 1],        # +x 右
    ]
    return Mesh(verts, faces)


def cylinder(radius, height, segments=16, axis="y"):
    """圆柱/棱柱，axis ∈ x|y|z 为柱轴方向。底面在 -h/2，顶面在 +h/2。"""
    verts = []
    for level in (-height / 2, height / 2):
        for k in range(segments):
            a = 2 * math.pi * k / segments
            u, v = radius * math.cos(a), radius * math.sin(a)
            if axis == "y":
                verts.append((u, level, v))
            elif axis == "z":
                verts.append((u, v, level))
            else:
                verts.append((level, u, v))
    faces = []
    n = segments
    # 侧面（环绕）
    for k in range(n):
        k2 = (k + 1) % n
        faces.append([k, k2, n + k2, n + k])
    # 顶/底盖
    faces.append(list(range(n)))            # 底
    faces.append(list(range(n, 2 * n)))     # 顶
    return Mesh(verts, faces)


def frustum(bottom, top, height):
    """梯形台：底面尺寸 bottom=(bx,bz)，顶面 top=(tx,tz)，沿 y 向上收。"""
    bx, bz = bottom[0] / 2, bottom[1] / 2
    tx, tz = top[0] / 2, top[1] / 2
    hy = height / 2
    verts = [
        (-bx, -hy, -bz), (bx, -hy, -bz), (bx, -hy, bz), (-bx, -hy, bz),  # 底
        (-tx, hy, -tz), (tx, hy, -tz), (tx, hy, tz), (-tx, hy, tz),      # 顶
    ]
    faces = [
        [3, 2, 6, 7],  # +z 前（斜面）
        [1, 0, 4, 5],  # -z 后
        [4, 5, 6, 7],  # 顶
        [0, 3, 2, 1],  # 底
        [0, 4, 7, 3],  # -x 左斜面
        [2, 6, 5, 1],  # +x 右斜面
    ]
    return Mesh(verts, faces)


def wedge(size, axis="x"):
    """楔形（五面体）：高在 -x 端，+x 端高度线性降为 0。
    其他朝向请用 transformed() 旋转。
    """
    sx, sy, sz = size
    hx, hy, hz = sx / 2, sy / 2, sz / 2
    verts = [
        (-hx, -hy, -hz), (hx, -hy, -hz), (hx, -hy, hz), (-hx, -hy, hz),  # 底
        (-hx, hy, -hz), (-hx, hy, hz),                                    # 顶边（-x 端）
    ]
    faces = [
        [0, 1, 2, 3],        # 底
        [0, 4, 5, 3],        # -x 立面
        [0, 1, 4],           # -z 三角侧
        [3, 5, 2],           # +z 三角侧
        [1, 2, 5, 4],        # 斜面
    ]
    return Mesh(verts, faces)


def uv_sphere(radius, segments=10, rings=6):
    """低多边球：segments 经线 × rings 纬线（含两极）。"""
    verts = [(0, radius, 0)]  # 北极
    for j in range(1, rings):
        phi = math.pi * j / rings
        for i in range(segments):
            theta = 2 * math.pi * i / segments
            verts.append((radius * math.sin(phi) * math.cos(theta),
                          radius * math.cos(phi),
                          radius * math.sin(phi) * math.sin(theta)))
    verts.append((0, -radius, 0))  # 南极
    faces = []
    # 北极帽
    for i in range(segments):
        i2 = (i + 1) % segments
        faces.append([0, 1 + i, 1 + i2])
    # 中间环带
    for j in range(rings - 2):
        base = 1 + j * segments
        nxt = base + segments
        for i in range(segments):
            i2 = (i + 1) % segments
            faces.append([base + i, nxt + i, nxt + i2, base + i2])
    # 南极帽
    south = len(verts) - 1
    base = 1 + (rings - 2) * segments
    for i in range(segments):
        i2 = (i + 1) % segments
        faces.append([base + i, south, base + i2])
    return Mesh(verts, faces)


def loft(sections, segments=12, ring=None, arc=None):
    """放样体：沿 +x 轴串联多个截面，得到粗细渐变的有机形体（躯干/机身/狗身/吻部）。

    sections: [(x, cy, cz, ry, rz), ...]，x 递增；ry/rz 为截面在 y/z 方向的半尺寸。
    ring:    自定义单位环 [(a, b), ...]（逆时针），a→y、b→z；None 时用正 n 边形。
    arc:     (a0, a1) 角度范围（0°=顶部 +y），只生成该范围的侧壁且不封端，用于做"鞍状贴层"。
    """
    if ring is None:
        ring = [(math.cos(2 * math.pi * k / segments), math.sin(2 * math.pi * k / segments))
                for k in range(segments)]
    n = len(ring)
    verts = []
    for (x, cy, cz, ry, rz) in sections:
        for (a, b) in ring:
            verts.append((x, cy + a * ry, cz + b * rz))
    faces = []
    for j in range(len(sections) - 1):
        for k in range(n):
            k2 = (k + 1) % n
            if arc is not None:
                mid = math.degrees(math.atan2(ring[k][1] + ring[k2][1], ring[k][0] + ring[k2][0]))
                if not (arc[0] <= mid <= arc[1]):
                    continue
            faces.append([j * n + k, j * n + k2, (j + 1) * n + k2, (j + 1) * n + k])
    if arc is None:
        faces.append(list(range(n))[::-1])                                   # 起端盖（朝 -x）
        faces.append([(len(sections) - 1) * n + k for k in range(n)])        # 末端盖（朝 +x）
    return Mesh(verts, faces)


def prism(points, thickness):
    """多边形拉伸体：points=[(x, y), ...]（从 +z 看逆时针），沿 z 拉伸 thickness（居中）。
    用于三角耳、垂尾、鳍状部件等任意平面轮廓。
    """
    n = len(points)
    hz = thickness / 2
    verts = [(x, y, -hz) for (x, y) in points] + [(x, y, hz) for (x, y) in points]
    faces = [list(range(n, 2 * n)), list(range(n))[::-1]]
    for i in range(n):
        i2 = (i + 1) % n
        faces.append([n + i, i, i2, n + i2])
    return Mesh(verts, faces)


def hexa(corners):
    """任意六面体：8 个角点，顺序与 box() 顶点布局一一对应（0-3 底面环、4-7 顶面环）。
    用于后掠梯形翼等"扭曲的盒子"。
    """
    return Mesh([tuple(c) for c in corners], [list(f) for f in box((1, 1, 1)).faces])


def mirrored_z(mesh):
    """关于 z=0 平面镜像（反转环绕序，保持面朝外）。"""
    return Mesh([(x, y, -z) for (x, y, z) in mesh.verts], [f[::-1] for f in mesh.faces])


def transformed(mesh, offset=(0, 0, 0), rot_deg=(0, 0, 0), scale=(1, 1, 1)):
    """复制 mesh 并做 TRS（先缩放、后旋转 x→y→z、再平移）。"""
    from .model import mat_apply, mat_trs
    m = mat_trs(offset, rot_deg, scale)
    return Mesh([mat_apply(m, v) for v in mesh.verts], [list(f) for f in mesh.faces])


def merge(meshes):
    """合并多个 mesh（共享几何不再独立变换）。"""
    verts, faces = [], []
    for m in meshes:
        base = len(verts)
        verts.extend(m.verts)
        faces.extend([[base + i for i in f] for f in m.faces])
    return Mesh(verts, faces)
