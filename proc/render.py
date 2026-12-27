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

from PIL import Image, ImageDraw

from . import geom
from .model import anim_duration, mat_apply, mat_identity, mat_mul, mat_trs, sample_anim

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

# 背面剔除阈值：判据是角度（≈cos 89.4°），所以必须用单位法线比，与面面积无关
FACE_EPS = 0.01

# 可用的方向密度：4/8/16/32/64 同为 2 的幂，高档位取偶数下标即得低档位（同源不抖）
DIR_CHOICES = (4, 8, 16, 32, 64)


class RenderError(ValueError):
    """渲染失败（无可见面 / 方向数非法等）。"""


def validate_dirs(dirs):
    """方向数必须是 2 的幂（4..64）：保证 32→16→8→4 取偶数下标嵌套同源。"""
    if not isinstance(dirs, int) or dirs not in DIR_CHOICES:
        raise RenderError(f"dirs 须为 {DIR_CHOICES} 之一，收到 {dirs!r}")
    return dirs


def _world_parts(unit, pose):
    """[(rgb, [世界顶点], faces, shiny)]——一帧只遍历一次节点树。"""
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


def _mesh_faces(color, verts, faces, shiny=False, center=None):
    """返回 [(depth, [屏幕点], fill_rgb, edge_rgb)]。法线走 geom 共享内核（已朝外校准）。"""
    if not verts:
        return []
    if center is None:
        center = geom.centroid(verts)
    r, g, b = color
    out = []
    for w, n, fc, _area in geom.iter_world_faces(verts, faces, center):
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
        out.append((depth, sp, fill, edge))
    return out


def _collect_from_parts(parts, yaw_deg):
    """把已算好的世界坐标零件绕 y 旋转 yaw 后投影成可见面（每方向只做旋转）。"""
    th = math.radians(yaw_deg)
    cth, sth = math.cos(th), math.sin(th)

    def yaw_v(v):
        x, y, z = v
        return (x * cth + z * sth, y, -x * sth + z * cth)

    all_faces = []
    for color, verts, faces, sh in parts:
        rv = [yaw_v(v) for v in verts]
        all_faces.extend(_mesh_faces(color, rv, faces, shiny=sh))
    return all_faces


def _collect(unit, yaw_deg, pose):
    """返回可见面 all_faces（快捷入口；render_dirs 请复用 _collect_from_parts 的缓存）。"""
    all_faces = _collect_from_parts(_world_parts(unit, pose), yaw_deg)
    if not all_faces:
        raise RenderError("无可见面（检查背面剔除与朝外校准）")
    return all_faces


def _lock_of(all_faces, cell, pad):
    """视窗锁定：(scale, ox, oy)。同一锁定的多帧共用比例与锚点，位移才可见。"""
    xs = [p[0] for _d, sp, _f, _e in all_faces for p in sp]
    ys = [p[1] for _d, sp, _f, _e in all_faces for p in sp]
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
    parts = _world_parts(unit, pose)
    all_faces = _collect_from_parts(parts, yaw_deg)
    if not all_faces:
        raise RenderError("无可见面（检查背面剔除与朝外校准）")
    return _draw(all_faces, lock or _lock_of(all_faces, cell, pad), cell)


def anim_strip(unit, anim_name, frames=6, yaw_deg=45.0, cell=384, pad=0.08, gap=6):
    """某段动画的等间隔序列帧（所有帧共用由整段包围盒求出的视窗锁定）。"""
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

    两阶段：① 一次求出所有方向的可见面与并集视窗；② 共用同一 lock 逐方向绘制。
    这样 32→16→8 不只是抽帧同源，换向时模型缩放也不会"呼吸"。
    """
    validate_dirs(dirs)
    pose = sample_anim(unit, anim_name, t) if anim_name else None
    parts = _world_parts(unit, pose)          # 世界坐标只算一次（32 方向复用）
    step = 360.0 / dirs
    collected = [_collect_from_parts(parts, k * step) for k in range(dirs)]
    union = [f for fs in collected for f in fs]
    if not union:
        raise RenderError("无可见面（检查背面剔除与朝外校准）")
    lock = _lock_of(union, cell, pad)
    return [_draw(fs, lock, cell) for fs in collected]


def render_sheet(unit, cell=512, anim_name=None, t=0.0, dirs=8, cols=None, gap=8):
    """dirs 个水平朝向的 sprite 拼板（4/8/16/32/64 向）。"""
    tiles = render_dirs(unit, dirs=dirs, anim_name=anim_name, t=t, cell=cell)
    return sheet_of(tiles, cols=cols if cols is not None else (4 if dirs <= 8 else 8), gap=gap)
