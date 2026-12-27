"""把 units/ 的 59 个 RA2 单位按 proc 几何路线建模，GLB 写到 generated/glb/。

用法：
  python -m proc.build_ra2            # 全部
  python -m proc.build_ra2 ra2_allies_grizzly ra2_soviet_kirov

RTS 合规门禁：每个 GLB 必须有 Idle/Walk/Fire 三轨；车轮节点 wheel_*、炮塔 turret。
"""
import sys
from pathlib import Path

from .glb import build_glb, verify_glb
from .ra2_units import RA2_BUILDERS

OUT = Path(__file__).resolve().parent.parent / "generated" / "glb"


def check_rts(unit):
    """RTS 接入规范校验：动画三轨 + wheel_*/turret 节点命名。"""
    anims = set(unit.animations)
    need = {"Idle", "Walk", "Fire"}
    missing = need - anims
    if missing:
        raise AssertionError(f"{unit.name} 缺动画轨: {missing}")
    names = [n.name for n in unit.nodes()]
    for n in names:
        if n.startswith(("wl", "wr")) and n[2:3].isdigit():
            raise AssertionError(f"{unit.name} 旧轮命名 {n}（应为 wheel_*）")
    return names


def main():
    argv = sys.argv[1:]
    names = argv or sorted(RA2_BUILDERS)
    OUT.mkdir(parents=True, exist_ok=True)
    ok = fail = 0
    n_wheel = n_turret = 0
    for name in names:
        if name not in RA2_BUILDERS:
            print(f"[??] {name}: 未定义")
            fail += 1
            continue
        try:
            unit = RA2_BUILDERS[name]()
            names_ = check_rts(unit)
            glb = build_glb(unit)
            # 空动画（建筑 Walk={}）不导出 clip，按非空动画数校验
            n_anims = sum(1 for a in unit.animations.values() if a)
            verify_glb(glb, expect_anims=n_anims)
            p = OUT / f"{name}.glb"
            p.write_bytes(glb)
            has_wh = any(n.startswith("wheel") for n in names_)
            has_tu = "turret" in names_
            n_wheel += has_wh
            n_turret += has_tu
            print(f"[OK] {p.name}  {len(glb):,} B  anims={list(unit.animations)}"
                  f"  wheel_*={int(has_wh)} turret={int(has_tu)}")
            ok += 1
        except Exception as e:
            print(f"[FAIL] {name}: {e}")
            fail += 1
    print(f"完成：ok={ok} fail={fail} wheel_*={n_wheel} turret={n_turret} → {OUT}")
    return 1 if fail else 0


if __name__ == "__main__":
    raise SystemExit(main())
