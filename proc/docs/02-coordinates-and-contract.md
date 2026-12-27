# 02 · 坐标、命名与引擎契约

本篇是**唯一权威**的约定说明。所有数字与命名都从代码里核对得出（引用一律用 `文件:符号名`，不写行号——行号会漂移）；改代码前先确认没有违反本篇。**契约本身由 `proc/rts.py` 实现**，RA2 的 59 个单位全部经过 `rts.finalize()` 出口，不是靠人工约定。

---

## 1. 坐标系

```
        +y  (上，屏幕上)
         │
         │
         │        +x  (模型前方 = yaw 0 = dir_0)
         └────────────
        /
       /
     +z  (模型左侧；面向 +x 时左手边)
```

| 量 | 约定 | 代码位置 |
|---|---|---|
| 上轴 | `+y`，与 glTF 一致，**无需轴变换** | `model.py` 模块文档 |
| 前向 | `+x`（模型朝向、炮口、车头、机头、狗头都指向 +x） | `__init__.py`、`render.py:render_dirs` |
| 左右 | `+z` = 模型**左侧**；`wheel_l*` 在 `+z`，`wheel_r*` 在 `-z` | `__init__.py`、`ra2_units.py:_tracked_hull` |
| 长度单位 | 1 单位 = 1 格 ≈ 1 米；GLB 直接以米导出，**不做缩放** | `README` 术语 |
| 角色 | 无。所有节点都是普通 `Node`，只有引擎侧解释器赋予语义 | — |

**车的"左"是驾驶员视角**：面向 +x 时，左手边是 +z。所以 `wheel_l0` 的 z 为正、`wheel_r0` 的 z 为负（`ra2_units.py:_wheel_row(root, "l", xs, half_z)` / `"r", -half_z`）。写反了不会报错，但会让 sprite 与引擎的左右悬挂/履带音效对不上。

## 2. 朝向与 yaw

### 2.1 生成器定义的映射（唯一需要记住的）

```
dir_k  ⇔  yaw = k · 360/dirs
渲染时顶点做 R_y(yaw)（右手系绕 +y 正向）：「数学式」
    x' = x·cos + z·sin
    y' = y
    z' = -x·sin + z·cos
```

`render._collect_from_parts()` 里的 `yaw_v()` 就是这个式子。`render_dirs(unit, dirs)` 返回 `[_draw(_collect_from_parts(parts, k*step), lock) for k in range(dirs)]`，`step = 360/dirs`，且所有方向共用同一个 `lock`。

**不要在文档层面纠结"顺/逆时针"**：`__init__.py` 的注释写作"yaw 增大 = 俯视顺时针"，那是文字表述；真正有约束力的是上面这条 `dir_k ↔ R_y(k·360/dirs)` 的映射。引擎侧只要按此映射取图即正确；若引擎的 yaw 增向相反，做法是**在引擎里取 `(dirs-k) % dirs`**，而不是改生成器（否则已导出的 GLB 与 sprite 会互相矛盾）。

### 2.2 方向密度同源（关键特性）

方向数只接受 **2 的幂：4 / 8 / 16 / 32 / 64**（`render.DIR_CHOICES`，`render.validate_dirs` 拒绝其它值，CLI `--dirs` 也用同一集合）。高档位取偶数下标 = 下一档：

```
dirs=64:  步长 5.625°   dir_00 (0°)  dir_01 (5.625°)  ...  dir_63 (354.375°)
dirs=32:  步长 11.25°   dir_00 (0°)  dir_01 (11.25°)  ...  dir_31 (348.75°)
dirs=16:  步长 22.5°    dir_00 (0°)  dir_01 (22.5°)   ...  dir_15 (337.5°)
dirs=8 :  步长 45°      dir_0  (0°)  dir_1  (45°)     ...  dir_7  (315°)
dirs=4 :  步长 90°      dir_0  (0°)  dir_1  (90°)      ...  dir_3  (270°)
```

因此 `--dirs 64` 一套文件即可同时服务 32/16/8/4 四种密度；`main.py` 用零填充命名（`width = len(str(dirs-1))` → 64/32/16 向为 `dir_00`…，8/4 向为 `dir_0`…`dir_7`）。**`dir_*` 命名宽度随 dirs 变化**，切换密度重跑时 `main.py` 会先删旧 `dir_*.png` 再写新文件（`for old in udir.glob("dir_*.png"): old.unlink()`），不会残留混合宽度的文件。

### 2.3 sprite 锚点

`meta.json` 里 `"pivot": [0.5, 1.0]` —— 水平居中、垂直底部（脚/车轮触地线）。渲染器保证这一点：

```python
# render._lock_of(all_faces, cell, pad)：由"全部方向的并集"求一次
span  = max(max_x - min_x, max_y - min_y) or 1.0     # 退化时不除零
scale = cell * SS * (1 - 2 * pad) / span
ox    = cell * SS / 2 - (min_x + max_x) / 2 * scale  # 水平居中
oy    = cell * SS * (1 - pad) - max_y * scale        # 最高点下方留 pad
```

屏幕 y 轴（PIL）向下增长，`_project` 返回的 `v·EY` 中 `EY.y ≈ -0.7107 < 0`，所以**世界 y 越大 → 屏幕 y 越小 → 画得越高**。底部留白 = `pad`（`render_dirs` 默认 `pad=0.06` → 6% cell）。

---

## 3. 节点命名契约

节点名被四类消费者依赖：**引擎（语义）**、**`glb._bake_parts`（可动性判定）**、**`rts.infer_unit_type`（类型推断）**、**`rts.fire_auto`（自动 Fire）**。改名必须同步本篇。

### 3.1 RTS 语义名（引擎会读）

| 名字 | 语义 | 生成者 | 备注 |
|---|---|---|---|
| `turret` | 炮塔（引擎索敌转塔只转它） | `ra2_units._turret_node()` | 每单位最多 1 个；`rts.fire_auto` 检测 `"turret" in names` |
| `barrel` | 主炮管（后坐动画、仰角） | `ra2_units._barrel()` / 手写 | 双管用 `barrel1` / `barrel-1`（apocalypse）；`fire_auto` 认 `barrel*` 前缀 |
| `wheel_l0`…`wheel_l6` | 左负重轮 | `_wheel_row(root,"l",xs,z)` | 名字里的数字即索引，`build_ra2.check_rts` 专门拦旧命名 `wl0`/`wr0` |
| `wheel_r0`…`wheel_r6` | 右负重轮 | `_wheel_row(root,"r",...)` | — |
| `wheel_idler_l/r` | 诱导轮（前） | `_tracked_hull()` | 前缀 `wheel_idler` 是 **tracked 判定关键词** |
| `wheel_sprocket_l/r` | 主动轮（后） | `_tracked_hull()` | — |
| `leg_l` / `leg_r` | 步兵双腿 | `_simple_infantry()`、`build_gi_soldier` 用 `thigh_l` | `leg_l` 是 **infantry 判定关键词** |
| `arm_l` / `arm_r` | 步兵双臂（持枪后坐） | `_simple_infantry()` | `fire_auto` 检测 `"arm_r" in names` |
| `leg_fl/fr/bl/br` | 狗四腿（对角步态） | `_dog()`、`build_attack_dog` | `leg_fl` 是 **dog 判定关键词** |
| `rotor` | 直升机旋翼 | `ra2_units.build_ra2_allies_nighthawk` | `"rotor" in names` 是 **air 判定关键词** |
| `rail` | V3 发射轨 | `build_ra2_soviet_v3_launcher` | `fire_auto` 检测 |
| `drill` | 武装采矿车钻头 | `build_ra2_soviet_war_miner` | `fire_auto` 检测 |
| `scoop` / `crane` / `arm` | 采矿铲 / 吊臂 / 起重臂 | chrono_miner / repair_vehicle / mcv | 仅 Idle 摆动，引擎不读 |
| `antenna` | 天线（Idle 抖动） | 多个坦克 | — |

### 3.2 根节点名（**不是固定值**，但影响基类动画通道）

59 个 RA2 单位的根节点名共 5 种（当前实测）：`hull`（19 个：坦克/卡车/履带车）、`base`（11 个：建筑）、`root`（7 个：飞机/舰船）、`body`（7 个：狗/飞艇/潜艇/恐怖机器人）、以及单位名本身（15 个步兵，`_simple_infantry` 用 `Node(name)`）。

后果：**Idle 的"整体呼吸"通道必须写 `{根节点名: {...}}`**。`_turret_idle(bob_node="hull")` 的默认值是 `"hull"`，建筑必须显式传 `"base"`，舰船传 `"root"`：

```python
"Idle": _turret_idle("base")       # 建筑（patriot / sentry_gun / flak_cannon）
"Idle": _turret_idle("hull")       # 坦克
"Idle": _turret_idle("root")       # 舰船（sea_scorpion）
```

写错节点名的后果分两条路径：

1. **构建期**（`rts.finalize` 出口）：`finalize` 会遍历每个 clip 的每个节点名，引用不存在的节点直接 `raise ContractError`。所以走正常出口的单位**不会**静默导出错误 channel——这是重构后的关键改进。
2. **渲染期**（只想看 sprite、绕过 builder 直接 `render_unit`）：`model.sample_anim` 只遍历存在的节点，spec 里多余的名字静默无效，看起来"没呼吸"。排查时先确认单位是不是从 `finalize(...)` 出来的。

`glb.build_glb` 里还有一道 `_require(node_name in index_of, ...)`，即使有人手工拼 `Unit` 也拦得住。

### 3.3 命名唯一性（硬约束）

```python
# glb._check_unique_names(names, unit_name) —— build_glb 开头调用
_require(not dupes, f"{unit_name}: 节点名重复 {dupes[:5]}（动画会绑错节点）")
```

**同单位内节点名必须全局唯一**。重名会让 `index_of` 里后者覆盖前者，动画 channel 打到错误节点、`unit.find()` 返回第一个匹配、`_bake_parts` 的 `parent` 映射错绑。`_wheel_row` 用 `wheel_{side}{i}`、`_dog` 用 `leg_{side}`（`fl/fr/bl/br`）都是为此设计。`build_ra2.check_rts`、`tests/test_assets.py:test_node_names_unique`、`tests/test_glb.py:test_duplicate_node_names_rejected` 三重把关。

### 3.4 通行命名模板

```python
# 车辆
Node("hull")                                   # 根
  ├ Node("turret")                             # 引擎可转
  │   ├ Node("barrel")                         # 后坐
  │   └ Node("antenna")
  ├ Node("wheel_l0") … Node("wheel_l6")
  ├ Node("wheel_r0") … Node("wheel_r6")
  ├ Node("wheel_idler_l") / wheel_sprocket_l / …_r
  └ Node("rail") / "drill" / "scoop" / "crane" # 玩具件

# 人形（详细版 build_gi_soldier）
Node("torso")
  ├ Node("head") ├ Node("gun")
  ├ Node("arm_l") → Node("forearm_l")
  ├ Node("arm_r") → Node("forearm_r")
  └ Node("thigh_l") → Node("shin_l") / Node("thigh_r") → Node("shin_r")

# 人形（简化版 _simple_infantry，15 个单位）
Node(<unit_name>)
  ├ Node("leg_l") / "leg_r" / "arm_l" / "arm_r"

# 狗
Node("body") ├ Node("leg_fl"/"fr"/"bl"/"br") （详细版另有 neck/head/tail/shin_rl/rr）

# 建筑
Node("base") ├ Node("turret")（可选）
```

---

## 4. 动画契约

### 4.1 三轨固定

| clip | 何时有 | loop | 用途 |
|---|---|---|---|
| `Idle` | 几乎都有（部分建筑是空 spec → **不导出**） | `true` | 待机呼吸/炮管微动/天线抖动 |
| `Walk` | 所有可移动单位（建模时可写 `Move`，`finalize` 自动改名） | `true` | 移动循环（含轮子/腿/履带） |
| `Fire` | 全部（缺失时 `rts.fire_auto(root)` 自动补） | `false` | 开火后坐 |

`rts.finalize` 的保证（`proc/rts.py:finalize`）：

```python
a = {k: dict(v) for k, v in anims.items()}
if "Move" in a:
    a["Walk"] = a.pop("Move")                        # 兼容 Move 命名
a.setdefault("Walk", {})                             # 建筑补空
a.setdefault("Fire", fire_auto(root))                # 缺 Fire 自动生成
if a["Walk"]:
    a["Walk"] = normalize_walk(a["Walk"])            # 统一 0.7 s/循环
    if abs(anim_duration(a["Walk"]) - WALK_DURATION) > 1e-9:
        raise ContractError(f"{name}: Walk 归一化失败")   # 归一化自身的不变式
meta = infer_meta(name, root, a, unit_type=unit_type, speed=speed, cycle=cycle)
for anim, spec in a.items():                         # 通道引用校验
    for node_name in spec:
        if node_name not in node_names:
            raise ContractError(f"{name}: 动画 {anim} 引用了不存在的节点 {node_name!r}")
return Unit(name, root, a, meta=meta)
```

**空 spec 不导出 clip**：`glb.build_glb` 里 `if not spec: continue`，因为"空 channels/samplers"会触发部分 glTF loader 的告警。所以实际产物里会出现（59 个 RA2 单位实测）：

- `Idle/Walk/Fire` ×46 —— 正常可动单位；
- `Idle/Fire` ×6 —— 建筑（`Idle` 非空如 `{"base": {"ry": [...]}}`，`Walk` 空）；
- `Fire` ×5 —— 纯静态建筑/墙/地雷（`Idle={}` 且 `Walk={}`）；
- `Walk/Fire` ×2 —— 只有移动姿态、没有 Idle spec 的单位；
- legacy 单位各自命名（`Idle/Move`、`Idle/Run`、`Idle/Bomb`、`Idle/Launch/Land`、`Idle/Walk`、`Idle/Fire`）。

`build_ra2.check_rts` 检查的是 `set(unit.animations)` 包含三轨（**即使 spec 为空**），与"导出 clip 数"是两件事：`main.py` 和 `build_ra2.py` 都用 `n_anims = sum(1 for a in unit.animations.values() if a)` 作为 `verify_glb(expect_anims=)` 的期望值。

### 4.2 通道语义（`Unit.animations` 的结构）

```python
animations = {
  "<clip>": {
    "<node_name>": {
      "rx"|"ry"|"rz": [(t, 度), ...],
      "tx"|"ty"|"tz": [(t, 格), ...],
      "s":  [(t, 缩放倍率), ...],          # 均匀缩放
      "sx"|"sy"|"sz": [(t, 倍率), ...],    # 单轴
    }
  }
}
```

规则（`model.sample_anim` / `glb.build_glb`）：

1. 时间 `t` 从 0 起，单位秒；**不要求严格升序输入**（导出时取并集排序），但每通道的末帧时间决定整段时长（`anim_duration` = 所有通道末帧时间最大值）。
2. 缺省属性 = 用节点自身基础 TRS 补（`pos/rot/scale`），即"覆盖式"动画。
3. 插值是**标量线性**（`_lerp_keys`），两端 clamp。旋转是"欧拉角线性插值后再转四元数"，**不是 slerp**：跨越 ±180° 会走最短数值路径而非最短角路径，因此不要打 `170° → -170°` 这种键，改写成 `170° → 190°`。
4. 同一节点的 `rx/ry/rz` 在 GLB 侧合成**一条** quaternion channel（时间轴取三轴并集）；同理 `tx/ty/tz` → 一条 translation，`s*` → 一条 scale。
5. 循环动画的首末帧值应相等（如 `[(0,0), (0.35,-180), (0.7,-360)]` 车轮滚动 —— 首末相差 360°，视觉上闭合）。

### 4.3 轮子滚动方向（反复出错的地方）

前进（+x）时车轮绕 **-z** 转：`rz: 0 → -360`，即 `[(0,0), (0.175,-90), (0.35,-180), (0.525,-270), (0.7,-360)]`。`ra2_units._spin_anim(names, cycles=1, dur=0.7)` 直接生成 `{n: {"rz": [(0,0), (dur, -360*cycles)]}}`。写成正角度 → 车轮倒转，在低向 sprite 里几乎看不出，但在 GLB 播放时非常明显。

### 4.4 Idle 不驱动 turret（硬规则）

`ra2_units._turret_idle(bob_node, extra=None)` 只做车体呼吸 + 可选额外件，**绝不写 `turret`**：

```python
def _turret_idle(bob_node="hull", extra=None):
    d = {bob_node: {"ty": [(0, 0), (1.8, 0.012), (3.6, 0)]}}
    if extra: d.update(extra)
    return d
```

理由：炮塔朝向由引擎索敌/玩家指令全权控制，Idle 摇塔会与操作打架（视觉上"抢方向盘"）。`Fire` 里的 `turret` 只做一次 2.5° 的短促震动并归零，是允许的（不影响朝向终值）。

---

## 5. 元数据契约（GLB extras / meta.json / 引擎）

### 5.1 字段表

| 字段 | 类型 | 出现位置 | 来源 / 说明 |
|---|---|---|---|
| `unitType` | string ∈ `rts.UNIT_TYPES`（infantry, dog, tracked, wheeled, air, sea, building） | GLB `root.extras.unitType`、`meta.json` 顶层 | `rts.infer_unit_type` 从节点名推断，或 `finalize(unit_type=...)` 显式覆盖 |
| `speed` | number 格/秒 | 同上 | `rts.SPEED_BY_TYPE[type]`（可被 `finalize(speed=...)` 覆盖） |
| `walkCycleDistance` | number 格 | 同上（仅 infantry/dog/tracked/wheeled 且 `Walk` 非空） | `rts.CYCLE_DISTANCE_BY_TYPE[type]`（可被 `finalize(cycle=...)` 覆盖） |
| `animations[i].extras.duration` | number 秒 | GLB 与 `meta.json.anims` | `round(anim_duration(spec), 3)` |
| `animations[i].extras.loop` | bool | 同上 | `name in unit.loop_anims`（RA2 默认 `LOOP_ANIM_NAMES = {Idle, Walk, Move}`；legacy 用 `LEGACY_LOOP_ANIMS`） |
| `animations[i].extras.cycleDistance` | number 格 | 同上，仅 Walk 且 meta 有值 | 与 `walkCycleDistance` 同值 |
| `rtsCompliant` | bool | **仅 `meta.json`** | RA2 为 `true`，legacy 为 `false`（`main._meta_of(..., legacy=...)`） |
| `meta.json.sprite.dirs/cell/yaw0/yawStep/pivot` | — | meta.json 专有 | `dirs`、`512`、`"front(+x)"`、`360/dirs`、`[0.5, 1.0]` |
| `meta.json.anims` | object | meta.json 专有 | `{name: {duration, loop[, cycleDistance]}}`，**只含非空 clip**，由 `model.anim_extras` 生成 |

`duration` 保留 3 位小数（`model.anim_extras` 里 `round(anim_duration(spec), 3)`），因此 GLB extras 与 `meta.json.anims` 数值一致；整数秒会序列化成 `4` 而不是 `4.0`（`round(4, 3) == 4`）。

### 5.2 类型推断与显式覆盖（`rts.infer_unit_type`，顺序敏感）

```python
names = {n.name for n in root.walk()}
if "leg_fl" in names:                                    return "dog"
if "leg_l" in names:                                     return "infantry"
if any(n.startswith("wheel_idler") for n in names):      return "tracked"
if any(n.startswith("wheel") for n in names):            return "wheeled"
if "rotor" in names or any(k in name for k in
        ("black_eagle","harrier","mig","kirov","nighthawk")):  return "air"
if any(k in name for k in ("sub","dreadnought","carrier","destroyer","sea_scorpion")):
                                                         return "sea"
return "building"                                        # 兜底
```

**判定顺序不可调换**：`leg_fl` 必须在 `leg_l` 之前（狗优先）；`wheel_idler` 必须在 `wheel` 之前（`_tracked_hull` 同时产出两类轮子）。

推断是**关键词猜**，必然有猜不到的单位，所以 `finalize` 提供了显式逃生口 `unit_type=`：

```python
return finalize("ra2_soviet_squid", root, anims, unit_type="sea")          # 触手不是轮/腿，会被猜成 building
return finalize("ra2_soviet_terror_drone", root, anims, unit_type="air")   # 悬浮机器人同理
```

这两个单位是当前**唯一**的显式覆盖（`tests/test_assets.py:test_known_type_overrides` 钉住）。**新增特例时不要再往上面那张关键词表里塞字符串**，直接传 `unit_type=`，否则关键词表会退化成一堆单位名的特判。

参数表（`rts.SPEED_BY_TYPE` / `rts.CYCLE_DISTANCE_BY_TYPE` / `rts.WALK_DURATION`）：

| unitType | speed（格/秒） | walkCycleDistance（格） | Walk 时长 |
|---|---|---|---|
| infantry | 1.4 | 1.10 | 0.7 s |
| dog | 3.6 | 1.50 | 0.7 s |
| tracked | 3.2 | 1.26 | 0.7 s |
| wheeled | 3.8 | 1.88 | 0.7 s |
| air | 9.0 | —（无 Walk 位移） | 0.7 s |
| sea | 2.6 | — | 0.7 s |
| building | 0.0 | — | 无 |

> air/sea 的 Walk clip 存在（也被归一到 0.7 s）但 `walkCycleDistance` 不写（`CYCLE_DISTANCE_BY_TYPE` 无这两个键），因此引擎侧不能按位移缩放这两个类型，只能按固定速率 1.0 播放。

### 5.3 引擎侧播放速率换算

```
rate = speed / (cycleDistance / duration)
```

因为 `rts.normalize_walk` 已把 Walk 全通道归一到 0.7 s，所以 `duration = 0.7` 恒成立，上式退化为：

| type | 计算 | rate |
|---|---|---|
| tracked | 3.2 / (1.26/0.7) = 3.2/1.8 | **1.778** |
| wheeled | 3.8 / (1.88/0.7) = 3.8/2.686 | **1.415** |
| infantry | 1.4 / (1.10/0.7) = 1.4/1.571 | **0.891** |
| dog | 3.6 / (1.50/0.7) = 3.6/2.143 | **1.680** |
| air / sea / building | 无 cycleDistance → 用 1.0 | 1.0 |

反推：`cycleDistance = speed × duration / rate`。若改 `speed` 而不改 `cycleDistance`，必须同步重跑以保持"不打滑"。

**为什么必须 0.7 s 归一**：不同单位原本的 Walk 关键帧时长各异（卡车 0.36 s、人 0.36 s、狗 0.28 s）。归一前引擎按同一 rate 播放会出现"快的走得太快、慢的踩空"；归一后 rate 只由 `speed/cycleDistance` 决定，物理量纲一致。`normalize_walk` 是对**全通道等比缩放**（相位关系不变），不是裁剪或补帧。

### 5.4 sprite 侧读取示例（引擎伪码）

```c
dirIdx = ((int)floor(yaw / (2*PI) * meta.sprite.dirs + 0.5)) % meta.sprite.dirs;
frame  = load(meta.name, dirIdx);
rate   = meta.speed / (meta.anims.Walk.cycleDistance / meta.anims.Walk.duration);
walkT  = fmod(walkAccum * rate, 1.0f);       // 若用序列帧
// 锚点：[0.5,1.0] → 绘制时 (x - w/2, y - h)
// 先判 meta.rtsCompliant：false 的 legacy 资产不要套三轨播放速率
```

---

## 6. sprite 目录契约

```
sprites/<unit>/
  dir_00.png … dir_NN.png     # RGBA，512×512；NN 宽度 = len(str(dirs-1))
  meta.json
sprites/<unit>_sheet.png      # 拼板：≤8 向 4 列；16/32/64 向 8 列；gap=8
```

- **透明底**：`Image.new("RGBA", ..., (0,0,0,0))`；RTS 引擎必须按 alpha 混合，不要做颜色键控。
- **RGB 已 bleed**：透明像素的 RGB 被邻近不透明色填充，因此即使引擎忽略 alpha 做线性过滤，边缘也不会发黑（原理见 06 篇 §5）。`render._bleed_rgb` 只处理"已填色像素的邻接前沿"，12 次迭代，结果与旧的全图扩散逐位一致。
- **不允许半透明内部**：所有面 alpha=255，抗锯齿只在轮廓出现（alpha 由 LANCZOS 对 3× 掩码降采样得到）。
- `meta.json` 由 `main._meta_of(unit, dirs, cell)` 生成，`json.dumps(..., ensure_ascii=False, indent=2)` —— 中文注释类字段若新增需保持 `ensure_ascii=False`。
- 方向数只能是 `4/8/16/32/64`；`render.render_dirs` 对不合法的 dirs 直接 `raise RenderError`（不是 assert），`main._dirs_value` 把它转成 `SystemExit` 消息。

示例（`ra2_allies_grizzly`，8 向示意；当前工作区实际产物为 32 向，结构相同）：

```json
{
  "name": "ra2_allies_grizzly",
  "unitType": "tracked",
  "speed": 3.2,
  "walkCycleDistance": 1.26,
  "rtsCompliant": true,
  "sprite": { "dirs": 8, "cell": 512, "yaw0": "front(+x)", "yawStep": 45.0, "pivot": [0.5, 1.0] },
  "anims": {
    "Idle": { "duration": 4,    "loop": true },
    "Walk": { "duration": 0.7,  "loop": true, "cycleDistance": 1.26 },
    "Fire": { "duration": 0.3,  "loop": false }
  }
}
```

### 6.1 legacy 边界（写实单位不套契约）

6 个 legacy 单位（`units.BUILDERS`：`grizzly_tank` / `attack_dog` / `gi_soldier` / `intruder` / `howitzer` / `carrier`）是早期写实比例模型，**不走 `rts.finalize`**，出口是 `units._legacy_unit(name, root, anims)`：

| 维度 | RA2（59） | legacy（6） |
|---|---|---|
| 出口 | `rts.finalize(...)` → meta + 三轨 | `units._legacy_unit(name, root, anims)` → `Unit(name, root, anims, loop_anims=LEGACY_LOOP_ANIMS)`，**meta 为空** |
| 动作名 | `Idle/Walk/Fire` | `Move` / `Run` / `Bomb` / `Launch` / `Land` 等 |
| Walk 归一 | 强制 0.7 s | 不归一 |
| 输出目录 | `generated/` | `generated/legacy/`（glb/sprites/anim 都在下面） |
| `meta.json.rtsCompliant` | `true` | `false` |
| `meta.json` 的 `unitType/speed` | 有 | **没有**（`unit.meta` 是空 dict） |
| GLB `root.extras` | `unit.meta` | `{}` |
| clip `loop` 集合 | `model.LOOP_ANIM_NAMES = {Idle, Walk, Move}` | `units.LEGACY_LOOP_ANIMS = {Idle, Walk, Move, Run}` |

**loop 集合怎么传播（已统一，不再有双份契约）**：

```python
# model.Unit.__init__
self.loop_anims = frozenset(loop_anims) if loop_anims is not None else LOOP_ANIM_NAMES
# model.anim_extras：loop_names 缺省取 unit.loop_anims
if loop_names is None:
    loop_names = getattr(unit, "loop_anims", None) or LOOP_ANIM_NAMES
extras = {"duration": round(anim_duration(spec), 3), "loop": name in loop_names}
```

`glb.build_glb` 显式传 `loop_names=getattr(unit, "loop_anims", None) or ()`，`main._meta_of` 不传（走 `anim_extras` 的默认分支，同样读 `unit.loop_anims`），两边读的是**同一个 `unit.loop_anims`**，因此 GLB extras 与 `meta.json.anims` 对 RA2 与 legacy 都逐字段一致（`tests/test_pipeline.py:test_sprite_meta_anims_equal_glb_extras` 与 `test_legacy_glb_extras_equal_meta_anims` 钉住）。

legacy 实测 loop 值（`--legacy` 重导出后）：`attack_dog` Idle/Run=true；`carrier` Idle=true、Launch/Land=false；`gi_soldier` Idle/Walk=true；`grizzly_tank` Idle/Move=true；`howitzer` Idle=true、Fire=false；`intruder` Idle=true、Bomb=false。其中 `gi_soldier` 的 `Walk` 是 1.0 s 的写实循环步态，**与 RA2 的 0.7 s 契约无关**，只是同样循环播放——这也是 `LEGACY_LOOP_ANIMS` 含 `Walk` 的原因。

两点务必记住：

1. `--legacy` 时 **RA2 与 legacy 重名会直接 `SystemExit` 拒绝启动**（`main._registry`），不再"后者覆盖前者"。
2. legacy 的 **`unit.meta` 为空**这一点没变：它没有 `unitType/speed/walkCycleDistance`，所以 `walkCycleDistance` 也不会写进 extras，`cycleDistance` 自然不会出现在 legacy 的 clip extras 里（`anim_extras` 要求 `name == "Walk" and cycle`）。消费方先看 `meta.rtsCompliant` 再决定是否套三轨速率公式。
