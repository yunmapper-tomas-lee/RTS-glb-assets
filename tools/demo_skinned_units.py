"""P3 落地：把蒙皮用到真实 RTS 单位（GI / 狗）的变体，并做 rigid vs skinned 对照。

用法（仓库根目录）：
    python tools/demo_skinned_units.py

产物（generated/skinned_units/）：
    ra2_allies_gi_skinned.glb / ra2_soviet_dog_skinned.glb   （带 skins，Khronos 0/0）
    compare_gi.png / compare_dog.png                         （original vs skinned，Walk 中间帧）
    walk_gi_skinned.png / walk_dog_skinned.png               （6 帧 Walk 序列，看膝盖弯曲）
"""
import json
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PIL import Image, ImageDraw  # noqa: E402

from proc.glb import build_glb, verify_glb  # noqa: E402
from proc.ra2_units import RA2_BUILDERS  # noqa: E402
from proc.render import anim_strip, render_unit  # noqa: E402
from proc.skinned_units import SKINNED_BUILDERS  # noqa: E402

OUT = ROOT / "generated" / "skinned_units"
CELL = 384
PAIRS = (("ra2_allies_gi", "ra2_allies_gi_skinned", "GI"),
         ("ra2_soviet_dog", "ra2_soviet_dog_skinned", "dog"))


def label(img, text):
    out = img.copy()
    d = ImageDraw.Draw(out)
    d.rectangle([0, 0, 320, 22], fill=(20, 20, 20, 230))
    d.text((6, 5), text, fill=(240, 240, 240, 255))
    return out


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    for base_name, skin_name, tag in PAIRS:
        base = RA2_BUILDERS[base_name]()
        skin_ik = SKINNED_BUILDERS[skin_name]()
        skin_plain = SKINNED_BUILDERS[skin_name](ik=False)

        glb = build_glb(skin_ik)
        verify_glb(glb, expect_anims=sum(1 for a in skin_ik.animations.values() if a))
        (OUT / f"{skin_name}.glb").write_bytes(glb)
        jlen = struct.unpack("<I", glb[12:16])[0]
        root = json.loads(glb[20:20 + jlen])
        skins = root.get("skins", [])
        print(f"{skin_name}: {len(glb):,} B, skins={len(skins)}, "
              f"joints={[len(s['joints']) for s in skins]}, "
              f"root_skin={root['nodes'][0].get('skin')}")

        a = render_unit(base, yaw_deg=25, cell=CELL, anim_name="Walk", t=0.35)
        b = render_unit(skin_plain, yaw_deg=25, cell=CELL, anim_name="Walk", t=0.35)
        c = render_unit(skin_ik, yaw_deg=25, cell=CELL, anim_name="Walk", t=0.35)
        cmp3 = Image.new("RGBA", (CELL * 3, CELL), (30, 30, 30, 255))
        cmp3.alpha_composite(label(a, f"{tag}: original (rigid legs)"), (0, 0))
        cmp3.alpha_composite(label(b, f"{tag}: skinned, no IK"), (CELL, 0))
        cmp3.alpha_composite(label(c, f"{tag}: skinned + foot IK"), (CELL * 2, 0))
        cmp3.save(OUT / f"compare_{tag.lower()}.png")

        strip = anim_strip(skin_ik, "Walk", frames=6, yaw_deg=25, cell=320, pad=0.08)
        strip.save(OUT / f"walk_{tag.lower()}_skinned.png")
    print("saved →", OUT)


if __name__ == "__main__":
    main()
