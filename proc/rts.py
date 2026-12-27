"""RTS 接入契约的唯一实现：三轨动画、Walk 归一、Fire 自动生成、meta 推断。

ra2_units.py 的 59 个 RA2 单位都从这里取契约（`from .rts import finalize`），
避免"同一份规则写两遍、各自演化"。GLB 与 sprite 共用同一份 Unit，因此
这里产出的 meta / animations 天然对两条产物生效。

legacy 6 个单位（units.py）**不套这套契约**：它们保留写实动作名、没有 meta，
出口是 `units._legacy_unit`（只设置 `Unit.loop_anims`）；详见 docs/02 §6.1。

约定（与 docs/02-coordinates-and-contract.md 一致）：
- 动画三轨：Idle / Walk / Fire；Move 自动改名 Walk，空轨不导出 clip；
- Walk 统一归一化到 0.7 s/循环，防止不同单位滑步；
- meta.unitType ∈ UNIT_TYPES，speed / walkCycleDistance 由类型查表；
- 类型推断失败时用 `unit_type=` 显式覆盖（不要再往关键词表里塞字符串）。
"""
from .model import Unit, anim_duration

# 各类型的参考移速（格/秒）
SPEED_BY_TYPE = {"infantry": 1.4, "dog": 3.6, "tracked": 3.2, "wheeled": 3.8,
                 "air": 9.0, "sea": 2.6, "building": 0.0}
# Walk 每循环位移（格），引擎按 speed/(cycleDistance/duration) 缩放播放
CYCLE_DISTANCE_BY_TYPE = {"infantry": 1.10, "dog": 1.50, "tracked": 1.26, "wheeled": 1.88}
UNIT_TYPES = tuple(SPEED_BY_TYPE)

WALK_DURATION = 0.7


class ContractError(ValueError):
    """单位不满足 RTS 接入契约（缺轨、重名、未知类型…）。"""


def normalize_walk(spec, target=WALK_DURATION):
    """把 Walk 全部通道等比缩放到 target 秒/循环（相位关系不变），防滑步。"""
    dur = max((keys[-1][0] for props in spec.values() for keys in props.values()), default=0.0)
    if dur <= 0:
        return spec
    k = target / dur
    return {node: {p: [(t * k, v) for t, v in keys] for p, keys in props.items()}
            for node, props in spec.items()}


def fire_auto(root):
    """按节点名自动生成 Fire：炮管后坐 / 炮塔震动 / 步兵手臂后坐 / 狗扑咬 / 整体震动。"""
    names = [n.name for n in root.walk()]
    fire = {}
    barrels = [n for n in names if n == "barrel" or n.startswith("barrel")]
    for b in barrels:
        fire[b] = {
            "tx": [(0, 0), (0.07, -0.16), (0.28, 0)],
            "rz": [(0, 0), (0.07, 3.0), (0.28, 0)],
        }
    if "turret" in names:
        fire["turret"] = {"ry": [(0, 0), (0.09, 2.5), (0.3, 0)]}
    if "arm_r" in names:                      # 步兵右臂（持枪）后坐
        fire["arm_r"] = {"rx": [(0, 0), (0.08, -14), (0.3, 0)]}
        fire[root.name] = {"ty": [(0, 0), (0.08, -0.015), (0.28, 0)]}
    if "leg_fl" in names:                     # 狗：前扑
        fire["body"] = {"tx": [(0, 0), (0.1, 0.14), (0.32, 0)]}
        for ln in ("leg_fl", "leg_fr"):
            if ln in names:
                fire[ln] = {"rx": [(0, 0), (0.1, -25), (0.3, 0)]}
    if "rail" in names:                       # V3 发射轨抬起
        fire["rail"] = {"rz": [(0, -12), (0.14, -24), (0.4, -12)]}
    if "drill" in names:                      # 武装采矿车钻头加速
        fire["drill"] = {"rx": [(0, 0), (0.25, 360), (0.5, 720)]}
    if not fire:
        fire[root.name] = {
            "rx": [(0, 0), (0.08, 1.5), (0.3, 0)],
            "ty": [(0, 0), (0.1, -0.02), (0.3, 0)],
        }
    return fire


def infer_unit_type(name, root):
    """按节点名推断 unitType；识别不了返回 building（需要时用显式覆盖）。"""
    names = {n.name for n in root.walk()}
    if "leg_fl" in names:
        return "dog"
    if "leg_l" in names:
        return "infantry"
    if any(n.startswith("wheel_idler") for n in names):
        return "tracked"
    if any(n.startswith("wheel") for n in names):
        return "wheeled"
    if "rotor" in names or any(k in name for k in
                               ("black_eagle", "harrier", "mig", "kirov", "nighthawk")):
        return "air"
    if any(k in name for k in ("sub", "dreadnought", "carrier", "destroyer", "sea_scorpion")):
        return "sea"
    return "building"


def infer_meta(name, root, anims, *, unit_type=None, speed=None, cycle=None):
    """生成 RTS 元数据。unit_type/speed/cycle 显式给出时优先于推断/查表。"""
    t = unit_type or infer_unit_type(name, root)
    if t not in SPEED_BY_TYPE:
        raise ContractError(f"{name}: 未知 unitType {t!r}（可选 {UNIT_TYPES}）")
    if speed is None:
        speed = SPEED_BY_TYPE[t]
    meta = {"unitType": t, "speed": speed}
    walk_cycle = cycle if cycle is not None else CYCLE_DISTANCE_BY_TYPE.get(t)
    if anims.get("Walk") and walk_cycle:
        meta["walkCycleDistance"] = walk_cycle
    return meta


def finalize(name, root, anims, *, unit_type=None, speed=None, cycle=None):
    """单一出口：三轨补全 + Walk 归一 + meta 推断/覆盖 + 通道引用校验。

    所有 RA2 单位都必须经过这里，契约不会在个别单位上悄悄漂移。
    unit_type= 是给关键词推断错误时的显式逃生口（例：squid=sea、terror_drone=air）。
    """
    a = {k: dict(v) for k, v in anims.items()}
    if "Move" in a:
        a["Walk"] = a.pop("Move")
    a.setdefault("Walk", {})
    a.setdefault("Fire", fire_auto(root))
    if a["Walk"]:
        a["Walk"] = normalize_walk(a["Walk"])
        if abs(anim_duration(a["Walk"]) - WALK_DURATION) > 1e-9:   # 归一化自身的不变式
            raise ContractError(f"{name}: Walk 归一化失败")
    meta = infer_meta(name, root, a, unit_type=unit_type, speed=speed, cycle=cycle)

    node_names = {n.name for n in root.walk()}
    for anim, spec in a.items():
        for node_name in spec:
            if node_name not in node_names:
                raise ContractError(f"{name}: 动画 {anim} 引用了不存在的节点 {node_name!r}")
    return Unit(name, root, a, meta=meta)
