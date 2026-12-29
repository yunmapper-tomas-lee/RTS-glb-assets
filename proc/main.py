"""批处理入口：生成单位的 GLB + 4/8/16/32/64 方向 sprite + meta.json。

用法：
  python -m proc.main                    # 全部注册单位（默认只有 59 个 RA2 单位）
  python -m proc.main ra2_allies_grizzly ra2_soviet_kirov   # 指定单位
  python -m proc.main --dirs 16          # 16 方向（4/8/16/32/64，默认 32）
  python -m proc.main --anim             # 额外输出每段动画的 6 帧序列图
  python -m proc.main --legacy           # 追加 6 个写实比例 legacy 单位（非 RTS 合规）
  python -m proc.main -v                 # 失败时打印完整 traceback（默认只打印一行）
  python -m proc.main --out /tmp/out     # 输出目录（默认仓库内 generated/）

sprite 命名：sprites/<单位>/dir_<k>.png（k 从 0 起，yaw = k·360/dirs，0 为前方 +x）。
4/8/16/32/64 为 2 的幂，高档位取偶数下标即低档位，四种密度同源，混用不会对不齐。
每个 sprite 目录含 meta.json（unitType/speed/cycleDistance/anim 信息，与 GLB extras 同源）。

legacy 单位输出到 generated/legacy/（GLB 与 sprite 都隔离），并在 meta.json 标记
"rtsCompliant": false——它们保留 Move/Run/Bomb/Launch/Land 等写实动作名，不套三轨契约。
"""
import json
import logging
import sys
from dataclasses import dataclass, field
from pathlib import Path

from .glb import build_glb, verify_glb
from .model import anim_extras
from .ra2_units import RA2_BUILDERS
from .render import anim_strip, render_dirs, sheet_of, validate_dirs
from .units import BUILDERS as LEGACY_BUILDERS

OUT = Path(__file__).resolve().parent.parent / "generated"
log = logging.getLogger("proc.main")


@dataclass
class Options:
    dirs: int = 32
    with_anim: bool = False
    legacy: bool = False
    verbose: bool = False
    out: str | None = None
    jobs: int = 1          # P3.5：多进程出图（每个方向/帧一个任务）
    names: list[str] = field(default_factory=list)


def _dirs_value(raw):
    try:
        return validate_dirs(int(raw))
    except (TypeError, ValueError) as e:
        raise SystemExit(f"--dirs 非法：{e}") from None


def _jobs_value(raw):
    try:
        n = int(raw)
    except (TypeError, ValueError):
        raise SystemExit(f"--jobs 非法：{raw!r}") from None
    if n < 1:
        raise SystemExit("--jobs 必须 >= 1")
    return n


def _parse_args(argv) -> Options:
    opt = Options()
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == "--dirs":
            if i + 1 >= len(argv):
                raise SystemExit("--dirs 需要一个值（4/8/16/32/64）")
            opt.dirs = _dirs_value(argv[i + 1])
            i += 2
        elif a.startswith("--dirs="):
            opt.dirs = _dirs_value(a.split("=", 1)[1])
            i += 1
        elif a == "--out":
            if i + 1 >= len(argv):
                raise SystemExit("--out 需要一个目录")
            opt.out = argv[i + 1]
            i += 2
        elif a.startswith("--out="):
            opt.out = a.split("=", 1)[1]
            i += 1
        elif a == "--anim":
            opt.with_anim = True
            i += 1
        elif a == "--jobs":
            if i + 1 >= len(argv):
                raise SystemExit("--jobs 需要一个正整数")
            opt.jobs = _jobs_value(argv[i + 1])
            i += 2
        elif a.startswith("--jobs="):
            opt.jobs = _jobs_value(a.split("=", 1)[1])
            i += 1
        elif a == "--legacy":
            opt.legacy = True
            i += 1
        elif a in ("-v", "--verbose"):
            opt.verbose = True
            i += 1
        elif a.startswith("-"):
            raise SystemExit(f"未知参数：{a}")
        else:
            opt.names.append(a)
            i += 1
    return opt


def _registry(include_legacy):
    """RA2 注册表（可选追加 legacy）。同名冲突必须显式报错，不能静默覆盖。"""
    registry = dict(RA2_BUILDERS)
    if include_legacy:
        overlap = sorted(set(registry) & set(LEGACY_BUILDERS))
        if overlap:
            raise SystemExit(f"legacy 与 RA2 单位重名，拒绝覆盖：{overlap}")
        registry.update(LEGACY_BUILDERS)
    return registry


def _meta_of(unit, dirs, cell, *, legacy=False):
    """sprite meta.json 内容（anims 与 GLB clip extras 同源，均走 model.anim_extras）。"""
    anims = {name: anim_extras(unit, name, spec)
             for name, spec in unit.animations.items() if spec}
    return {
        "name": unit.name,
        **{k: v for k, v in unit.meta.items()},
        "rtsCompliant": not legacy,
        "sprite": {"dirs": dirs, "cell": cell,
                   "yaw0": "front(+x)", "yawStep": 360.0 / dirs,
                   "pivot": [0.5, 1.0]},
        "anims": anims,
    }


def _emit(name, unit, opt: Options, out_root: Path):
    """单个单位：GLB → 方向 sprite → 拼板 → meta → 可选动画序列图。"""
    glb_dir = out_root / "glb"
    spr_dir = out_root / "sprites"
    glb_dir.mkdir(parents=True, exist_ok=True)
    spr_dir.mkdir(parents=True, exist_ok=True)

    # 1) GLB
    glb = build_glb(unit)
    n_anims = sum(1 for a in unit.animations.values() if a)
    verify_glb(glb, expect_anims=n_anims)
    p = glb_dir / f"{name}.glb"
    p.write_bytes(glb)
    log.info("[GLB] %s  %s B  动画: %s", p.relative_to(out_root), f"{len(glb):,}",
             list(unit.animations))

    # 2) 方向 sprite（零填充命名；先清旧命名残留，避免 --dirs 变化后留下脏文件）
    udir = spr_dir / name
    udir.mkdir(exist_ok=True)
    for old in udir.glob("dir_*.png"):
        old.unlink()
    tiles = render_dirs(unit, dirs=opt.dirs, cell=512, jobs=opt.jobs)
    width = len(str(opt.dirs - 1))
    for k, tile in enumerate(tiles):
        tile.save(udir / f"dir_{k:0{width}d}.png")   # RGBA 透明底
    # 拼板直接复用已渲染的 tile（render_sheet 会再渲染一遍，是 2× 白给开销）
    sheet = sheet_of(tiles, cols=4 if opt.dirs <= 8 else 8)
    sheet.save(spr_dir / f"{name}_sheet.png")
    meta = _meta_of(unit, opt.dirs, 512, legacy=name in LEGACY_BUILDERS)
    (udir / "meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    log.info("[SPR] %s: %d 方向 + sheet + meta 完成", name, opt.dirs)

    # 3) 每段动画的序列帧（共用视窗，位移可见）
    if opt.with_anim:
        anim_dir = out_root / "anim"
        anim_dir.mkdir(parents=True, exist_ok=True)
        action = [a for a, spec in unit.animations.items() if a != "Idle" and spec] or ["Idle"]
        for anim in action:
            strip = anim_strip(unit, anim, frames=6, yaw_deg=45.0, cell=384, jobs=opt.jobs)
            strip.save(anim_dir / f"{name}_{anim}.png")
            log.info("[ANIM] %s/%s: 6 帧", name, anim)


def main(argv=None) -> int:
    opt = _parse_args(sys.argv[1:] if argv is None else argv)
    logging.basicConfig(level=logging.DEBUG if opt.verbose else logging.INFO,
                        format="%(message)s")
    registry = _registry(opt.legacy)
    names = opt.names or sorted(registry)
    out = Path(opt.out) if opt.out else OUT
    ok = fail = 0
    for name in names:
        if name not in registry:
            log.error("[??] %s: 未注册（--legacy 才会加入写实单位）", name)
            fail += 1
            continue
        is_legacy = name in LEGACY_BUILDERS
        out_root = (out / "legacy") if is_legacy else out
        try:
            unit = registry[name]()
            if is_legacy:
                log.warning("[LEGACY] %s: 非 RTS 合规（保留写实动作名，输出到 legacy/ 子目录）", name)
            _emit(name, unit, opt, out_root)
            ok += 1
        except Exception:      # 单单位失败不应中断整批；默认打印 traceback 便于 CI 定位
            log.exception("[FAIL] %s", name)
            fail += 1

    log.info("完成：ok=%d fail=%d，%d 个单位 × %d 方向 → %s", ok, fail, len(names), opt.dirs, out)
    return 1 if fail else 0


if __name__ == "__main__":
    raise SystemExit(main())
