"""P3 对照实验：骨骼蒙皮（连续管）vs 刚性分段管。

用法（仓库根目录）：
    python tools/demo_skin.py

产物（generated/skin_demo/）：
    ra2_demo_tentacle_skinned.glb   带 skins/JOINTS_0/WEIGHTS_0 的 GLB
    compare_skin.png                6 帧动画：上=蒙皮，下=刚性分段
    rest_vs_pose.png                 蒙皮：静止姿势 vs 弯曲姿势
"""
import json
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PIL import Image, ImageDraw  # noqa: E402

from proc.glb import build_glb, verify_glb  # noqa: E402
from proc.render import anim_strip, render_unit  # noqa: E402
from proc.skin_demo import build_demo_tentacle_rigid, build_demo_tentacle_skinned  # noqa: E402

OUT = ROOT / "generated" / "skin_demo"
FRAMES = 6
CELL = 320


def label(img, text, h=24):
    out = img.copy()
    d = ImageDraw.Draw(out)
    d.rectangle([0, 0, max(220, len(text) * 9), h], fill=(20, 20, 20, 230))
    d.text((6, 5), text, fill=(240, 240, 240, 255))
    return out


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    skinned = build_demo_tentacle_skinned()
    rigid = build_demo_tentacle_rigid()

    glb = build_glb(skinned)
    verify_glb(glb, expect_anims=sum(1 for a in skinned.animations.values() if a))
    (OUT / "ra2_demo_tentacle_skinned.glb").write_bytes(glb)
    jlen = struct.unpack("<I", glb[12:16])[0]
    root = json.loads(glb[20:20 + jlen])
    skins = root.get("skins", [])
    print(f"GLB {len(glb):,} B; skins={len(skins)} joints={[len(s['joints']) for s in skins]}; "
          f"attrs={sorted(root['meshes'][0]['primitives'][0]['attributes'])}")

    strip_s = anim_strip(skinned, "Idle", frames=FRAMES, yaw_deg=0.0, cell=CELL, pad=0.08)
    strip_r = anim_strip(rigid, "Idle", frames=FRAMES, yaw_deg=0.0, cell=CELL, pad=0.08)
    w = max(strip_s.width, strip_r.width)
    out = Image.new("RGBA", (w, strip_s.height + strip_r.height + 40), (30, 30, 30, 255))
    out.alpha_composite(label(strip_s, "skinned (5 bones, 2 influences/vertex)"), (0, 0))
    out.alpha_composite(label(strip_r, "rigid segments (same 5-bone animation)"), (0, strip_s.height + 30))
    out.save(OUT / "compare_skin.png")

    rest = render_unit(skinned, yaw_deg=0.0, cell=CELL)
    pose = render_unit(skinned, yaw_deg=0.0, anim_name="Idle", t=0.6, cell=CELL)
    cmp2 = Image.new("RGBA", (CELL * 2, CELL), (30, 30, 30, 255))
    cmp2.alpha_composite(label(rest, "skinned rest pose"), (0, 0))
    cmp2.alpha_composite(label(pose, "skinned t=0.6s (bent)"), (CELL, 0))
    cmp2.save(OUT / "rest_vs_pose.png")
    print("saved →", OUT)


if __name__ == "__main__":
    main()
