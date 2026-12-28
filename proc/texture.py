"""P1：程序化贴图 + UV 投影（零外部素材，确定性字节）。

设计：
- 贴图在运行时用固定种子程序化生成（PIL + numpy），不依赖图片文件；
  `TEXTURES[name].png_bytes()` 的字节在同一 Pillow 版本下确定，可进 GLB / golden。
- UV 投影两种模式：
  - "triplanar"：世界坐标三平面平铺（camo/metal/rubber 等无缝贴图）；
  - "decal"：把**整个部件的世界包围盒**映射到 0..1（编号/星标等一次性贴花），
    wrap 用 CLAMP。
- 投影逻辑只有这一份：GLB 导出与 sprite 渲染都调用 `face_uvs`，避免两边漂移。
"""
import hashlib
import io
import math
import random

import numpy as np
from PIL import Image, ImageDraw, ImageFont

# 1 格 = 1 米；camo 每 2.5 米一个循环（大块迷彩不碎）
DEFAULT_UV_SCALE = 0.4


class Texture:
    """一张贴图 + 采样方式。image 为 RGBA，像素级确定。"""

    __slots__ = ("name", "image", "uv_mode", "uv_scale", "wrap")

    def __init__(self, name, image, *, uv_mode="triplanar", uv_scale=1.0, wrap="repeat"):
        self.name = name
        self.image = image.convert("RGBA")
        self.uv_mode = uv_mode
        self.uv_scale = uv_scale
        self.wrap = wrap

    def png_bytes(self):
        buf = io.BytesIO()
        self.image.save(buf, format="PNG", optimize=False)
        return buf.getvalue()

    def array(self):
        """(H, W, 3) uint8，供 numpy 采样。"""
        return np.asarray(self.image, dtype=np.uint8)[:, :, :3]


# ---------------------------------------------------------------- 程序化图案

def _camo(size=256, base=(91, 107, 82), seed=7):
    """无缝迷彩：在四周重复绘制色块，保证 wrap 后接缝不可见。"""
    img = Image.new("RGB", (size, size), base)
    draw = ImageDraw.Draw(img)
    rnd = random.Random(seed)
    palette = [(58, 66, 52), (110, 123, 140), (75, 83, 64), (52, 58, 46)]
    for _ in range(26):
        color = rnd.choice(palette)
        x, y = rnd.uniform(0, size), rnd.uniform(0, size)
        rx, ry = rnd.uniform(size * 0.08, size * 0.24), rnd.uniform(size * 0.06, size * 0.2)
        for ox in (-size, 0, size):
            for oy in (-size, 0, size):
                draw.ellipse([x + ox - rx, y + oy - ry, x + ox + rx, y + oy + ry], fill=color)
    # 轻微颗粒（固定种子）
    arr = np.asarray(img, dtype=np.int16)
    noise = np.random.RandomState(seed + 1).randint(-9, 10, size=(size, size, 1))
    arr = np.clip(arr + noise, 0, 255)
    return Image.fromarray(arr.astype(np.uint8), "RGB")


def _metal(size=256, seed=3):
    """拉丝金属 + 面板线。"""
    rnd = np.random.RandomState(seed)
    base = np.linspace(118, 152, size, dtype=np.float32)[None, :]
    arr = np.repeat(base, size, axis=0)
    arr += rnd.normal(0, 5, (size, size)).astype(np.float32)
    arr = np.clip(arr, 0, 255).astype(np.uint8)
    img = Image.fromarray(np.stack([arr, arr + 4 if arr.max() < 250 else arr, arr + 8 if arr.max() < 250 else arr], axis=-1).clip(0, 255).astype(np.uint8), "RGB")
    draw = ImageDraw.Draw(img)
    for x in (0, 64, 128, 192):
        draw.line([(x, 0), (x, size)], fill=(70, 74, 80), width=2)
    for _ in range(30):
        y = rnd.randint(0, size - 1)
        draw.line([(0, y), (size, y)], fill=(96, 100, 106), width=1)
    return img


def _rubber(size=128, seed=5):
    """履带/轮胎：暗底 + 斜向花纹。"""
    img = Image.new("RGB", (size, size), (31, 31, 35))
    draw = ImageDraw.Draw(img)
    for i in range(-size, size * 2, 16):
        draw.line([(i, 0), (i + size, size)], fill=(44, 44, 50), width=6)
    return img


def _glass(size=128, seed=9):
    """深色玻璃/高光件：竖直渐变 + 一条高光。"""
    arr = np.zeros((size, size, 3), np.uint8)
    for y in range(size):
        t = y / (size - 1)
        arr[y, :] = (int(22 + 30 * t), int(30 + 36 * t), int(40 + 44 * t))
    arr[:, 20:34] = np.clip(arr[:, 20:34].astype(np.int16) + 70, 0, 255)
    return Image.fromarray(arr, "RGB")


def _decal(size=(256, 128), text="08", *, star=True, seed=11):
    """贴花：迷彩底 + 白色星标 + 编号文字（不透明，贴花板用 camo 底自然融入）。"""
    w, h = size
    img = _camo(max(w, h), seed=seed).resize((w, h), Image.NEAREST).convert("RGBA")
    draw = ImageDraw.Draw(img)
    if star:
        cx, cy, r = h * 0.5, h * 0.5, h * 0.28
        pts = []
        for i in range(10):
            ang = -math.pi / 2 + i * math.pi / 5
            rr = r if i % 2 == 0 else r * 0.42
            pts.append((cx + rr * math.cos(ang), cy + rr * math.sin(ang)))
        draw.polygon(pts, fill=(232, 232, 224, 255), outline=(30, 30, 30, 255))
    try:
        font = ImageFont.load_default(size=int(h * 0.34))
    except TypeError:                       # 旧 Pillow
        font = ImageFont.load_default()
    bbox = draw.textbbox((0, 0), text, font=font)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    draw.text((w - tw - h * 0.24, (h - th) / 2 - bbox[1]), text, font=font,
              fill=(232, 232, 224, 255), stroke_width=2, stroke_fill=(30, 30, 30, 255))
    return img


def _registry():
    return {
        "camo": Texture("camo", _camo(), uv_scale=0.55),
        "camo_dark": Texture("camo_dark", _camo(base=(78, 83, 70), seed=21), uv_scale=0.55),
        "metal": Texture("metal", _metal(), uv_scale=0.8),
        "rubber": Texture("rubber", _rubber(), uv_scale=1.6),
        "glass": Texture("glass", _glass(), uv_mode="decal", uv_scale=1.0, wrap="clamp"),
        "decal_grizzly": Texture("decal_grizzly", _decal(text="08"),
                                 uv_mode="decal", uv_scale=1.0, wrap="clamp"),
        "decal_star": Texture("decal_star", _decal(text="", star=True, seed=13),
                              uv_mode="decal", uv_scale=1.0, wrap="clamp"),
    }


TEXTURES = _registry()


def get(name):
    """按名字取贴图；None 返回 None。"""
    if name is None:
        return None
    if name not in TEXTURES:
        raise KeyError(f"未知贴图 {name!r}（可选 {sorted(TEXTURES)}）")
    return TEXTURES[name]


def digest(name):
    """贴图内容摘要（测试/调试用）。"""
    return hashlib.sha256(get(name).png_bytes()).hexdigest()


# ---------------------------------------------------------------- UV 投影

def _triplanar_uv(v, n, scale):
    ax, ay, az = abs(n[0]), abs(n[1]), abs(n[2])
    if ax >= ay and ax >= az:
        u, vv = v[2], v[1]
    elif ay >= az:
        u, vv = v[0], v[2]
    else:
        u, vv = v[0], v[1]
    return (u * 0.5 * scale, vv * 0.5 * scale)


def _decal_uv(v, n, bbox):
    """把部件世界包围盒投到 0..1。按法线主导轴选平面；v 轴翻转让人像正立。"""
    minx, miny, minz, maxx, maxy, maxz = bbox
    ax, ay, az = abs(n[0]), abs(n[1]), abs(n[2])
    if ax >= ay and ax >= az:
        u = (v[2] - minz) / max(maxz - minz, 1e-6)
        vv = 1.0 - (v[1] - miny) / max(maxy - miny, 1e-6)
    elif ay >= az:
        u = (v[0] - minx) / max(maxx - minx, 1e-6)
        vv = 1.0 - (v[2] - minz) / max(maxz - minz, 1e-6)
    else:
        u = (v[0] - minx) / max(maxx - minx, 1e-6)
        vv = 1.0 - (v[1] - miny) / max(maxy - miny, 1e-6)
    return (u, vv)


def face_uvs(w, n, mesh_bbox, *, mode="triplanar", scale=1.0, wrap="repeat"):
    """一个面的逐顶点 UV。GLB 与 render 共用这一份实现。"""
    if mode == "decal":
        return [_decal_uv(v, n, mesh_bbox) for v in w]
    return [_triplanar_uv(v, n, scale) for v in w]


def wrap_uv(u, v, wrap):
    """采样前把 UV 折到 [0,1)（repeat）或 clamp 到 [0,1]。"""
    if wrap == "clamp":
        return min(max(u, 0.0), 1.0), min(max(v, 0.0), 1.0)
    return u - math.floor(u), v - math.floor(v)


def bbox_of(verts):
    xs = [v[0] for v in verts]
    ys = [v[1] for v in verts]
    zs = [v[2] for v in verts]
    return (min(xs), min(ys), min(zs), max(xs), max(ys), max(zs))
