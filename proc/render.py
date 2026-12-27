"""RA2 式斜轴渲染器（通用 mesh 版）。

- 投影：相机 (d, h, d)、up 对准世界 y → 屏幕垂直轴 = 世界高度；
- 光照：方向光 L，面亮度 = ambient + diff·max(0, n·L)，斜面/曲面自然渐变；
- painter：按面心深度（面心·CAM）排序，背面剔除；
- 无阴影：生成的照片与 GLB 一律不带地面阴影（阴影管线已移除）。
"""
import math

from PIL import Image, ImageDraw

from .model import mat_apply, mat_mul, mat_trs, sample_anim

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
SS = 3  # 超采样倍数


def _world_parts(unit, pose):
    """[(rgb, [世界顶点], faces, shiny)]"""
    out = []

    def rec(node, parent_m):
        if pose:
            pos, rot, sc = pose[node.name]
        else:
            pos, rot, sc = node.pos, node.rot, node.scale
        m = mat_mul(parent_m, mat_trs(pos, rot, sc))
        for mesh, color, shiny in node.parts:
            verts = [mat_apply(m, v) for v in mesh.verts]
            out.append((color, verts, mesh.faces, shiny))
        for c in node.children:
            rec(c, m)

    rec(unit.root, [[1.0 if i == j else 0.0 for j in range(4)] for i in range(4)])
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


def _mesh_faces(color, verts, faces, shiny=False):
    """返回 [(depth, [屏幕点], fill_rgb, edge_rgb)]。"""
    center = tuple(sum(v[k] for v in verts) / len(verts) for k in range(3))
    r, g, b = color
    out = []
    for face in faces:
        w = [verts[i] for i in face]
        if len(w) < 3:
            continue
        # 世界法线（Newell 法，适配任意多边形）
        nx = ny = nz = 0.0
        for i in range(len(w)):
            p, q = w[i], w[(i + 1) % len(w)]
            nx += (p[1] - q[1]) * (p[2] + q[2])
            ny += (p[2] - q[2]) * (p[0] + q[0])
            nz += (p[0] - q[0]) * (p[1] + q[1])
        fc = tuple(sum(v[k] for v in w) / len(w) for k in range(3))
        outward = tuple(fc[k] - center[k] for k in range(3))
        if nx * outward[0] + ny * outward[1] + nz * outward[2] < 0:
            nx, ny, nz = -nx, -ny, -nz
        depth = fc[0] * CAM[0] + fc[1] * CAM[1] + fc[2] * CAM[2]
        ln = math.sqrt(nx * nx + ny * ny + nz * nz) or 1.0
        # 法线归一化后再剔除：阈值是角度判据（≈cos 89.4°），与面面积无关，
        # 否则小部件（头、手指、耳朵）的面会因 |n| 太小被整体误杀
        facing = (nx * CAM[0] + ny * CAM[1] + nz * CAM[2]) / ln
        if facing <= 0.01:
            continue
        nl = (nx * LIGHT[0] + ny * LIGHT[1] + nz * LIGHT[2]) / ln
        light = AMBIENT + DIFFUSE * max(0.0, nl)
        if shiny:
            nh = (nx * HALF[0] + ny * HALF[1] + nz * HALF[2]) / ln
            if nh > 0:
                light += SPEC_STRENGTH * (nh ** SPEC_POWER)
        light = min(light, 1.12)
        fr, fg, fb = r * light, g * light, b * light
        fill = (int(min(fr, 255)), int(min(fg, 255)), int(min(fb, 255)))
        edge = (int(fr * 0.58), int(fg * 0.58), int(fb * 0.58))
        sp = [_project(v) for v in w]
        out.append((depth, sp, fill, edge))
    return out


def _collect(unit, yaw_deg, pose):
    """返回可见面 all_faces：世界顶点（已绕 y 旋转 yaw）后计算。"""
    parts = _world_parts(unit, pose)
    th = math.radians(yaw_deg)
    cth, sth = math.cos(th), math.sin(th)

    def yaw_v(v):
        x, y, z = v
        return (x * cth + z * sth, y, -x * sth + z * cth)

    all_faces = []
    for color, verts, faces, sh in parts:
        all_faces.extend(_mesh_faces(color, [yaw_v(v) for v in verts], faces, shiny=sh))
    assert all_faces, "无可见面"
    return all_faces


def _lock_of(all_faces, cell, pad):
    """视窗锁定：(scale, ox, oy)。同一锁定的多帧共用比例与锚点，位移才可见。"""
    xs = [p[0] for _d, sp, _f, _e in all_faces for p in sp]
    ys = [p[1] for _d, sp, _f, _e in all_faces for p in sp]
    min_x, max_x, min_y, max_y = min(xs), max(xs), min(ys), max(ys)
    span = max(max_x - min_x, max_y - min_y)
    scale = cell * SS * (1 - 2 * pad) / span
    ox = cell * SS / 2 - (min_x + max_x) / 2 * scale
    oy = cell * SS * (1 - pad) - max_y * scale
    return (scale, ox, oy)


def _bleed_rgb(img, iters=12):
    """把不透明像素的 RGB 扩散进透明区——LANCZOS 缩放才不会产生暗/黑边。

    alpha 通道不动；仅 RGB 传播，供半透明边缘像素插值用。
    """
    import numpy as np
    arr = np.array(img)
    rgb = arr[:, :, :3].astype(np.float32)
    known = arr[:, :, 3] > 0
    if known.all() or not known.any():
        return img

    def shift(a, dy, dx):
        out = np.zeros_like(a)
        h = a.shape[0]
        w = a.shape[1] if a.ndim > 1 else 0
        ys = slice(max(0, dy), h + min(0, dy))
        yd = slice(max(0, -dy), h + min(0, -dy))
        if a.ndim == 1:
            out[yd] = a[ys]
            return out
        xs = slice(max(0, dx), w + min(0, dx))
        xd = slice(max(0, -dx), w + min(0, -dx))
        out[yd, xd] = a[ys, xs]
        return out

    known_f = known.astype(np.float32)
    for _ in range(iters):
        weight = np.zeros(rgb.shape[:2], np.float32)
        acc = np.zeros_like(rgb)
        for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            weight += shift(known_f, dy, dx)
            acc += shift(rgb * known_f[..., None], dy, dx)
        fill = (~known) & (weight > 0)
        if not fill.any():
            break
        rgb[fill] = (acc / np.maximum(weight, 1e-6)[..., None])[fill]
        known |= fill
        known_f = known.astype(np.float32)
    arr[:, :, :3] = np.clip(rgb, 0, 255).astype(np.uint8)
    return Image.fromarray(arr, "RGBA")


def _draw(all_faces, lock, cell):
    scale, ox, oy = lock

    def to_px(p):
        return (p[0] * scale + ox, p[1] * scale + oy)

    # 透明底（RTS sprite 需要 alpha）；RGB bleed 防缩放暗边
    img = Image.new("RGBA", (cell * SS, cell * SS), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    all_faces.sort(key=lambda f: f[0])
    for _d, sp, fill, edge in all_faces:
        draw.polygon([to_px(p) for p in sp], fill=fill + (255,), outline=edge + (255,))

    img = _bleed_rgb(img)
    # RGB 与 alpha 分离缩放：PIL 对 RGBA 的 resize 走预乘 alpha，
    # 会把透明像素的 bleed 色清零（正是暗边根源）；分开缩再合成。
    rgb_s = img.convert("RGB").resize((cell, cell), Image.LANCZOS)
    a_s = img.getchannel("A").resize((cell, cell), Image.LANCZOS)
    out = rgb_s.convert("RGBA")
    out.putalpha(a_s)
    return out


def render_unit(unit, yaw_deg=0.0, anim_name=None, t=0.0, cell=512, pad=0.06, lock=None):
    pose = sample_anim(unit, anim_name, t) if anim_name else None
    all_faces = _collect(unit, yaw_deg, pose)
    return _draw(all_faces, lock or _lock_of(all_faces, cell, pad), cell)


def anim_strip(unit, anim_name, frames=6, yaw_deg=45.0, cell=384, pad=0.08, gap=6):
    """某段动画的等间隔序列帧（所有帧共用由整段包围盒求出的视窗锁定）。"""
    from .model import anim_duration
    dur = anim_duration(unit.animations[anim_name])
    ts = [dur * i / (frames - 1) for i in range(frames)]
    collected = [_collect(unit, yaw_deg, sample_anim(unit, anim_name, t)) for t in ts]
    union = [f for fs in collected for f in fs]
    lock = _lock_of(union, cell, pad)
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


def render_dirs(unit, dirs=32, anim_name=None, t=0.0, cell=512, pad=0.06):
    """返回 dirs 个水平朝向的 tile 列表（步长 360/dirs，yaw=0 为模型前方）。

    32 向时取偶数下标即得 16 向、再取偶数即得 8 向，三层密度同源。
    """
    if not isinstance(dirs, int) or dirs < 4 or dirs > 64:
        raise ValueError(f"dirs 须为 4..64 的整数（常用 8/16/32），收到 {dirs!r}")
    step = 360.0 / dirs
    return [render_unit(unit, yaw_deg=k * step, anim_name=anim_name, t=t, cell=cell, pad=pad)
            for k in range(dirs)]


def render_sheet(unit, cell=512, anim_name=None, t=0.0, dirs=8, cols=None, gap=8):
    """dirs 个水平朝向的 sprite 拼板（8/16/32 向）。"""
    tiles = render_dirs(unit, dirs=dirs, anim_name=anim_name, t=t, cell=cell)
    return sheet_of(tiles, cols=cols if cols is not None else (4 if dirs <= 8 else 8), gap=gap)
