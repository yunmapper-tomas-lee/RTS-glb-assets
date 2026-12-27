"""把 units/ 的 59 个 RA2 单位按 proc 几何路线建模，GLB 写到 generated/glb/。

用法：
  python -m proc.build_ra2            # 全部
  python -m proc.build_ra2 ra2_allies_grizzly ra2_soviet_kirov

RTS 合规门禁：每个 GLB 必须有 Idle/Walk/Fire 三轨；节点名唯一；meta.unitType 合法；
车轮节点 wheel_*、炮塔 turret。
"""
import logging
import sys
from pathlib import Path

from .glb import build_glb, verify_glb
from .ra2_units import RA2_BUILDERS
from .rts import UNIT_TYPES, ContractError

OUT = Path(__file__).resolve().parent.parent / "generated" / "glb"
log = logging.getLogger("proc.build_ra2")


def check_rts(unit):
    """RTS 接入规范校验：动画三轨 + 节点名唯一 + meta 合法 + wheel_*/turret 命名。"""
    missing = {"Idle", "Walk", "Fire"} - set(unit.animations)
    if missing:
        raise ContractError(f"{unit.name} 缺动画轨: {sorted(missing)}")
    names = [n.name for n in unit.nodes()]
    dupes = sorted({n for n in names if names.count(n) > 1})
    if dupes:
        raise ContractError(f"{unit.name} 节点名重复: {dupes}")
    unit_type = (unit.meta or {}).get("unitType")
    if unit_type not in UNIT_TYPES:
        raise ContractError(f"{unit.name} meta.unitType 非法: {unit_type!r}")
    for n in names:
        if n.startswith(("wl", "wr")) and n[2:3].isdigit():
            raise ContractError(f"{unit.name} 旧轮命名 {n}（应为 wheel_*）")
    return names


def main(argv=None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    names = argv if argv is not None else sys.argv[1:]
    names = names or sorted(RA2_BUILDERS)
    OUT.mkdir(parents=True, exist_ok=True)
    ok = fail = 0
    n_wheel = n_turret = 0
    for name in names:
        if name not in RA2_BUILDERS:
            log.error("[??] %s: 未定义", name)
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
            log.info("[OK] %s  %s B  anims=%s  wheel_*=%d turret=%d",
                     p.name, f"{len(glb):,}", list(unit.animations),
                     int(has_wh), int(has_tu))
            ok += 1
        except Exception:      # 单单位失败不中断整批，打印 traceback 便于定位
            log.exception("[FAIL] %s", name)
            fail += 1
    log.info("完成：ok=%d fail=%d wheel_*=%d turret=%d → %s",
             ok, fail, n_wheel, n_turret, OUT)
    return 1 if fail else 0


if __name__ == "__main__":
    raise SystemExit(main())
