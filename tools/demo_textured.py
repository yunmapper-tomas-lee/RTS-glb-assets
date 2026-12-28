"""P1 对照实验：同一份 grizzly 几何，plain（顶点色）vs textured（程序化贴图）。

用法（在仓库根目录，任意 python）：
    python tools/demo_textured.py

产物（generated/demo_textured/）：
    ra2_demo_grizzly_textured.glb   带内嵌贴图的 GLB（可过 Khronos validator）
    compare_yaw0.png                plain vs textured，yaw=0，512px
    compare_4dir.png                4 方向 × plain/textured 对照表
"""
import json
import struct
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PIL import Image, ImageDraw  # noqa: E402

from proc.glb import build_glb, verify_glb  # noqa: E402
from proc.ra2_units import RA2_BUILDERS  # noqa: E402
from proc.render import render_unit  # noqa: E402
from proc.textured_demo import build_demo_grizzly_textured  # noqa: E402

OUT = ROOT / "generated" / "demo_textured"


def label(img, text):
    out = img.copy()
    d = ImageDraw.Draw(out)
    d.rectangle([0, 0, 300, 22], fill=(20, 20, 20, 220))
    d.text((6, 5), text, fill=(240, 240, 240, 255))
    return out


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    plain = RA2_BUILDERS["ra2_allies_grizzly"]()
    textured = build_demo_grizzly_textured()

    # ---- GLB ----
    t0 = time.perf_counter()
    glb = build_glb(textured)
    verify_glb(glb, sum(1 for a in textured.animations.values() if a))
    (OUT / "ra2_demo_grizzly_textured.glb").write_bytes(glb)
    jlen = struct.unpack("<I", glb[12:16])[0]
    root = json.loads(glb[20:20 + jlen])
    print(f"GLB {len(glb):,} B, {time.perf_counter() - t0:.2f}s；"
          f"images={len(root.get('images', []))} textures={len(root.get('textures', []))} "
          f"materials={[m['name'] for m in root['materials']]}")

    # ---- 单方向对照（512px）----
    t0 = time.perf_counter()
    plain_img = render_unit(plain, yaw_deg=0.0, cell=512)
    tex_img = render_unit(textured, yaw_deg=0.0, cell=512)
    print(f"render yaw0: plain+textured {time.perf_counter() - t0:.2f}s")
    sheet = Image.new("RGBA", (512 * 2, 512), (30, 30, 30, 255))
    sheet.alpha_composite(label(plain_img, "plain (vertex color)"), (0, 0))
    sheet.alpha_composite(label(tex_img, "textured (procedural P1)"), (512, 0))
    sheet.save(OUT / "compare_yaw0.png")

    # ---- 4 方向对照表 ----
    cell = 320
    dirs = (0, 90, 180, 270)
    rows = []
    t0 = time.perf_counter()
    for yaw in dirs:
        rows.append((render_unit(plain, yaw_deg=yaw, cell=cell),
                     render_unit(textured, yaw_deg=yaw, cell=cell)))
    print(f"render 4dir: {time.perf_counter() - t0:.2f}s")
    sheet = Image.new("RGBA", (cell * len(dirs), cell * 2 + 30), (30, 30, 30, 255))
    d = ImageDraw.Draw(sheet)
    d.text((8, 6), "plain", fill=(240, 240, 240, 255))
    d.text((8, cell + 16), "textured", fill=(240, 240, 240, 255))
    for i, (p, t) in enumerate(rows):
        sheet.alpha_composite(p, (i * cell, 26))
        sheet.alpha_composite(t, (i * cell, cell + 36))
    sheet.save(OUT / "compare_4dir.png")
    print("saved →", OUT)


if __name__ == "__main__":
    main()
