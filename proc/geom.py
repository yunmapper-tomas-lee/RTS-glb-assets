"""几何原语：通用凸多面体 mesh（顶点 + 环绕序多边形面）。

所有原语以局部原点为中心、y-up；size 类参数均为全长（非半径）。
face 顶点环绕序统一为"从面外侧看逆时针"（outward 校准时用于法线方向）。
"""
import math

from . import dmath
from .model import quantize


class Mesh:
    __slots__ = ("verts", "faces", "texture", "uv_mode", "uv_scale", "uv_wrap",
                 "weights", "joints")

    def __init__(self, verts, faces, *, texture=None, uv_mode="triplanar",
                 uv_scale=1.0, uv_wrap="repeat", weights=None, joints=None):
        # 顶点坐标量化到 1e-6：保证 Windows/Linux 的 libm 差异不会进入 GLB 字节
        self.verts = [(quantize(x), quantize(y), quantize(z)) for (x, y, z) in verts]
        self.faces = faces          # list[list[int]]
        # P1：可选贴图。texture 是 proc.texture.TEXTURES 的键；None = 沿用顶点色。
        self.texture = texture
        self.uv_mode = uv_mode      # "triplanar" | "decal"
        self.uv_scale = uv_scale
        self.uv_wrap = uv_wrap      # "repeat" | "clamp"
        # P3：可选蒙皮。weights[i] = {joint_name: weight}，与 verts 一一对应；
        # joints 是参与该 mesh 的骨骼节点名（顺序即导出 JOINTS_0 的索引顺序）。
        self.weights = weights
        self.joints = tuple(joints) if joints is not None else None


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
            u, v = radius * dmath.cos(a), radius * dmath.sin(a)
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
            verts.append((radius * dmath.sin(phi) * dmath.cos(theta),
                          radius * dmath.cos(phi),
                          radius * dmath.sin(phi) * dmath.sin(theta)))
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
        ring = [(dmath.cos(2 * math.pi * k / segments), dmath.sin(2 * math.pi * k / segments))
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
    return Mesh([(x, y, -z) for (x, y, z) in mesh.verts], [f[::-1] for f in mesh.faces],
                texture=mesh.texture, uv_mode=mesh.uv_mode,
                uv_scale=mesh.uv_scale, uv_wrap=mesh.uv_wrap,
                weights=mesh.weights, joints=mesh.joints)


def transformed(mesh, offset=(0, 0, 0), rot_deg=(0, 0, 0), scale=(1, 1, 1)):
    """复制 mesh 并做 TRS（先缩放、后旋转 x→y→z、再平移）。"""
    from .model import mat_apply, mat_trs
    m = mat_trs(offset, rot_deg, scale)
    return Mesh([mat_apply(m, v) for v in mesh.verts], [list(f) for f in mesh.faces],
                texture=mesh.texture, uv_mode=mesh.uv_mode,
                uv_scale=mesh.uv_scale, uv_wrap=mesh.uv_wrap,
                weights=mesh.weights, joints=mesh.joints)


def merge(meshes):
    """合并多个 mesh（共享几何不再独立变换）。贴图/蒙皮属性全一致时保留，否则清空。"""
    verts, faces, weights = [], [], []
    skinned = all(m.weights is not None for m in meshes)
    for m in meshes:
        base = len(verts)
        verts.extend(m.verts)
        faces.extend([[base + i for i in f] for f in m.faces])
        if skinned:
            weights.extend(m.weights)
    attrs = [(m.texture, m.uv_mode, m.uv_scale, m.uv_wrap) for m in meshes]
    if attrs and all(a == attrs[0] for a in attrs):
        tex, mode, scale, wrap = attrs[0]
    else:
        tex, mode, scale, wrap = None, "triplanar", 1.0, "repeat"
    joints = meshes[0].joints if skinned and all(m.joints == meshes[0].joints for m in meshes) else None
    if not skinned or joints is None:
        weights = None
    return Mesh(verts, faces, texture=tex, uv_mode=mode, uv_scale=scale, uv_wrap=wrap,
                weights=weights, joints=joints)


def textured(mesh, name, *, uv_mode=None, uv_scale=None, uv_wrap=None):
    """给 mesh 挂一张贴图（返回副本，不改原 mesh）。P1 的入口。"""
    from . import texture as tex
    t = tex.get(name)
    return Mesh(mesh.verts, mesh.faces, texture=name,
                uv_mode=uv_mode or t.uv_mode,
                uv_scale=t.uv_scale if uv_scale is None else uv_scale,
                uv_wrap=uv_wrap or t.wrap,
                weights=mesh.weights, joints=mesh.joints)


def skinned(mesh, joints, weights):
    """给 mesh 挂蒙皮权重（返回副本）。P3 的入口。

    joints: 骨骼节点名序列；weights: 与 verts 等长的 [{joint: w}, ...]，
    每个顶点的权重会被归一化（和为 1）。
    """
    if len(weights) != len(mesh.verts):
        raise ValueError(f"权重数 {len(weights)} != 顶点数 {len(mesh.verts)}")
    norm = []
    for w in weights:
        total = sum(w.values())
        if total <= 0:
            raise ValueError("顶点权重全为 0")
        norm.append({k: v / total for k, v in w.items() if v > 0})
    return Mesh(mesh.verts, mesh.faces, texture=mesh.texture, uv_mode=mesh.uv_mode,
                uv_scale=mesh.uv_scale, uv_wrap=mesh.uv_wrap,
                weights=norm, joints=joints)


# ========== 面法线 / 朝外校准（GLB 导出与 sprite 渲染共用的唯一实现） ==========
# 以前 glb._face_normal + render._mesh_faces 各写一份，已经演化出行为差异
# （render 有 |n|=0 保护、glb 没有）。现在两边都走这里，只改一处。

def newell_normal(w):
    """Newell 法求多边形法线（未归一化，模长 = 2×面积；对非平面面片取平均）。"""
    nx = ny = nz = 0.0
    for i in range(len(w)):
        p, q = w[i], w[(i + 1) % len(w)]
        nx += (p[1] - q[1]) * (p[2] + q[2])
        ny += (p[2] - q[2]) * (p[0] + q[0])
        nz += (p[0] - q[0]) * (p[1] + q[1])
    return nx, ny, nz


def centroid(pts):
    """顶点均值。注意：这是朝外校准的判据中心，对开壳/偏心多体会失准（已知局限）。"""
    n = len(pts)
    return tuple(sum(v[k] for v in pts) / n for k in range(3))


def iter_world_faces(verts, faces, center=None):
    """遍历世界坐标面：yield (w, unit_normal, face_center, area)。

    法线方向已按"相对 center 朝外"校准；环绕序写反也不会翻面。
    center 缺省为顶点均值（render 用）；导出端传入变换后的 mesh 中心以保持原行为。
    """
    if center is None:
        center = centroid(verts)
    for face in faces:
        w = [verts[i] for i in face]
        if len(w) < 3:
            continue
        nx, ny, nz = newell_normal(w)
        fc = centroid(w)
        if nx * (fc[0] - center[0]) + ny * (fc[1] - center[1]) + nz * (fc[2] - center[2]) < 0:
            nx, ny, nz = -nx, -ny, -nz
        ln = math.sqrt(nx * nx + ny * ny + nz * nz)
        unit = (nx / ln, ny / ln, nz / ln) if ln else (0.0, 0.0, 0.0)
        yield w, unit, fc, ln / 2


def iter_faces(mesh, xf=None):
    """遍历 mesh 的面（可选先做 4x4 变换）：yield (w, unit_normal, face_center, area)。

    朝外校准中心 = 变换后的 mesh 顶点均值，与旧 glb 导出行为逐位一致。
    """
    if xf is None:
        yield from iter_world_faces(mesh.verts, mesh.faces)
        return
    from .model import mat_apply
    verts = [mat_apply(xf, v) for v in mesh.verts]
    center = mat_apply(xf, centroid(mesh.verts))
    yield from iter_world_faces(verts, mesh.faces, center)
