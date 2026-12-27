"""批处理入口：生成单位的 GLB + 8/16/32 方向 sprite + meta.json。

用法：
  python -m proc.main                    # 全部注册单位（ra2_* 优先，--legacy 追加旧 6 单位）
  python -m proc.main ra2_allies_grizzly ra2_soviet_kirov   # 指定单位
  python -m proc.main --dirs 16          # 16 方向（8/16/32 任选）
  python -m proc.main --anim             # 额外输出每段动画的 6 帧序列图

sprite 命名：sprites/<单位>/dir_<k>.png（k 从 0 起，yaw = k·360/dirs，0 为前方 +x）。
32 向取偶数下标即 16 向、再取偶数即 8 向，三种密度同源，混用不会对不齐。
每个 sprite 目录含 meta.json（unitType/speed/cycleDistance/anim 信息，与 GLB extras 同源）。
"""
import json
import sys
from pathlib import Path

from .glb import build_glb, verify_glb
from .model import anim_duration
from .ra2_units import RA2_BUILDERS
from .render import anim_strip, render_dirs, render_sheet
from .units import BUILDERS as LEGACY_BUILDERS

OUT = Path(__file__).resolve().parent.parent / "generated"


def _parse_dirs(argv):
    """--dirs N（8/16/32），默认 32。"""
    for i, a in enumerate(argv):
        if a == "--dirs" and i + 1 < len(argv):
            n = int(argv[i + 1])
            if n not in (8, 16, 32):
                raise SystemExit(f"--dirs 只支持 8/16/32，收到 {n}")
            return n
        if a.startswith("--dirs="):
            n = int(a.split("=", 1)[1])
            if n not in (8, 16, 32):
                raise SystemExit(f"--dirs 只支持 8/16/32，收到 {n}")
            return n
    return 32


def _meta_of(unit, dirs, cell):
    """sprite meta.json 内容（与 GLB extras 同源）。"""
    anims = {}
    for name, spec in unit.animations.items():
        if not spec:
            continue
        anims[name] = {
            "duration": round(anim_duration(spec), 3),
            "loop": name in ("Idle", "Walk", "Move"),
        }
        if name == "Walk" and unit.meta.get("walkCycleDistance"):
            anims[name]["cycleDistance"] = unit.meta["walkCycleDistance"]
    return {
        "name": unit.name,
        **{k: v for k, v in unit.meta.items()},
        "sprite": {"dirs": dirs, "cell": cell,
                   "yaw0": "front(+x)", "yawStep": 360.0 / dirs,
                   "pivot": [0.5, 1.0]},
        "anims": anims,
    }


def main():
    argv = sys.argv[1:]
    dirs = _parse_dirs(argv)
    with_anim = "--anim" in argv
    legacy = "--legacy" in argv
    args = [a for a in argv if not a.startswith("--") and not a.isdigit()]
    registry = dict(RA2_BUILDERS)
    if legacy:
        registry.update(LEGACY_BUILDERS)
    names = args or sorted(registry)
    glb_dir = OUT / "glb"
    spr_dir = OUT / "sprites"
    anim_dir = OUT / "anim"
    glb_dir.mkdir(parents=True, exist_ok=True)
    spr_dir.mkdir(parents=True, exist_ok=True)

    for name in names:
        unit = registry[name]()
        # 1) GLB
        glb = build_glb(unit)
        n_anims = sum(1 for a in unit.animations.values() if a)
        verify_glb(glb, expect_anims=n_anims)
        p = glb_dir / f"{name}.glb"
        p.write_bytes(glb)
        print(f"[GLB] {p.relative_to(OUT)}  {len(glb):,} B  动画: {list(unit.animations)}")

        # 2) N 方向 sprite（零填充命名，32 向时 dir_00..dir_31；先清旧命名残留）
        udir = spr_dir / name
        udir.mkdir(exist_ok=True)
        for old in udir.glob("dir_*.png"):
            old.unlink()
        tiles = render_dirs(unit, dirs=dirs, cell=512)
        width = len(str(dirs - 1))
        for k, tile in enumerate(tiles):
            tile.save(udir / f"dir_{k:0{width}d}.png")   # RGBA 透明底
        sheet = render_sheet(unit, cell=512, dirs=dirs)
        sheet.save(spr_dir / f"{name}_sheet.png")
        (udir / "meta.json").write_text(
            json.dumps(_meta_of(unit, dirs, 512), ensure_ascii=False, indent=2),
            encoding="utf-8")
        print(f"[SPR] {name}: {dirs} 方向 + sheet + meta 完成")

        # 3) 每段动画的序列帧（共用视窗，位移可见）
        if with_anim:
            anim_dir.mkdir(parents=True, exist_ok=True)
            action = [a for a, spec in unit.animations.items()
                      if a != "Idle" and spec] or ["Idle"]
            for anim in action:
                strip = anim_strip(unit, anim, frames=6, yaw_deg=45.0, cell=384)
                strip.save(anim_dir / f"{name}_{anim}.png")
                print(f"[ANIM] {name}/{anim}: 6 帧")

    print(f"完成：{len(names)} 个单位 × {dirs} 方向")



if __name__ == "__main__":
    main()
