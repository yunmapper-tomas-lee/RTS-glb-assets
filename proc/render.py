"""RA2 式斜轴渲染器（通用 mesh 版）。

- 投影：相机 (d, h, d)、up 对准世界 y → 屏幕垂直轴 = 世界高度；
- 光照：方向光 L，面亮度 = ambient + diff·max(0, n·L)，斜面/曲面自然渐变；
- painter：按面心深度（面心·CAM）排序，背面剔除；
- 无阴影：生成的照片与 GLB 一律不带地面阴影（阴影管线已移除）。

性能要点（实测）：
- 单位世界坐标一帧只算一次，32 个方向只做绕 y 旋转（旧实现每个方向重算整棵节点树）；
- `render_dirs` 先用全部方向的并集求一个视窗 lock，再逐方向绘制——换向时模型大小不跳；
- 真正的耗时在 `_bleed_rgb`（旧实现每张 512 tile 约 6.5 s，占 97%）：改为只处理
  "已填色像素的邻接前沿"，结果与逐次全图扩散逐位一致，但不再对整幅图做 float 运算。
"""
import math
from functools import lru_cache

from PIL import Image, ImageDraw

from . import geom, texture, skinning
from .model import (anim_duration, mat_apply, mat_identity, mat_inv, mat_mul, mat_trs,
                    node_globals, sample_anim)

# 投影参数：仰角 = atan(h / (√2·d))，h=1.4 ≈ 44.7°
_D, _H = 1.0, 1.4
_n = math.sqrt(2 * _D * _D + _H * _H)
CAM = (_D / _n, _H / _n, _D / _n)            # 物体 → 相机
EX = (0.7071, 0.0, -0.7071)                 # 屏幕右
_ux, _uy, _uz = (0.7071 * CAM[1], -1.4142 * CAM[0], 0.7071 * CAM[1])
_un = math.sqrt(_ux ** 2 + _uy ** 2 + _uz ** 2)
EY = (_ux / _un, _uy / _un, _uz / _un)       # 屏幕上（y 分量为负 → 高度朝上）

# 方向光：从左上前方照来
_L = (-0.35, 0.85, 0.40)
_Ln = math.sqrt(sum(c * c for c in _L))
LIGHT = tuple(c / _Ln for c in _L)
AMBIENT = 0.32
DIFFUSE = 0.78
SS = 3  # 超采样倍数（顶点色 painter）
SS_TEXTURED = 2  # 贴图路径：逐像素采样 + z-buffer 更贵，2× 超采样足够（纹理细节本身提供清晰度）

# 背面剔除阈值：判据是角度（≈cos 89.4°），所以必须用单位法线比，与面面积无关
FACE_EPS = 0.01

# P1.5：贴图路径是否画面描边（与顶点色 painter 的 edge 风格保持一致），以及 LOD 偏置
TEXTURED_EDGES = True
TEXTURED_EDGE_DARKEN = 0.58

# 可用的方向密度：4/8/16/32/64 同为 2 的幂，高档位取偶数下标即得低档位（同源不抖）
DIR_CHOICES = (4, 8, 16, 32, 64)


class RenderError(ValueError):
    """渲染失败（无可见面 / 方向数非法等）。"""


def validate_dirs(dirs):
    """方向数必须是 2 的幂（4..64）：保证 32→16→8→4 取偶数下标嵌套同源。"""
    if not isinstance(dirs, int) or dirs not in DIR_CHOICES:
        raise RenderError(f"dirs 须为 {DIR_CHOICES} 之一，收到 {dirs!r}")
    return dirs


def _world_parts(unit, pose, skinning_mode="lbs"):
    """[(rgb, [世界顶点], faces, shiny, mesh, uv_verts)]——一帧只遍历一次节点树。

    P1：带 mesh 便于贴图面知道 texture/uv_mode。
    P3：`mesh.weights` 非空时做 CPU 蒙皮（LBS 或 DQS），顶点回到场景根空间；
        `uv_verts` 是**绑定姿势**的世界坐标，贴图 UV 用它算，形变时纹理不滑动。
    """
    out = []
    bind = node_globals(unit.root)          # 绑定姿势（静态 TRS）
    cur = node_globals(unit.root, pose)     # 当前姿势
    skin_cache = {}

    def _skin_mats(joints):
        mats = skin_cache.get(joints)
        if mats is None:
            mats = skinning.skin_matrices(bind, cur, joints)
            skin_cache[joints] = mats
        return mats

    def rec(node, parent_m):
        if pose:
            pos, rot, sc = pose[node.name]
        else:
            pos, rot, sc = node.pos, node.rot, node.scale
        m = mat_mul(parent_m, mat_trs(pos, rot, sc))
        for mesh, color, shiny in node.parts:
            uv_verts = None
            if mesh.weights is not None:
                mats = _skin_mats(mesh.joints)
                verts = skinning.skin_mesh(mesh, mats, skinning_mode)
                # 贴图 UV 锚在绑定姿势（未蒙皮）的世界坐标上
                uv_verts = [mat_apply(bind[node.name], v) for v in mesh.verts]
            else:
                verts = [mat_apply(m, v) for v in mesh.verts]
            out.append((color, verts, mesh.faces, shiny, mesh, uv_verts))
        for c in node.children:
            rec(c, m)

    rec(unit.root, mat_identity())
    return out


# 镜面高光半程向量（Blinn-Phong）
_hx, _hy, _hz = LIGHT[0] + CAM[0], LIGHT[1] + CAM[1], LIGHT[2] + CAM[2]
_hn = math.sqrt(_hx ** 2 + _hy ** 2 + _hz ** 2)
HALF = (_hx / _hn, _hy / _hn, _hz / _hn)
SPEC_STRENGTH = 0.30
SPEC_POWER = 22


def _project(v):
    return (v[0] * EX[0] + v[1] * EX[1] + v[2] * EX[2],
            v[0] * EY[0] + v[1] * EY[1] + v[2] * EY[2])


def _mesh_faces(color, verts, faces, shiny=False, center=None, *, mesh=None, uv_verts=None):
    """返回 [(depth, [屏幕点], fill, edge, tex, depths)]。

    tex=None 时与旧实现完全一致（多边形填充）；tex=(mips, uvs, wrap, light, mean) 时由
    `_draw_textured` 做逐像素采样 + z-buffer。UV 用**未旋转**的世界坐标（uv_verts）计算，
    否则纹理随方向滑动。法线仍走 geom 共享内核（已朝外校准）。
    """
    if not verts:
        return []
    if center is None:
        center = geom.centroid(verts)
    r, g, b = color
    tex_name = mesh.texture if mesh is not None else None
    tex = texture.get(tex_name) if tex_name else None
    uv_src = uv_verts if uv_verts is not None else verts
    bbox = None
    if tex is not None and mesh.uv_mode == "decal":
        bbox = texture.bbox_of(uv_src)
    valid = [f for f in faces if len(f) >= 3]
    out = []
    for face, (w, n, fc, _area) in zip(valid, geom.iter_world_faces(verts, faces, center)):
        depth = fc[0] * CAM[0] + fc[1] * CAM[1] + fc[2] * CAM[2]
        facing = n[0] * CAM[0] + n[1] * CAM[1] + n[2] * CAM[2]
        # 单位法线后再比阈值：角度判据，小部件不会因 |n| 太小被整体误杀
        if facing <= FACE_EPS:
            continue
        nl = n[0] * LIGHT[0] + n[1] * LIGHT[1] + n[2] * LIGHT[2]
        light = AMBIENT + DIFFUSE * max(0.0, nl)
        if shiny:
            nh = n[0] * HALF[0] + n[1] * HALF[1] + n[2] * HALF[2]
            if nh > 0:
                light += SPEC_STRENGTH * (nh ** SPEC_POWER)
        light = min(light, 1.12)
        fr, fg, fb = r * light, g * light, b * light
        fill = (int(min(fr, 255)), int(min(fg, 255)), int(min(fb, 255)))
        edge = (int(fr * 0.58), int(fg * 0.58), int(fb * 0.58))
        sp = [_project(v) for v in w]
        depths = tuple(v[0] * CAM[0] + v[1] * CAM[1] + v[2] * CAM[2] for v in w)
        tex_face = None
        if tex is not None:
            wuv = [uv_src[i] for i in face]
            nx, ny, nz = geom.newell_normal(wuv)
            ln = math.sqrt(nx * nx + ny * ny + nz * nz) or 1.0
            n_uv = (nx / ln, ny / ln, nz / ln)
            uvs = texture.face_uvs(wuv, n_uv, bbox, mode=mesh.uv_mode,
                                   scale=mesh.uv_scale, wrap=mesh.uv_wrap)
            tex_face = (_tex_mips(tex.name), uvs, mesh.uv_wrap, light,
                        _tex_mean(tex.name))
        out.append((depth, sp, fill, edge, tex_face, depths))
    return out


def _collect_from_parts(parts, yaw_deg):
    """把已算好的世界坐标零件绕 y 旋转 yaw 后投影成可见面（每方向只做旋转）。"""
    th = math.radians(yaw_deg)
    cth, sth = math.cos(th), math.sin(th)

    def yaw_v(v):
        x, y, z = v
        return (x * cth + z * sth, y, -x * sth + z * cth)

    all_faces = []
    for color, verts, faces, sh, mesh, uv_verts in parts:
        rv = [yaw_v(v) for v in verts]
        all_faces.extend(_mesh_faces(color, rv, faces, shiny=sh,
                                     mesh=mesh, uv_verts=uv_verts))
    return all_faces


def _collect(unit, yaw_deg, pose, skinning_mode="lbs"):
    """返回可见面 all_faces（快捷入口；render_dirs 请复用 _collect_from_parts 的缓存）。"""
    all_faces = _collect_from_parts(_world_parts(unit, pose, skinning_mode), yaw_deg)
    if not all_faces:
        raise RenderError("无可见面（检查背面剔除与朝外校准）")
    return all_faces


def _lock_of(all_faces, cell, pad):
    """视窗锁定：(scale, ox, oy)。同一锁定的多帧共用比例与锚点，位移才可见。"""
    xs = [p[0] for f in all_faces for p in f[1]]
    ys = [p[1] for f in all_faces for p in f[1]]
    min_x, max_x, min_y, max_y = min(xs), max(xs), min(ys), max(ys)
    span = max(max_x - min_x, max_y - min_y) or 1.0   # 退化（单点/退化面）时不除零
    scale = cell * SS * (1 - 2 * pad) / span
    ox = cell * SS / 2 - (min_x + max_x) / 2 * scale
    oy = cell * SS * (1 - pad) - max_y * scale
    return (scale, ox, oy)


def _bleed_rgb(img, iters=12):
    """把不透明像素的 RGB 扩散进透明区——LANCZOS 缩放才不会产生暗/黑边。

    alpha 通道不动；仅 RGB 传播，供半透明边缘像素插值用。

    实现说明（为什么不是逐次全图扩散）：
    原来的 12 次迭代每轮都对整幅图做 4 次 shift + float 累加，512 tile 要 6.5 s。
    但公式上只有"与已知像素相邻的未填像素"会被写入，即每轮只会向外扩一圈。
    这里只取这一圈前沿（frontier）并逐像素累加，运算顺序与原实现一致，
    结果逐位相同；代价从 O(iter·W·H) 降到 O(iter·周长)。
    """
    import numpy as np
    arr = np.array(img)
    rgb = arr[:, :, :3].astype(np.float32)
    known = arr[:, :, 3] > 0
    if known.all() or not known.any():
        return img
    h, w = known.shape
    k = known.astype(np.uint8)
    neighbor_shifts = ((1, 0), (-1, 0), (0, 1), (0, -1))

    for _ in range(iters):
        # 前沿 = 未填色且 4 邻域至少有一个已填色（与原实现 fill=(~known)&(weight>0) 等价）
        count = np.zeros((h, w), np.uint8)
        count[1:, :] += k[:-1, :]
        count[:-1, :] += k[1:, :]
        count[:, 1:] += k[:, :-1]
        count[:, :-1] += k[:, 1:]
        frontier = (~known) & (count > 0)
        if not frontier.any():
            break
        ys, xs = np.nonzero(frontier)
        acc = np.zeros((len(ys), 3), np.float32)
        weight = np.zeros(len(ys), np.float32)
        for dy, dx in neighbor_shifts:
            yy = ys + dy
            xx = xs + dx
            valid = (yy >= 0) & (yy < h) & (xx >= 0) & (xx < w)
            if not valid.any():
                continue
            yc = np.clip(yy, 0, h - 1)
            xc = np.clip(xx, 0, w - 1)
            add = (known[yc, xc] & valid).astype(np.float32)
            weight += add
            acc += rgb[yc, xc] * add[:, None]
        rgb[ys, xs] = acc / np.maximum(weight, 1e-6)[:, None]
        known[ys, xs] = True
        k[ys, xs] = 1

    arr[:, :, :3] = np.clip(rgb, 0, 255).astype(np.uint8)
    return Image.fromarray(arr, "RGBA")


@lru_cache(maxsize=None)
def _tex_mips(name):
    """贴图 → mipmap 金字塔 [(H,W,3) uint8, ...]（2×2 块平均，确定性）。"""
    import numpy as np
    mips = [texture.get(name).array()]
    while mips[-1].shape[0] > 2 and mips[-1].shape[1] > 2:
        a = mips[-1].astype(np.float32)
        h, w = a.shape[0] // 2 * 2, a.shape[1] // 2 * 2
        a = a[:h, :w]
        a = (a[0::2, 0::2] + a[1::2, 0::2] + a[0::2, 1::2] + a[1::2, 1::2]) * 0.25
        mips.append(np.clip(a, 0, 255).astype(np.uint8))
    return mips


@lru_cache(maxsize=None)
def _tex_mean(name):
    """贴图平均色（描边色用）。"""
    import numpy as np
    return tuple(float(v) for v in np.asarray(texture.get(name).array(), np.float32).mean(axis=(0, 1)))


def _draw(all_faces, lock, cell):
    """有贴图面时走 numpy 逐像素光栅；否则保持原 painter 多边形填充（字节不变）。"""
    if any(len(f) > 4 and f[4] is not None for f in all_faces):
        return _draw_textured(all_faces, lock, cell)

    scale, ox, oy = lock

    def to_px(p):
        return (p[0] * scale + ox, p[1] * scale + oy)

    # 透明底（RTS sprite 需要 alpha）；RGB bleed 防缩放暗边
    img = Image.new("RGBA", (cell * SS, cell * SS), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    all_faces.sort(key=lambda f: f[0])
    for f in all_faces:
        _d, sp, fill, edge = f[0], f[1], f[2], f[3]
        draw.polygon([to_px(p) for p in sp], fill=fill + (255,), outline=edge + (255,))

    img = _bleed_rgb(img)
    # RGB 与 alpha 分离缩放：PIL 对 RGBA 的 resize 走预乘 alpha，
    # 会把透明像素的 bleed 色清零（正是暗边根源）；分开缩再合成。
    rgb_s = img.convert("RGB").resize((cell, cell), Image.LANCZOS)
    a_s = img.getchannel("A").resize((cell, cell), Image.LANCZOS)
    out = rgb_s.convert("RGBA")
    out.putalpha(a_s)
    return out


def _draw_textured(all_faces, lock, cell):
    """P1.5：带贴图面 numpy 光栅——逐像素 z-buffer + 双线性/mipmap + 面描边。

    - 深度：面顶点 depth = dot(v, CAM)（越大越近）；z 在屏幕空间是仿射的，
      与 UV 一起用 3 个顶点解出 `z=a·x+b·y+c`，整块向量化比较；
    - 贴图：按面在屏幕上的 texel 密度选 mip 级别，再双线性采样（放大时 level 0）；
    - 描边：`inside & ~erode(inside)`，颜色用贴图平均色 × 光照 × 0.58，同样过深度测试；
    - 无贴图面仍按 fill 填充（也走 z-buffer，混合单位不会崩）；
    - 输出仍走同一套 bleed + RGB/alpha 分离缩放。
    """
    import numpy as np
    # lock 是按 SS=3 求的；贴图路径用 SS_TEXTURED，按比例缩放像素空间
    r = SS_TEXTURED / SS
    scale, ox, oy = lock[0] * r, lock[1] * r, lock[2] * r
    size = cell * SS_TEXTURED
    rgb = np.zeros((size, size, 3), np.float32)
    alpha = np.zeros((size, size), np.float32)
    zbuf = np.full((size, size), -1e9, np.float32)

    all_faces.sort(key=lambda f: f[0])
    for face in all_faces:
        sp = np.array([[p[0] * scale + ox, p[1] * scale + oy] for p in face[1]], np.float32)
        depths = face[5] if len(face) > 5 else None
        tex_face = face[4] if len(face) > 4 else None
        if tex_face is None:
            _raster_poly(rgb, alpha, zbuf, sp, depths, fill_rgb=face[2],
                         edge_rgb=tuple(c * TEXTURED_EDGE_DARKEN for c in face[2]))
        else:
            mips, uvs, wrap, light, mean = tex_face
            _raster_poly(rgb, alpha, zbuf, sp, depths, uvs=uvs, wrap=wrap,
                         mips=mips, light=light,
                         edge_rgb=tuple(c * light * TEXTURED_EDGE_DARKEN for c in mean))

    rgb8 = np.clip(rgb, 0, 255).astype(np.uint8)
    a8 = np.where(alpha > 0, 255, 0).astype(np.uint8)
    rgba = np.dstack([rgb8, a8])
    img = Image.fromarray(rgba, "RGBA")
    img = _bleed_rgb(img)
    rgb_s = img.convert("RGB").resize((cell, cell), Image.LANCZOS)
    a_s = img.getchannel("A").resize((cell, cell), Image.LANCZOS)
    out = rgb_s.convert("RGBA")
    out.putalpha(a_s)
    return out


def _affine_xy(px, vals):
    """由面的 3 个顶点解出 v(x,y) = a·x + b·y + c 的系数（屏幕空间仿射）。"""
    x0, y0 = px[0]
    for i in range(1, len(px) - 1):
        x1, y1 = px[i]
        x2, y2 = px[i + 1]
        det = (x1 - x0) * (y2 - y0) - (x2 - x0) * (y1 - y0)
        if abs(det) < 1e-9:
            continue
        v0, v1, v2 = vals[0], vals[i], vals[i + 1]
        a = ((v1 - v0) * (y2 - y0) - (v2 - v0) * (y1 - y0)) / det
        b = ((x1 - x0) * (v2 - v0) - (x2 - x0) * (v1 - v0)) / det
        c = v0 - a * x0 - b * y0
        return a, b, c
    return None


def _sample_bilinear(mips, u, v, wrap, level):
    """mip 级 level 上做双线性采样，返回 (h,w,3) float32。"""
    import numpy as np
    level = max(0, min(int(level), len(mips) - 1))
    arr = mips[level].astype(np.float32)
    th, tw = arr.shape[:2]
    x = u * tw - 0.5
    y = v * th - 0.5
    x0 = np.floor(x).astype(np.int32)
    y0 = np.floor(y).astype(np.int32)
    fx = (x - x0)[..., None]
    fy = (y - y0)[..., None]
    if wrap == "clamp":
        xa = np.clip(x0, 0, tw - 1); xb = np.clip(x0 + 1, 0, tw - 1)
        ya = np.clip(y0, 0, th - 1); yb = np.clip(y0 + 1, 0, th - 1)
    else:
        xa = x0 % tw; xb = (x0 + 1) % tw
        ya = y0 % th; yb = (y0 + 1) % th
    c00 = arr[ya, xa]; c10 = arr[ya, xb]
    c01 = arr[yb, xa]; c11 = arr[yb, xb]
    top = c00 + (c10 - c00) * fx
    bot = c01 + (c11 - c01) * fx
    return top + (bot - top) * fy


def _tex_lod(coef, mips):
    """按屏幕 texel 密度选 mip 级别（放大 → level 0）。"""
    import math
    a, b, _c = coef[0]
    d, e, _f = coef[1]
    th, tw = mips[0].shape[:2]
    texels = max(abs(a) * tw, abs(b) * th, abs(d) * tw, abs(e) * th, 1e-6)
    return max(0.0, math.log2(texels))


def _raster_poly(rgb, alpha, zbuf, px, depths, *, uvs=None, wrap="repeat", mips=None,
                 light=1.0, fill_rgb=None, edge_rgb=None):
    """凸多边形光栅化：边函数掩码 + 仿射 UV/深度 + 双线性贴图 + z-buffer + 描边。"""
    import numpy as np
    H, W = alpha.shape
    minx = max(int(math.floor(float(px[:, 0].min()))), 0)
    maxx = min(int(math.ceil(float(px[:, 0].max()))), W - 1)
    miny = max(int(math.floor(float(px[:, 1].min()))), 0)
    maxy = min(int(math.ceil(float(px[:, 1].max()))), H - 1)
    if maxx < minx or maxy < miny:
        return
    xs = np.arange(minx, maxx + 1, dtype=np.float32)[None, :]
    ys = np.arange(miny, maxy + 1, dtype=np.float32)[:, None]
    n = len(px)
    area = 0.0
    for i in range(n):
        x1, y1 = px[i]
        x2, y2 = px[(i + 1) % n]
        area += x1 * y2 - x2 * y1
    if abs(area) < 1e-6:
        return
    sign = 1.0 if area > 0 else -1.0
    inside = np.ones((maxy - miny + 1, maxx - minx + 1), dtype=bool)
    for i in range(n):
        x1, y1 = px[i]
        x2, y2 = px[(i + 1) % n]
        cross = (x2 - x1) * (ys - y1) - (y2 - y1) * (xs - x1)
        inside &= (cross * sign) >= 0
    if not inside.any():
        return

    # 深度（屏幕空间仿射）
    zc = _affine_xy(px, list(depths)) if depths is not None else None
    if zc is None:
        return
    z = zc[0] * xs + zc[1] * ys + zc[2]
    zsub = zbuf[miny:maxy + 1, minx:maxx + 1]
    mask = inside & (z > zsub)
    if not mask.any():
        return
    sub = rgb[miny:maxy + 1, minx:maxx + 1]
    amask = alpha[miny:maxy + 1, minx:maxx + 1]
    if mips is None:
        sub[mask] = np.asarray(fill_rgb, np.float32)
    else:
        uvc = (_affine_xy(px, [uv[0] for uv in uvs]), _affine_xy(px, [uv[1] for uv in uvs]))
        if uvc[0] is None or uvc[1] is None:
            return
        u = uvc[0][0] * xs + uvc[0][1] * ys + uvc[0][2]
        v = uvc[1][0] * xs + uvc[1][1] * ys + uvc[1][2]
        lod = _tex_lod(uvc, mips)
        col = _sample_bilinear(mips, u, v, wrap, lod) * light
        sub[mask] = col[mask]
    zsub[mask] = z[mask]
    amask[mask] = 1.0

    # 描边：只画本面边界、且通过深度测试的像素（不会盖住更近的面）
    if edge_rgb is not None and TEXTURED_EDGES and maxx > minx and maxy > miny:
        er = inside.copy()
        er[1:, :] &= inside[:-1, :]
        er[:-1, :] &= inside[1:, :]
        er[:, 1:] &= inside[:, :-1]
        er[:, :-1] &= inside[:, 1:]
        edge_mask = inside & ~er & mask
        if edge_mask.any():
            sub[edge_mask] = np.asarray(edge_rgb, np.float32)


def render_unit(unit, yaw_deg=0.0, anim_name=None, t=0.0, cell=512, pad=0.06, lock=None,
                skinning_mode="lbs"):
    pose = sample_anim(unit, anim_name, t) if anim_name else None
    parts = _world_parts(unit, pose, skinning_mode)
    all_faces = _collect_from_parts(parts, yaw_deg)
    if not all_faces:
        raise RenderError("无可见面（检查背面剔除与朝外校准）")
    return _draw(all_faces, lock or _lock_of(all_faces, cell, pad), cell)


# ---- 多进程出图（P3.5）：每个 worker 持有一份 unit/pose，按方向或时间切片并行 ----
_MP = {}


def _mp_init(unit, pose, skinning_mode):
    _MP["unit"], _MP["pose"], _MP["mode"] = unit, pose, skinning_mode


def _mp_draw(task):
    yaw, lock, cell = task
    parts = _world_parts(_MP["unit"], _MP["pose"], _MP["mode"])
    faces = _collect_from_parts(parts, yaw)
    return _draw(faces, lock, cell).tobytes()


def _mp_init_anim(unit, anim_name, yaw, skinning_mode):
    _MP.update(unit=unit, anim=anim_name, yaw=yaw, mode=skinning_mode)


def _mp_draw_anim(task):
    t, lock, cell = task
    pose = sample_anim(_MP["unit"], _MP["anim"], t)
    faces = _collect_from_parts(_world_parts(_MP["unit"], pose, _MP["mode"]), _MP["yaw"])
    return _draw(faces, lock, cell).tobytes()


def _parallel_map(tasks, initializer, initargs, worker, jobs, cell):
    from concurrent.futures import ProcessPoolExecutor
    chunk = max(1, len(tasks) // (jobs * 2))
    with ProcessPoolExecutor(max_workers=jobs, initializer=initializer,
                             initargs=initargs) as ex:
        blobs = list(ex.map(worker, tasks, chunksize=chunk))
    return [Image.frombytes("RGBA", (cell, cell), b) for b in blobs]


def anim_strip(unit, anim_name, frames=6, yaw_deg=45.0, cell=384, pad=0.08, gap=6,
               skinning_mode="lbs", jobs=1):
    """某段动画的等间隔序列帧（所有帧共用由整段包围盒求出的视窗锁定）。"""
    dur = anim_duration(unit.animations[anim_name])
    ts = [dur * i / (frames - 1) for i in range(frames)]
    collected = [_collect(unit, yaw_deg, sample_anim(unit, anim_name, t), skinning_mode)
                 for t in ts]
    union = [f for fs in collected for f in fs]
    lock = _lock_of(union, cell, pad)
    if jobs and jobs > 1:
        tiles = _parallel_map([(t, lock, cell) for t in ts], _mp_init_anim,
                              (unit, anim_name, yaw_deg, skinning_mode),
                              _mp_draw_anim, jobs, cell)
    else:
        tiles = [_draw(fs, lock, cell) for fs in collected]
    sheet = Image.new("RGBA", (frames * cell + (frames + 1) * gap, cell + 2 * gap), (0, 0, 0, 0))
    for i, tile in enumerate(tiles):
        sheet.paste(tile, (gap + i * (cell + gap), gap))
    return sheet


def sheet_of(tiles, cols=4, gap=8):
    """把已渲染的 tile 拼成表（行数按 tile 数自动算）。"""
    rows = (len(tiles) + cols - 1) // cols
    tw, th = tiles[0].size
    sheet = Image.new("RGBA", (cols * tw + (cols + 1) * gap,
                               rows * th + (rows + 1) * gap), (0, 0, 0, 0))
    for i, tile in enumerate(tiles):
        x = gap + (i % cols) * (tw + gap)
        y = gap + (i // cols) * (th + gap)
        sheet.paste(tile, (x, y))
    return sheet


def render_dirs(unit, dirs=32, anim_name=None, t=0.0, cell=512, pad=0.06,
                skinning_mode="lbs", jobs=1):
    """返回 dirs 个水平朝向的 tile 列表（步长 360/dirs，yaw=0 为模型前方）。

    两阶段：① 一次求出所有方向的可见面与并集视窗；② 共用同一 lock 逐方向绘制。
    这样 32→16→8 不只是抽帧同源，换向时模型缩放也不会"呼吸"。
    `jobs>1` 时用进程池并行绘制各方向（结果与 jobs=1 逐字节一致）。
    """
    validate_dirs(dirs)
    pose = sample_anim(unit, anim_name, t) if anim_name else None
    parts = _world_parts(unit, pose, skinning_mode)   # 世界坐标只算一次（32 方向复用）
    step = 360.0 / dirs
    collected = [_collect_from_parts(parts, k * step) for k in range(dirs)]
    union = [f for fs in collected for f in fs]
    if not union:
        raise RenderError("无可见面（检查背面剔除与朝外校准）")
    lock = _lock_of(union, cell, pad)
    if jobs and jobs > 1:
        tasks = [(k * step, lock, cell) for k in range(dirs)]
        return _parallel_map(tasks, _mp_init, (unit, pose, skinning_mode),
                             _mp_draw, jobs, cell)
    return [_draw(fs, lock, cell) for fs in collected]


def render_sheet(unit, cell=512, anim_name=None, t=0.0, dirs=8, cols=None, gap=8,
                 skinning_mode="lbs", jobs=1):
    """dirs 个水平朝向的 sprite 拼板（4/8/16/32/64 向）。"""
    tiles = render_dirs(unit, dirs=dirs, anim_name=anim_name, t=t, cell=cell,
                        skinning_mode=skinning_mode, jobs=jobs)
    return sheet_of(tiles, cols=cols if cols is not None else (4 if dirs <= 8 else 8), gap=gap)
