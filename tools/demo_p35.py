"""P3.5 质量项 demo：DQS、蒙皮+贴图、脚部 IK、多进程出图。

用法（仓库根目录）：
    python tools/demo_p35.py

产物（generated/p35/）：
    compare_dqs.png          大角度弯折：LBS vs DQS（素色）
    compare_dqs_texture.png  大角度弯折：LBS vs DQS（迷彩贴图）
    textured_skinned.png     蒙皮+贴图：3 帧迷彩触手
"""
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PIL import Image, ImageDraw  # noqa: E402

from proc.ra2_units import RA2_BUILDERS  # noqa: E402
from proc.render import anim_strip, render_dirs, render_unit  # noqa: E402
from proc.skin_demo import build_demo_tentacle_bend, build_demo_tentacle_textured  # noqa: E402
from proc.skinned_units import build_gi_skinned  # noqa: E402

OUT = ROOT / "generated" / "p35"


def label(img, text):
    out = img.copy()
    d = ImageDraw.Draw(out)
    d.rectangle([0, 0, 340, 22], fill=(20, 20, 20, 230))
    d.text((6, 5), text, fill=(240, 240, 240, 255))
    return out


def pair(unit, text_l, text_r, cell=512, t=1.0, yaw=20):
    a = render_unit(unit, yaw_deg=yaw, cell=cell, anim_name="Idle", t=t,
                    skinning_mode="lbs")
    b = render_unit(unit, yaw_deg=yaw, cell=cell, anim_name="Idle", t=t,
                    skinning_mode="dqs")
    out = Image.new("RGBA", (cell * 2, cell), (30, 30, 30, 255))
    out.alpha_composite(label(a, text_l), (0, 0))
    out.alpha_composite(label(b, text_r), (cell, 0))
    return out


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    pair(build_demo_tentacle_bend(), "LBS (collapse at 120° joint)",
         "DQS (volume preserved)").save(OUT / "compare_dqs.png")
    pair(build_demo_tentacle_bend(textured=True), "LBS + camo texture",
         "DQS + camo texture").save(OUT / "compare_dqs_texture.png")

    tex = build_demo_tentacle_textured()
    frames = [render_unit(tex, yaw_deg=20, cell=384, anim_name="Idle", t=t)
              for t in (0.0, 0.6, 1.2)]
    strip = Image.new("RGBA", (384 * 3, 384), (30, 30, 30, 255))
    for i, im in enumerate(frames):
        strip.alpha_composite(label(im, f"skinned+camo t={0.6 * i:.1f}s"), (384 * i, 0))
    strip.save(OUT / "textured_skinned.png")

    # 多进程出图基准（同一单位、同一参数，只改 jobs）
    unit = RA2_BUILDERS["ra2_allies_grizzly"]()
    base = None
    for jobs in (1, 8):
        t0 = time.perf_counter()
        tiles = render_dirs(unit, dirs=8, cell=512, jobs=jobs)
        dt = time.perf_counter() - t0
        if base is None:
            base = [x.tobytes() for x in tiles]
        print(f"render_dirs 8×512px jobs={jobs}: {dt:.2f}s "
              f"({'same' if [x.tobytes() for x in tiles] == base else 'DIFF'})")
    print("saved →", OUT)


if __name__ == "__main__":
    main()
