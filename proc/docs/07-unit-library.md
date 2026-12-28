# 07 · 单位库：照片 → 手拼几何的完整配方

本篇是"照着 `units/` 照片把单位拼出来"的操作手册。`ra2_units.py` 的 1035 行 = **20 个配色常量 + 13 个助手（含 `Hull` 与注册扫描 `_lazy_all`）+ 59 个单位构造函数**，结构固定，照抄骨架即可扩产。`units/` 照片是建模时的**外部输入**，当前仓库/工作区未包含（构建只读代码，不需要照片）。

> 契约部分已收敛到 `proc/rts.py`：`finalize` / `infer_meta` / `infer_unit_type` / `normalize_walk` / `fire_auto` 与 `SPEED_BY_TYPE` / `CYCLE_DISTANCE_BY_TYPE` / `WALK_DURATION` / `ContractError`。本篇只讲"怎么拼"和"拼完怎么过契约"，契约语义以 02 篇为准。

---

## 1. 建模工作流（一个单位 30–90 分钟）

```
① 看照片定基准
   ├─ 轮廓比例：全长/全宽/全高，换算成格（1 格 ≈ 1 米）
   │    坦克 ≈ 3.1×1.5×1.3；步兵 ≈ 1.8 高；航母 ≈ 9×2.3；狗 ≈ 0.9×0.25
   ├─ 部件清单：从大到小数清楚（车体/炮塔/炮管/轮×14/天线/储物箱）
   └─ 配色：主体色 / 暗部色 / 强调色 / 玻璃 / 金属（≤ 5 种，见 §2 常量表）

② 定节点树（命名先定，见 02 篇 §3）
   根节点名（hull/base/root/body/单位名）→ 引擎要转的（turret/barrel）→ 要动的（轮/腿/臂）

③ 逐部件拼几何
   车体级用 frustum；斜面用 wedge；圆件用 cylinder；有机体用 loft/uv_sphere；
   薄片用 prism（凸！）；扭曲盒用 hexa；单侧件用 mirrored_z

④ 写动画
   Idle（不许动 turret）→ Walk/Move（轮 -z 转 / 腿反相）→ Fire（靠 rts.fire_auto 自动补）

⑤ 出口 finalize → 门禁 build_ra2 → 对称审计 check_symmetry → 出图验收（--anim）
```

**尺寸换算表**（从代码里的真实数值反推，可直接当标尺）：

| 对象 | 典型尺寸（格） | 例子 |
|---|---|---|
| 主战坦克车体 | 3.1 × 1.5 × 0.44 | `_tracked_hull(3.1, 1.5, 0.44)` |
| 坦克炮塔 | 1.5 × 1.3 × 0.5 | `_turret_node(hull.root, (0.05, hull.deck_y + 0.02, 0), (1.5,1.3), 0.5)` |
| 炮管 | 长 1.9，半径 0.055 | `_barrel(t, 1.9, 0.055)` |
| 负重轮 | 半径 0.2，厚 0.3 | `_wheel_row(..., r=0.2, thick=0.3)` |
| 卡车/轮式 | 2.9 × 1.5 × 0.7 车厢 | `build_ra2_allies_truck` |
| IFV 轮 | 半径 0.28，厚 0.22 | `r=0.28, thick=0.22` |
| 步兵 | 高 1.8（头顶 1.67 + 盔） | `_simple_infantry`：头 y=1.52 r=0.155 |
| 狗 | 身长 0.96，肩高 0.84 | `_dog`：body scale (0.48,0.215,0.20) |
| 战斗机 | 机长 2.2，翼展 2.9 | `build_ra2_soviet_mig` |
| 基洛夫飞艇 | 长 3.6，直径 1.3 | `_loft([...], 14)` |
| 巡洋舰/驱逐舰 | 长 4.3，宽 1.7 | `build_ra2_allies_destroyer` |
| 航母（legacy） | 长 10.2，甲板宽 3.0 | `build_carrier` |
| 防御建筑 | 底座 1.2–1.8 | `frustum((1.25,1.25),(0.95,0.95),0.55)` |

---

## 2. 配色常量（`ra2_units.py` 顶部）

| 常量 | 十六进制 | RGB | 用途 |
|---|---|---|---|
| `A_BODY` | `5B6B52` | 91,107,82 | 盟军车体橄榄 |
| `A_DARK` | `3A4234` | 58,66,52 | 盟军暗部（舱盖、格栅、底座） |
| `A_ACC` | `6E7B8C` | 110,123,140 | 盟军蓝灰装甲（炮架、上层建筑） |
| `A_BLUE` | `3A6E8C` | 58,110,140 | 盟军蓝装饰（棱镜底座） |
| `S_BODY` | `6B5344` | 107,83,68 | 苏军车体棕褐 |
| `S_DARK` | `4A3A30` | 74,58,48 | 苏军暗部 |
| `S_RED` | `8C3A3A` | 140,58,58 | 苏军红（飞艇、章鱼、标志） |
| `S_ACC` | `7A6A5A` | 122,106,90 | 苏军浅褐装甲 |
| `STEEL` | `8E97A1` | 142,151,161 | 金属（辐条、桅杆、晶体杆） |
| `GUN` | `3A4048` | 58,64,72 | 枪炮（深蓝灰） |
| `TIRE` | `2A2A30` | 42,42,48 | 轮胎 |
| `RUBBER` | `1F1F23` | 31,31,35 | 履带/胶靴 |
| `GLASS` | `1E2630` | 30,38,48 | 玻璃/瞄准镜（常配 `shiny=True`） |
| `YELLOW` | `C8A020` | 200,160,32 | 工程车/警戒 |
| `ORANGE` | `B86A20` | 184,106,32 | 工程师制服 |
| `SKIN` | `D0A080` | 208,160,128 | 皮肤 |
| `WHITE` | `E8E8E0` | 232,232,224 | 棱镜坦克车体/白线 |
| `CRYSTAL` | `6AC0E8` | 106,192,232 | 光棱晶体（**必配 shiny**） |
| `GREEN` | `4A7A3A` | 74,122,58 | 盟军步兵服/卡车 |
| `OLIVE` | `4B5340` | 75,83,64 | 备选橄榄 |

规则：**整体 ≤ 5 色**。一个单位通常 = 主体色 + 暗部色 + 1 强调色 + `GUN` + `GLASS`。`shiny=True` 只给金属/玻璃/晶体（GLB 用 metallic 0.55，sprite 加高光）；给了哑光涂装高光会脏。

---

## 3. 助手函数（`ra2_units.py`）

| 函数 | 作用 | 关键行为 |
|---|---|---|
| `_linspace(a, b, n)` | 均分点（轮距） | `n<=1` 时返回中点 |
| `_loft(sections, segments=12)` | 薄封装 `geom.loft` | 输入 `[(x, half_y, half_z)]` |
| `_spin_anim(names, cycles=1, dur=0.7)` | 轮子滚动 | `{n: {"rz": [(0,0),(dur,-360*cycles)]}}` |
| `_turret_idle(bob_node="hull", extra=None)` | 标准 Idle | 根节点 `ty` 呼吸；**不动 turret** |
| `Hull`（dataclass） | `_tracked_hull` 的返回值 | `root / wheels / deck_y / half_z / skirt_z`（基准面） |
| `_tracked_hull(...)` | 履带底盘 | 车体 + 履带 + 18 个轮 + 侧裙，返回 `Hull` |
| `_turret_node(root, pos, ...)` | 炮塔节点 | `pos` **必填**（调用方用 `hull.deck_y + 0.0x`） |
| `_barrel(parent, ...)` | 炮管节点 | 固定名 `barrel`，三件套圆柱 |
| `_wheel_row(root, side, xs, z, ...)` | 一排轮子 | 返回 `wheel_{side}{i}` 名字列表 |
| `_tracks(root, half_z, length)` | 上下履带段 + 前后包边 | y 取 `_TRACK_*` 基准 |
| `_wing_pair(root, points, t, color)` | 水平翼面成对 | prism → rot x=90° → `mirrored_z` |
| `_simple_infantry(name, colors, ...)` | 简化步兵 | 内部已 `finalize`，返回 `Unit` |
| `_dog(name, coat)` | 简化狗 | 内部已 `finalize`，返回 `Unit` |

**契约函数在 `rts.py`，不在 `ra2_units.py`**（`ra2_units.py` 只 `from .rts import finalize`，契约助手已全部收归契约层）：

| 函数 | 作用 | 关键行为 |
|---|---|---|
| `rts.fire_auto(root)` | 自动 Fire | 按节点名派生，见 §3.1 |
| `rts.normalize_walk(spec, target=WALK_DURATION)` | Walk 时间归一 | 全通道 `t *= 0.7/dur`，值不变，见 §3.2 |
| `rts.infer_unit_type(name, root)` | 推断 unitType | 顺序敏感的节点名判定（02 篇 §5.2） |
| `rts.infer_meta(name, root, anims, *, unit_type=None, speed=None, cycle=None)` | 推断 meta | 显式参数优先于推断/查表 |
| `rts.finalize(name, root, anims, *, unit_type=None, speed=None, cycle=None)` | 唯一出口 | Move→Walk、补空 Walk、补 Fire、归一 Walk、填 meta、校验通道引用 |

### 3.1 `rts.fire_auto(root)` 的全部规则（按检查顺序）

```python
names = [n.name for n in root.walk()]
barrels = [n for n in names if n == "barrel" or n.startswith("barrel")]   # barrel / barrel1 / barrel-1
for b in barrels:      fire[b] = {"tx": [(0,0),(0.07,-0.16),(0.28,0)], "rz": [(0,0),(0.07,3.0),(0.28,0)]}
if "turret" in names:  fire["turret"] = {"ry": [(0,0),(0.09,2.5),(0.3,0)]}
if "arm_r" in names:   fire["arm_r"] = {"rx": [(0,0),(0.08,-14),(0.3,0)]}; fire[root.name] = {"ty": [(0,0),(0.08,-0.015),(0.28,0)]}
if "leg_fl" in names:  fire["body"] = {"tx": [(0,0),(0.1,0.14),(0.32,0)]}; fire[leg_fl/leg_fr] = {"rx": [(0,0),(0.1,-25),(0.3,0)]}
if "rail" in names:    fire["rail"] = {"rz": [(0,-12),(0.14,-24),(0.4,-12)]}
if "drill" in names:   fire["drill"] = {"rx": [(0,0),(0.25,360),(0.5,720)]}
if not fire:           fire[root.name] = {"rx": [(0,0),(0.08,1.5),(0.3,0)], "ty": [(0,0),(0.1,-0.02),(0.3,0)]}
```

设计含义：**开火表现按"该单位有什么部件"自动派生**，不需要每个单位手写 Fire。注意这里写的是 `root`（传入的根节点）而非固定名，所以建筑/飞机/狗都适配。

### 3.2 `rts.normalize_walk(spec, target=WALK_DURATION)`

```python
dur = max(所有通道末帧时间)
k = 0.7 / dur
{node: {p: [(t*k, v) for t, v in keys] ...}}
```

- **只缩放时间，不缩放数值**：姿态幅度保持不变（步频变了、步幅不变 → 靠 `cycleDistance` 在引擎侧补偿）。
- `dur <= 0` 时原样返回（空 spec 保护）。
- 归一后 `anim_duration(Walk) == 0.7` 恒成立，这是 02 篇 §5.3 速率公式简化的前提。

---

## 4. 通用零件（`ra2_units.py`）

### 4.1 `_tracked_hull(length=3.1, width=1.5, h=0.44, body=A_BODY, dark=A_DARK, tread=RUBBER) -> Hull`

一次生成"车体 + 履带 + 14 负重轮 + 4 惰/主轮 + 侧裙"，返回 `Hull(root, wheels, deck_y, half_z, skirt_z)`；`wheels` 是 **18 个轮节点名**（直接喂 `_spin_anim`）。

```python
root = Node("hull")
_put(root, geom.frustum((length,width), (length*0.88, width*0.82), h), body, (0, _HULL_CENTER_Y, 0))
_put(root, geom.wedge((0.42, h, width*0.95)), body, ( length*0.52, _HULL_CENTER_Y, 0))          # 首上斜甲
_put(root, geom.wedge((0.35, h, width*0.95)), body, (-length*0.54, _HULL_CENTER_Y, 0), (0,180,0))# 尾斜甲
half_z = width*0.53
_tracks(root, half_z, length)
xs = _linspace(-length*0.38, length*0.38, 7)      # 7 个负重轮，轮距 0.76·length/6
wl = _wheel_row(root, "l", xs,  half_z)
wr = _wheel_row(root, "r", xs, -half_z)
# + wheel_idler_{l,r} @ x=+length*0.52, z=±half_z, y=_IDLER_Y
# + wheel_sprocket_{l,r} @ x=-length*0.52
# + 侧裙 box((length*0.98, 0.24, _SKIRT_THICKNESS)) @ z=±(half_z + _SKIRT_OUTSET)
return Hull(root=root, wheels=wl + wr + extra_names,
            deck_y=round(_HULL_CENTER_Y + h / 2, 6), half_z=half_z, skirt_z=half_z + _SKIRT_OUTSET)
```

底盘魔法数集中为模块常量，调用方不再抄数字：

| 常量 | 值 | 用途 |
|---|---|---|
| `_HULL_CENTER_Y` | 0.72 | 车体中心 y（不随 h 变） |
| `_TRACK_TOP_Y` / `_TRACK_BOTTOM_Y` / `_TRACK_END_Y` | 0.62 / 0.02 / 0.26 | 上下履带段 / 前后包边中心 y |
| `_SKIRT_Y` / `_SKIRT_OUTSET` / `_SKIRT_THICKNESS` | 0.52 / 0.18 / 0.035 | 侧裙高度 / 外移 / 厚度 |
| `_WHEEL_RADIUS` / `_IDLER_Y` | 0.2 / 0.42 | 负重轮半径 / 惰轮主动轮 y |

要点：
- 车体中心固定 `_HULL_CENTER_Y = 0.72`，**不随 h 变**——所以 h 越大车体越"高腰"，履带区仍在下半。想让车体低矮就调 h，不要动 0.72（否则侧裙/轮子会错位）。
- 调用方用 `hull.root`、`hull.wheels`、`hull.deck_y + 0.0x` 这类基准面相对值；`deck_y = _HULL_CENTER_Y + h/2`（如 h=0.44 → 0.94）。
- 侧裙在轮子外侧 `half_z + _SKIRT_OUTSET`（`skirt_z`），遮住轮子上半，是 RA2 坦克的重要识别特征。
- 惰轮/主动轮 y=`_IDLER_Y`（0.42，比负重轮 0.2 高），形成履带前倾后倾的轮廓。

### 4.2 `_wheel_row(root, side, xs, z, r=0.2, thick=0.3, tire=TIRE, hub=A_DARK, spoke=True)`

```python
for i, x in enumerate(xs):
    w = root.add(Node(f"wheel_{side}{i}", pos=(x, r, z), rot=(0, 0, i*28)))   # 辐条相位差 → 省几何
    _put(w, geom.cylinder(r, thick, 10, "z"), tire)
    _put(w, geom.cylinder(r*0.55, thick+0.02, 8, "z"), hub)
    if spoke: _put(w, geom.box((r*1.7, 0.035, thick*0.9)), STEEL)             # 辐条（转动可见）
    _put(w, geom.cylinder(r*0.22, thick+0.06, 6, "z"), STEEL, shiny=True)     # 轮毂螺栓
```

**关键技巧**：所有轮的 mesh 完全一致（辐条相位放在节点 `rot` 而不是几何里），导出时 `prim_cache` 命中 → 18 个轮子只有 1 份几何（05 篇 §4）。**不要**给每个轮子传不同的 `spoke` 角度，那会毁掉共享。

### 4.3 `_tracks(root, half_z, length, color=RUBBER)`

每侧 4 个 box：上履带段 `y=0.62`、下履带段 `y=0.02`、前后竖直包边 `x=±(length/2+0.06)`（高 0.46，中心 `y=0.26`）。负重轮夹在两段之间**外露**，这是"轮子看得见"的关键（不是把履带画成整条黑箱）。

### 4.4 `_turret_node(root, pos, size=(1.5,1.3), h=0.5, color=A_BODY)` — `pos` 必填

```python
t = root.add(Node("turret", pos=pos))
_put(t, geom.frustum(size, (size[0]*0.82, size[1]*0.8), h), color, (0, h/2, 0))
```

只给"底座台体"，上面的楔形/尾舱/舱盖/瞄镜由各单位自己加。**节点名固定 `turret`**；`pos` 由调用方用 `hull.deck_y` 推出来（如 `(0.1, hull.deck_y + 0.03, 0)`），不再记绝对高度（旧写法 `_turret_node(root, (0.1, 1.0, 0), ...)` 已过时——`root` 也不是 `_tracked_hull` 的返回值了，要用 `hull.root`）。

### 4.5 `_barrel(parent, length=1.9, r=0.055, color=GUN, pos=(1.3,0.22,0))`

```python
b = parent.add(Node("barrel", pos=pos))
_put(b, geom.cylinder(r,      length,      8, "x"), color, (length*0.48, 0, 0), shiny=True)  # 身管
_put(b, geom.cylinder(r*1.35, length*0.42, 8, "x"), color, (length*0.36, 0, 0), shiny=True)  # 热护套
_put(b, geom.cylinder(r*1.5,  0.2,         8, "x"), color, (length*0.12, 0, 0), shiny=True)  # 抽气装置
```

节点名固定 `barrel`；多管用 `barrel1`/`barrel-1`（`rts.fire_auto` 用 `startswith("barrel")` 匹配）。`pos` 是**炮塔前端**（x≈1.3），三个圆柱都沿 `+x` 再偏移，所以炮口在 x ≈ 1.3+0.48·1.9。

### 4.6 `_wing_pair(root, points, t, color, offset=(0,0,0))`

```python
w = geom.transformed(geom.prism(points, t), offset=offset, rot_deg=(90, 0, 0))
_put(root, w, color); _put(root, geom.mirrored_z(w), color)
```

`prism` 的轮廓画在 **xy 平面**（朝 +z 挤出），绕 x 转 90° 后"朝 +z 伸展"变成"水平翼面向 +z 伸出"，再镜像补 -z 侧。`points` 的 x 是机身前后、y 是翼面展向（转后成为 z）。

### 4.7 `_simple_infantry(name, colors, hat=None, gun=True, backpack=False, extra=None)`

```python
colors = (皮肤, 上衣, 裤子)
root = Node(name)                                  # 根节点名 = 单位名
躯干  uv_sphere(1.0, 14, 10) scale=(0.21,0.30,0.155) @ y=1.08
骨盆  uv_sphere(1.0, 12, 8)  scale=(0.185,0.115,0.145) @ y=0.78
颈    cylinder(0.062,0.12,10) @ y=1.38
头    uv_sphere(0.155,14,10) @ y=1.52
帽子  hat="helmet"(A_DARK 0.72 压扁) | "beret"(S_RED 0.38) | "hardhat"(YELLOW 0.68) | "ushanka"(S_DARK 0.78)
腿    leg_l/r @ z=±0.095, y=0.78：cylinder(0.072,0.72,12) + 靴 uv_sphere scale=(0.095,0.055,0.12)
臂    arm_l/r @ z=±0.235, y=1.32：cylinder(0.058,0.5,10) + 手 uv_sphere(0.062)
枪    box((0.7,0.07,0.08)) @ (0.28,1.08,0.12) shiny + 弹匣 box((0.16,0.12,0.07))
背包  uv_sphere scale=(0.10,0.17,0.15) @ (-0.2,1.12,0)
extra(root)                                        # 单位专属加件（背包/降落伞/法杖…）
```

动画固定（0.36 s）：

```python
"Walk": {name: ty 颠簸, leg_l.rx ±22, leg_r.rx ∓22, arm_l.rx ∓16, arm_r.rx ±16}
"Fire": {arm_r.rx -14°, name.ty -0.015}
```

`extra` 的返回值习惯用 `... or ...` 串起来（`_put` 返回 node，truthy），见 `build_ra2_allies_engineer`。

---

## 5. 七类配方

### 5.1 履带车辆（14 个）—— 最标准，优先抄这个

```python
def build_ra2_<faction>_<unit>():
    hull = _tracked_hull(3.35, 1.62, 0.5, S_BODY, S_DARK)             # 尺寸按吨位调
    t = _turret_node(hull.root, (0.1, hull.deck_y + 0.03, 0), (1.65, 1.4), 0.55, S_BODY)
    _put(t, geom.wedge((0.6, 0.5, 1.0)), S_BODY,  (1.05, 0.25, 0))    # 前斜甲
    _put(t, geom.box((0.5, 0.38, 1.1)),  S_BODY,  (-1.0, 0.2, 0))     # 尾舱
    _barrel(t, 2.1, 0.065)                                            # 炮管
    anims = {
        "Idle": _turret_idle("hull", {"barrel": {"rz": [(0,0),(2.5,-1.5),(5,0)]}}),
        "Move": {"hull": {"ty": [(0,0),(0.18,0.025),(0.36,0)]}, **_spin_anim(hull.wheels)},
    }
    return finalize("ra2_soviet_rhino", hull.root, anims)
```

变形清单（原始代码里真实存在的变体）：

| 变体 | 做法 | 例子 |
|---|---|---|
| 无炮塔（固定战斗室） | 不建 `turret`，直接在 `hull` 上 `frustum` + `barrel` | `tank_destroyer`、`artillery` |
| 双管 | 两个 `barrel1`/`barrel-1` 节点 | `ra2_soviet_apocalypse` |
| 长身管火炮 | `_turret_node` 后手写 `Node("barrel")` + 2.6 长炮管 | `ra2_allies_artillery` |
| 晶体武器（无炮管） | `prism` 三角晶体 + `CRYSTAL` + shiny | `prism_tank` |
| 工程臂 | `root.add(Node("arm"))` + `YELLOW` 吊臂 | `ra2_allies_mcv`、`repair_vehicle` |
| 采矿铲 | `Node("scoop")` + Idle 摆动 | `chrono_miner` |
| 武装采矿车钻头 | `Node("drill")` + `rts.fire_auto` 的 drill 规则 | `war_miner` |
| 防空多管 | `turret` 内两个 `cylinder(...,"x")` 带 `(0,0,22)` 仰角 | `flak_track`、`flak_cannon` |
| 火箭发射轨 | `Node("rail")` + `rts.fire_auto` 的 rail 规则 | `v3_launcher` |

### 5.2 轮式车辆（5 个）

```python
root = Node("hull")
_put(root, geom.box((2.9, 0.7, 1.5)), GREEN, (0, 0.75, 0))         # 车厢
_put(root, geom.box((1.05, 0.65, 1.4)), GREEN, (1.15, 1.35, 0))    # 驾驶室
xs = _linspace(-1.05, 1.05, 4)                                      # 4 轴（2 排 × 2）
wl = _wheel_row(root, "l", xs,  0.8, r=0.3, thick=0.22)
wr = _wheel_row(root, "r", xs, -0.8, r=0.3, thick=0.22)
anims = {"Idle": {}, "Move": {"hull": {"ty": [...]}, **_spin_anim(wl+wr)}}
```

轮式 = `wheel_l*`/`wheel_r*` 但**没有** `wheel_idler`（否则会被判成 tracked）。轮半径 0.28–0.3，比负重轮大。

### 5.3 飞机（6 个）—— 机身 `loft` + 翼 `_wing_pair`

```python
root = Node("root")                        # 飞机根节点通常叫 root
secs = [(1.0,0.025,0.025), (0.75,0.1,0.08), (0.25,0.15,0.12), (-0.35,0.13,0.1), (-0.85,0.07,0.05), (-1.05,0.02,0.02)]
_put(root, _loft(secs, 8), S_ACC)                                   # 机身：头尖尾细
_wing_pair(root, [(0.35,0.1), (-0.6,0), (-0.85,0.75), (0.05,0.5)], 0.045, S_ACC)   # 主翼
_wing_pair(root, [(-0.35,0), (-0.85,0), (-0.8,0.35), (-0.45,0.25)], 0.04, S_ACC, (0,0.05,0))  # 平尾
_put(root, geom.prism([...], 0.05), S_RED, (0, 0.1, 0))              # 垂尾（单件，不镜像）
for sgn in (1,-1): _put(root, geom.cylinder(0.045,0.55,8,"x"), STEEL, (0.05,-0.05,sgn*0.5), shiny=True)  # 发动机
anims = {"Idle": {"root": {"ty": [(0,0),(1.5,0.025),(3,0)]}},
         "Move": {"root": {"ry": [(0,0),(0.8,2),(1.6,0)]}}}         # 横滚式"飞行"
```

- **不写 `walkCycleDistance`**（`rts.CYCLE_DISTANCE_BY_TYPE` 无 air）→ 引擎速率 1.0。
- 直升机（`nighthawk`）用 `Node("rotor")` + `ry 0→360`；`rotor` 是 air 判定关键词。
- 飞艇（`kirov`）用**放样艇囊** + 吊舱 + 尾翼，靠节点名关键词 `kirov` 判 air。
- 恐怖机器人（`terror_drone`）无 `rotor`，靠 `finalize(..., unit_type="air")` 显式覆盖（§6）。

### 5.4 舰船（6 个）—— 船体 `_loft` + 上层建筑

```python
root = Node("root")
secs = [(-1.7,0.22,0.42), (-1.1,0.26,0.55), (0,0.3,0.62), (1.0,0.26,0.52), (1.55,0.12,0.28)]
_put(root, _loft(secs, 10), A_BODY, (0, 0.12, 0))                    # 船体（半宽 0.42→0.62→0.28）
_put(root, geom.box((1.3,0.22,0.7)), A_ACC, (-0.15,0.72,0))          # 上层建筑
_put(root, geom.box((0.55,0.45,0.45)), A_BODY, (-0.35,1.05,0))       # 舰桥
_put(root, geom.cylinder(0.03,0.85,6,"y"), STEEL, (-0.35,1.6,0))     # 桅杆
anims = {"Idle": {"root": {"ty": [(0,0),(2.2,0.025),(4.4,0)]}},      # 随浪起伏
         "Move": {"root": {"ty": [(0,0),(1.1,0.035),(2.2,0)]}}}
```

- 判定靠**名字关键词**：`sub` / `dreadnought` / `carrier` / `destroyer` / `sea_scorpion`。新船名必须含其中之一，否则会被判成 `building`（速度 0）；`squid` 例外，走 `unit_type="sea"` 覆盖（§6）。
- 船体 y 偏移 0.1–0.15，让水线以下部分沉下去。

### 5.5 建筑（11 个）—— 零/极简动画，`base` 根节点

```python
root = Node("base")
_put(root, geom.frustum((1.25,1.25), (0.95,0.95), 0.55), S_DARK, (0, 0.28, 0))   # 基座（y=高度/2）
_put(root, geom.cylinder(0.14,1.6,10), STEEL, (0,1.35,0), shiny=True)            # 塔身
_put(root, geom.uv_sphere(0.22,12,8), CRYSTAL, (0,2.35,0), shiny=True)           # 顶部球
anims = {"Idle": {"base": {"ry": [(0,0),(4,0)]}}, "Move": {}}
```

三种 Idle 写法：

| 情况 | 写法 | 产物 |
|---|---|---|
| 有可转部件（塔/炮塔） | `{"Idle": _turret_idle("base")}` | `Idle/Fire` |
| 有独立动件（炮管/晶体） | `{"Idle": {"barrel": {...}}}` | `Idle/Fire` |
| 纯静态（墙/地雷/掩体） | `{"Idle": {}, "Move": {}}` | 只有 `Fire` |

`_turret_idle("base")` 的 `bob_node` 必须是 `"base"`（建筑的根节点名），写 `"hull"` 会静默失效。

### 5.6 步兵（15 个）—— 优先 `_simple_infantry`

```python
def build_ra2_allies_gi():
    return _simple_infantry("ra2_allies_gi", (SKIN, GREEN, A_DARK), hat="helmet", gun=True, backpack=True)

def build_ra2_soviet_yuri():
    def extra(r):
        _put(r, geom.cylinder(0.22, 0.62, 12), _c("4A2A6A"), (0, 0.75, 0))
        _put(r, geom.uv_sphere(0.13, 10, 7), _c("D8C8E8"), (0, 1.52, 0))
        _put(r, geom.cylinder(0.025, 1.15, 6), _c("8A6AC0"), (0.18, 1.15, 0), shiny=True)
        _put(r, geom.uv_sphere(0.09, 8, 6), CRYSTAL, (0.18, 1.78, 0), shiny=True)
    return _simple_infantry("ra2_soviet_yuri", (SKIN, _c("4A2A6A"), _c("4A2A6A")),
                            hat=None, gun=False, extra=extra)
```

`extra` 槽位是"英雄单位"的扩展点（法杖、炸药包、狙击枪、降落伞）。注意：**`extra` 不会新增节点**，所以不会引入新的动画通道；要动的部件必须在 `extra` 里自己 `r.add(Node(...))` 然后手写动画（`_simple_infantry` 的 anims 是固定模板，不接收外部覆盖——所以英雄单位要么接受固定 Walk，要么不用 `_simple_infantry` 而照 `build_gi_soldier` 手写）。

### 5.7 狗（2 个）

`_dog(name, coat)`：长椭球身 + 胸腔椭球 + 颈 + 头 + 吻 + 耳 + 尾 + 4 腿（`leg_fl/fr/bl/br`）。步态是对角小跑（fl+rr 同相）。`coat` 传 `A_BODY` / `S_BODY` 就得到盟军/苏军两版。

---

## 6. 元数据推断：两个历史误判已修复 + 如何新增覆盖

`squid` / `terror_drone` 曾经被误判为 `building`（speed 0）。**现在两者都已修复**，而且不是靠往关键词表里加字符串，而是在出口显式传 `unit_type=`（`ra2_units.py:build_ra2_soviet_squid` / `build_ra2_soviet_terror_drone`）：

```python
return finalize("ra2_soviet_squid", root, anims, unit_type="sea")
return finalize("ra2_soviet_terror_drone", root, anims, unit_type="air")
```

| 单位 | 旧（重构前） | 现在（实测 GLB extras） | 为什么需要覆盖 |
|---|---|---|---|
| `ra2_soviet_squid` | `building` / speed 0 | `sea` / 2.6 | 节点是 `body/arm0..5`，名字不含 sea 关键词 |
| `ra2_soviet_terror_drone` | `building` / speed 0 | `air` / 9.0 | 节点是 `body/leg0..3`，无 `rotor`，名字无 air 关键词 |

`tests/test_assets.py:test_known_type_overrides` 钉住这两个期望类型。

**新增覆盖的标准做法**：在 builder 出口传 `unit_type=`，不要往 `rts.infer_unit_type` 的关键词表里塞单位名。

```python
return finalize("ra2_<faction>_<unit>", root, anims, unit_type="sea")   # 关键词猜不到时的唯一推荐逃生口
```

`finalize` 还接受 `speed=` 与 `cycle=`（覆盖查表值）；不传时按 `rts.SPEED_BY_TYPE` / `rts.CYCLE_DISTANCE_BY_TYPE` 查表。覆盖只影响这一个单位，改关键词表则会改变所有命中该关键词的单位——这是"特例走参数"而不是"改推断"的原因（02 篇 §5.2）。

> 命名关键词仍可用于**新类型**：`leg_fl`→dog、`leg_l`→infantry、`wheel_idler*`→tracked、`wheel*`→wheeled、`rotor`/`black_eagle`/`harrier`/`mig`/`kirov`/`nighthawk`→air、`sub`/`dreadnought`/`carrier`/`destroyer`/`sea_scorpion`→sea；都不命中则兜底 `building`。

---

## 7. 全量清单（59 RA2 + 6 legacy，实测值）

列说明：`type/speed/cycle` 来自 GLB `extras`（即 `unit.meta`）；`clips` 为实际导出的 clip（空 spec 不导出）；`T/W`= 是否有 `turret` 节点 / `wheel_*` 节点数；`nd/pr/v/t/kB` = 节点数 / primitive 数 / **去重顶点数** / **去重三角数** / 体积（KB，四舍五入）。

> 口径：`v/t` 按"同一份共享几何只算一次"统计（primitive 共享会复用 accessor，例如 18 个轮子只算一份）；若按每个 primitive 累加，`ra2_allies_grizzly` 是 3396 顶点 / 1928 三角。全量 59 个 RA2 GLB 合计 **2,680,368 B ≈ 2.6 MB**（单文件 7–85 KB）。`unitType` 分布：infantry 15、tracked 14、building 11、air 6、sea 6、wheeled 5、dog 2。`turret` 节点 14 个单位有、`wheel_*` 19 个单位有。

### 7.1 盟军系 27 个（可动 22 + 建筑 5）

| unit | type | spd | cyc | clips | T | W | nd | pr | v | t | kB |
|---|---|---|---|---|---|---|---|---|---|---|---|
| ra2_allies_artillery | tracked | 3.2 | 1.26 | Idle/Walk/Fire | 1 | 18 | 21 | 40 | 766 | 432 | 60 |
| ra2_allies_black_eagle | air | 9.0 | — | Idle/Walk/Fire | 0 | 0 | 1 | 2 | 340 | 220 | 20 |
| ra2_allies_bunker | building | 0.0 | — | Fire | 0 | 0 | 1 | 1 | 120 | 60 | 8 |
| ra2_allies_carrier | sea | 2.6 | — | Idle/Walk/Fire | 0 | 0 | 1 | 1 | 212 | 172 | 14 |
| ra2_allies_chrono_miner | wheeled | 3.8 | 1.88 | Idle/Walk/Fire | 0 | 8 | 10 | 19 | 288 | 156 | 27 |
| ra2_allies_destroyer | sea | 2.6 | — | Idle/Walk/Fire | 0 | 0 | 1 | 2 | 294 | 212 | 18 |
| ra2_allies_dog | dog | 3.6 | 1.50 | Idle/Walk/Fire | 0 | 0 | 5 | 5 | 1494 | 1432 | 80 |
| ra2_allies_engineer | infantry | 1.4 | 1.10 | Idle/Walk/Fire | 0 | 0 | 5 | 5 | 1254 | 1236 | 69 |
| ra2_allies_gi | infantry | 1.4 | 1.10 | Idle/Walk/Fire | 0 | 0 | 5 | 6 | 1414 | 1416 | 78 |
| ra2_allies_grand_cannon | building | 0.0 | — | Idle/Fire | 0 | 0 | 2 | 2 | 168 | 112 | 12 |
| ra2_allies_grizzly | tracked | 3.2 | 1.26 | Idle/Walk/Fire | 1 | 18 | 22 | 40 | 888 | 488 | 66 |
| ra2_allies_harrier | air | 9.0 | — | Idle/Walk/Fire | 0 | 0 | 1 | 2 | 342 | 220 | 20 |
| ra2_allies_ifv | wheeled | 3.8 | 1.88 | Idle/Walk/Fire | 1 | 8 | 10 | 19 | 318 | 176 | 28 |
| ra2_allies_mcv | tracked | 3.2 | 1.26 | Idle/Walk/Fire | 0 | 18 | 20 | 40 | 696 | 368 | 56 |
| ra2_allies_mirage | tracked | 3.2 | 1.26 | Idle/Walk/Fire | 1 | 18 | 21 | 39 | 786 | 424 | 60 |
| ra2_allies_nighthawk | air | 9.0 | — | Idle/Walk/Fire | 0 | 0 | 2 | 2 | 346 | 232 | 22 |
| ra2_allies_paratrooper | infantry | 1.4 | 1.10 | Idle/Walk/Fire | 0 | 0 | 5 | 6 | 1558 | 1536 | 85 |
| ra2_allies_patriot | building | 0.0 | — | Idle/Fire | 1 | 0 | 2 | 2 | 168 | 96 | 11 |
| ra2_allies_pillbox | building | 0.0 | — | Fire | 0 | 0 | 1 | 1 | 144 | 80 | 9 |
| ra2_allies_prism_tank | tracked | 3.2 | 1.26 | Idle/Walk/Fire | 1 | 18 | 20 | 39 | 690 | 368 | 54 |
| ra2_allies_prism_tower | building | 0.0 | — | Idle/Fire | 0 | 0 | 1 | 2 | 102 | 56 | 8 |
| ra2_allies_repair_vehicle | wheeled | 3.8 | 1.88 | Idle/Walk/Fire | 0 | 8 | 10 | 19 | 336 | 184 | 29 |
| ra2_allies_seal | infantry | 1.4 | 1.10 | Idle/Walk/Fire | 0 | 0 | 5 | 6 | 1414 | 1416 | 78 |
| ra2_allies_sniper | infantry | 1.4 | 1.10 | Idle/Walk/Fire | 0 | 0 | 5 | 6 | 1438 | 1432 | 79 |
| ra2_allies_tank_destroyer | tracked | 3.2 | 1.26 | Idle/Walk/Fire | 0 | 18 | 20 | 38 | 736 | 416 | 56 |
| ra2_allies_tanya | infantry | 1.4 | 1.10 | Idle/Walk/Fire | 0 | 0 | 5 | 6 | 1512 | 1424 | 82 |
| ra2_allies_truck | wheeled | 3.8 | 1.88 | **Walk/Fire** | 0 | 8 | 9 | 17 | 264 | 144 | 23 |

### 7.2 苏军系 32 个（可动 26 + 建筑 6）

| unit | type | spd | cyc | clips | T | W | nd | pr | v | t | kB |
|---|---|---|---|---|---|---|---|---|---|---|---|
| ra2_soviet_apocalypse | tracked | 3.2 | 1.26 | Idle/Walk/Fire | 1 | 18 | 22 | 40 | 746 | 420 | 60 |
| ra2_soviet_artillery | tracked | 3.2 | 1.26 | Idle/Walk/Fire | 1 | 18 | 21 | 39 | 720 | 408 | 57 |
| ra2_soviet_boris | infantry | 1.4 | 1.10 | Idle/Walk/Fire | 0 | 0 | 5 | 6 | 1180 | 1184 | 66 |
| ra2_soviet_bunker | building | 0.0 | — | Fire | 0 | 0 | 1 | 1 | 96 | 48 | 7 |
| ra2_soviet_conscript | infantry | 1.4 | 1.10 | Idle/Walk/Fire | 0 | 0 | 5 | 6 | 1266 | 1276 | 71 |
| ra2_soviet_demolition_truck | wheeled | 3.8 | 1.88 | **Walk/Fire** | 0 | 8 | 9 | 17 | 420 | 240 | 30 |
| ra2_soviet_desolator | infantry | 1.4 | 1.10 | Idle/Walk/Fire | 0 | 0 | 5 | 6 | 1414 | 1416 | 78 |
| ra2_soviet_dog | dog | 3.6 | 1.50 | Idle/Walk/Fire | 0 | 0 | 5 | 5 | 1494 | 1432 | 80 |
| ra2_soviet_dreadnought | sea | 2.6 | — | Idle/Walk/Fire | 0 | 0 | 1 | 2 | 308 | 232 | 19 |
| ra2_soviet_engineer | infantry | 1.4 | 1.10 | Idle/Walk/Fire | 0 | 0 | 5 | 5 | 1242 | 1264 | 69 |
| ra2_soviet_flak_cannon | building | 0.0 | — | Idle/Fire | 1 | 0 | 2 | 3 | 168 | 96 | 12 |
| ra2_soviet_flak_track | tracked | 3.2 | 1.26 | Idle/Walk/Fire | 1 | 18 | 20 | 39 | 720 | 392 | 56 |
| ra2_soviet_flak_trooper | infantry | 1.4 | 1.10 | Idle/Walk/Fire | 0 | 0 | 5 | 6 | 1290 | 1292 | 72 |
| ra2_soviet_ivan | infantry | 1.4 | 1.10 | Idle/Walk/Fire | 0 | 0 | 5 | 6 | 1136 | 1084 | 64 |
| ra2_soviet_kirov | air | 9.0 | — | Idle/Walk/Fire | 0 | 0 | 1 | 2 | 418 | 336 | 24 |
| ra2_soviet_mcv | tracked | 3.2 | 1.26 | Idle/Walk/Fire | 0 | 18 | 20 | 39 | 672 | 356 | 54 |
| ra2_soviet_mig | air | 9.0 | — | Idle/Walk/Fire | 0 | 0 | 1 | 2 | 463 | 292 | 26 |
| ra2_soviet_mine | building | 0.0 | — | Fire | 0 | 0 | 1 | 1 | 234 | 180 | 14 |
| ra2_soviet_paratrooper | infantry | 1.4 | 1.10 | Idle/Walk/Fire | 0 | 0 | 5 | 6 | 1558 | 1536 | 85 |
| ra2_soviet_rhino | tracked | 3.2 | 1.26 | Idle/Walk/Fire | 1 | 18 | 21 | 39 | 786 | 424 | 60 |
| ra2_soviet_sea_scorpion | sea | 2.6 | — | Idle/Walk/Fire | 1 | 0 | 2 | 3 | 224 | 160 | 16 |
| ra2_soviet_sentry_gun | building | 0.0 | — | Idle/Fire | 1 | 0 | 2 | 3 | 108 | 60 | 9 |
| ra2_soviet_squid | sea | 2.6 | — | Idle/Walk/Fire | 0 | 0 | 7 | 8 | 567 | 472 | 36 |
| ra2_soviet_terror_drone | air | 9.0 | — | Idle/Walk/Fire | 0 | 0 | 5 | 6 | 356 | 248 | 25 |
| ra2_soviet_tesla_coil | building | 0.0 | — | Idle/Fire | 0 | 0 | 1 | 2 | 379 | 292 | 22 |
| ra2_soviet_tesla_tank | tracked | 3.2 | 1.26 | Idle/Walk/Fire | 1 | 18 | 20 | 39 | 866 | 524 | 63 |
| ra2_soviet_tesla_trooper | infantry | 1.4 | 1.10 | Idle/Walk/Fire | 0 | 0 | 5 | 6 | 1414 | 1372 | 78 |
| ra2_soviet_typhoon_sub | sea | 2.6 | — | Idle/Walk/Fire | 0 | 0 | 1 | 2 | 253 | 192 | 16 |
| ra2_soviet_v3_launcher | tracked | 3.2 | 1.26 | Idle/Walk/Fire | 0 | 18 | 20 | 39 | 757 | 420 | 58 |
| ra2_soviet_wall | building | 0.0 | — | Fire | 0 | 0 | 1 | 1 | 120 | 60 | 8 |
| ra2_soviet_war_miner | tracked | 3.2 | 1.26 | Idle/Walk/Fire | 0 | 18 | 20 | 38 | 750 | 412 | 56 |
| ra2_soviet_yuri | infantry | 1.4 | 1.10 | Idle/Walk/Fire | 0 | 0 | 5 | 6 | 1368 | 1292 | 75 |

> 全表共 59 个 RA2 单位。按 clip 组合统计：`Idle/Walk/Fire` 46 个、`Idle/Fire` 6 个（建筑）、`Fire` 5 个（纯静态建筑/墙/地雷）、`Walk/Fire` 2 个（`allies_truck`、`soviet_demolition_truck` 没有 Idle）。`squid` 已是 `sea`、`terror_drone` 已是 `air`（旧表的 `building` 行已更正，见 §6）。

### 7.3 legacy 6 个（`units.py`，`--legacy` 才导出，产物在 `generated/legacy/glb/`）

| unit | nd | pr | v | t | kB | clips | 说明 |
|---|---|---|---|---|---|---|---|
| attack_dog | 10 | 11 | 1486 | 1104 | 86 | Idle/Run | 德牧：放样躯干 + 鞍背 + 双骨后腿 |
| carrier | 11 | 5 | 2688 | 1848 | 137 | Idle/Launch/Land | 尼米兹式：斜角甲板 + 舰载机起降 |
| gi_soldier | 11 | 9 | 2141 | 1540 | 114 | Idle/Walk | 7.5 头身 + IK 双手握枪 |
| grizzly_tank | 22 | 43 | 2924 | 1988 | 170 | Idle/Move | M1 式写实坦克，7 对负重轮（每轮 4 零件、不共享） |
| howitzer | 8 | 7 | 1687 | 1192 | 90 | Idle/Fire | M198：大架 + 炮盾 + 弹丸/闪光特技 |
| intruder | 4 | 5 | 1055 | 848 | 59 | Idle/Bomb | A-6：hexa 后掠翼 + 投弹动画 |

legacy 单位**不满足 RTS 三轨契约**（clip 名是 `Move/Run/Bomb/Launch/Land`，无 `finalize` 归一、无 `unit.meta`），出口是 `units._legacy_unit(name, root, anims)`，只能与 `proc.main --legacy` 一起用（`proc.build_ra2` 完全不管它们）。它们通过 `Unit.loop_anims = LEGACY_LOOP_ANIMS` 让 **GLB extras 与 `meta.json.anims` 的 `loop` 逐字段一致**（实测：attack_dog Idle/Run=true；carrier Idle=true、Launch/Land=false；gi_soldier Idle/Walk=true；grizzly_tank Idle/Move=true；howitzer Idle=true、Fire=false；intruder Idle=true、Bomb=false）；`root.extras` 为空、`meta.json` 无 `unitType/speed`，并标 `"rtsCompliant": false`。`legacy grizzly_tank` 的 `Move` 里仍有一条恒 0 的 `turret` 通道（历史遗留，无害，见 09 篇 §5）。

---

## 8. 造型层面的常见问题

| 现象 | 原因 | 改法 |
|---|---|---|
| 车体"陷进"履带 | `frustum` 中心在原点，忘了抬半高 | `_tracked_hull` 已用 `_HULL_CENTER_Y`；手写时 `_put(..., (0, 0.72, 0))`（不是 `(0, 0.5, 0)`） |
| 轮子只露出一半或被侧裙完全挡住 | 侧裙 z 偏移过大 / 轮 y 太低 | 侧裙用 `hull.skirt_z`（`half_z + _SKIRT_OUTSET`）；负重轮 y = r |
| 炮塔飘在车体上方 | `_turret_node` 的 `pos.y` 没跟车体高 | 用 `hull.deck_y + 0.0x`（车体顶 = `_HULL_CENTER_Y + h/2`），不要写死 0.96 |
| 左右不对称 | 单侧件忘了 `mirrored_z` | 跑 `check_symmetry`，或把件加进白名单说明理由 |
| 同一部位两种颜色出现"接缝亮线" | 两个面的顶点重合且同色 → weld + 平滑 | 留 0.002 缝或换暗一档的颜色 |
| 飞机/舰船速度 0 | 名字不含 air/sea 关键词且没传 `unit_type=` | 见 §6 |
| 步兵 Walk 像"滑步" | 直接返回 `Unit(...)` 绕过 `rts.finalize` | 必须 `return finalize(...)` |
| 建筑在引擎里"抖炮塔" | Idle 写了 `turret` 通道 | 改用 `_turret_idle("base")` |
| 轮子看起来"不转" | 辐条与轮轴同色/无辐条 | `_wheel_row` 的 `spoke=True`（默认）；或加大 `r*1.7` 的辐条 |
