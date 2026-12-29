"""P3 落地：真实 RTS 单位（GI / 狗 / squid）的蒙皮变体与对照图。

用法（仓库根目录）：
    python tools/demo_skinned_units.py

产物（generated/skinned_units/）：
    <unit>_skinned.glb            带 skins（Khronos 0 error / 0 warning）
    compare_*.png                 original / skinned(no IK) / skinned+IK（squid 为两列）
    walk_*_skinned.png            6 帧 Walk 序列（脚部 planted-foot）
    hands_gi_fire.png             GI Fire：双手 IK 到枪身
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
from proc.skinned_squid import SKINNED_BUILDERS as SQUID_BUILDERS  # noqa: E402
from proc.skinned_units import SKINNED_BUILDERS  # noqa: E402

OUT = ROOT / "generated" / "skinned_units"
CELL = 384
CASES = (
    ("ra2_allies_gi", "ra2_allies_gi_skinned", "gi", True),
    ("ra2_soviet_dog", "ra2_soviet_dog_skinned", "dog", True),
    ("ra2_soviet_squid", "ra2_soviet_squid_skinned", "squid", False),
)


def label(img, text):
    out = img.copy()
    d = ImageDraw.Draw(out)
    d.rectangle([0, 0, 340, 22], fill=(20, 20, 20, 230))
    d.text((6, 5), text, fill=(240, 240, 240, 255))
    return out


def _builders(skin_name):
    return SQUID_BUILDERS if skin_name.endswith("squid_skinned") else SKINNED_BUILDERS


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    gi = None
    for base_name, skin_name, tag, has_ik in CASES:
        base = RA2_BUILDERS[base_name]()
        builder = _builders(skin_name)[skin_name]
        skin_ik = builder()
        skin_plain = builder(ik=False) if has_ik else None

        glb = build_glb(skin_ik)
        verify_glb(glb, expect_anims=sum(1 for a in skin_ik.animations.values() if a))
        (OUT / f"{skin_name}.glb").write_bytes(glb)
        jlen = struct.unpack("<I", glb[12:16])[0]
        root = json.loads(glb[20:20 + jlen])
        skins = root.get("skins", [])
        print(f"{skin_name}: {len(glb):,} B, skins={len(skins)}, "
              f"joints={[len(s['joints']) for s in skins]}, root_skin={root['nodes'][0].get('skin')}")

        a = render_unit(base, yaw_deg=25, cell=CELL, anim_name="Walk", t=0.35)
        imgs = [label(a, f"{tag}: original (rigid)")]
        if skin_plain is not None:
            b = render_unit(skin_plain, yaw_deg=25, cell=CELL, anim_name="Walk", t=0.35)
            imgs.append(label(b, f"{tag}: skinned, no IK"))
        c = render_unit(skin_ik, yaw_deg=25, cell=CELL, anim_name="Walk", t=0.35)
        imgs.append(label(c, f"{tag}: skinned + IK"))
        cmp_img = Image.new("RGBA", (CELL * len(imgs), CELL), (30, 30, 30, 255))
        for i, im in enumerate(imgs):
            cmp_img.alpha_composite(im, (CELL * i, 0))
        cmp_img.save(OUT / f"compare_{tag}.png")

        strip = anim_strip(skin_ik, "Walk", frames=6, yaw_deg=25, cell=320, pad=0.08)
        strip.save(OUT / f"walk_{tag}_skinned.png")
        if tag == "gi":
            gi = skin_ik

    if gi is not None:
        a = render_unit(gi, yaw_deg=35, cell=CELL, anim_name="Fire", t=0.0)
        b = render_unit(gi, yaw_deg=35, cell=CELL, anim_name="Fire", t=0.12)
        img = Image.new("RGBA", (CELL * 2, CELL), (30, 30, 30, 255))
        img.alpha_composite(label(a, "GI Fire: both hands on gun (IK)"), (0, 0))
        img.alpha_composite(label(b, "GI Fire: recoil, hands follow"), (CELL, 0))
        img.save(OUT / "hands_gi_fire.png")
        r0 = render_unit(gi, yaw_deg=35, cell=CELL, anim_name="Reload", t=0.0)
        r1 = render_unit(gi, yaw_deg=35, cell=CELL, anim_name="Reload", t=0.35)
        img = Image.new("RGBA", (CELL * 2, CELL), (30, 30, 30, 255))
        img.alpha_composite(label(r0, "GI Reload t=0: grip"), (0, 0))
        img.alpha_composite(label(r1, "GI Reload t=0.35: mag drop"), (CELL, 0))
        img.save(OUT / "reload_gi.png")
    print("saved →", OUT)


if __name__ == "__main__":
    main()
