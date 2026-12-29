# 09 · 扩展、验收与已知问题

本篇是"动手改"的部分：加一个单位、加一个原语、加一条动画、修一个 bug，以及出问题时的故障树。

---

## 1. 新增一个单位（照片 → GLB）的 12 步

以 `units/ra2_soviet_rhino.png` 为例（`units/` 照片是外部输入，当前仓库/工作区未包含；构建只读代码）。

### Step 1 定名

```
照片名 = 单位名 = 函数名后缀 = GLB 文件名 = sprite 目录名 = ra2_soviet_rhino
函数        → def build_ra2_soviet_rhino():
```

不允许别名。`RA2_BUILDERS` 靠 `globals()` 前缀扫描（`_lazy_all()`），函数名即注册键。

### Step 2 归类（决定抄哪个骨架）

| 照片特征 | 类型 | 抄这个 |
|---|---|---|
| 履带 + 炮塔 | tracked | `build_ra2_soviet_rhino`（§2.1） |
| 车轮 | wheeled | `build_ra2_allies_truck`（§2.2） |
| 固定翼 / 旋翼 / 飞艇 | air | `build_ra2_soviet_mig` / `_nighthawk` / `_kirov`（§2.3） |
| 舰船 / 潜艇 | sea | `build_ra2_allies_destroyer`（§2.4） |
| 不动的建筑 / 防御 | building | `build_ra2_soviet_tesla_coil`（§2.5） |
| 人形 | infantry | `_simple_infantry(...)`（§2.6） |
| 四足 | dog | `_dog(name, coat)`（§2.7） |

**类型推断不准时**（关键词猜不到，如 squid/terror_drone）：在出口传 `unit_type="sea"` / `"air"`，**不要改 `rts.infer_unit_type` 的关键词表**（07 篇 §6）。

### Step 3 量尺寸

拍照比例换算成格（1 格 ≈ 1 m）。直接取 07 篇 §1 的"尺寸换算表"的同类值做起点，再按照片的视觉比例微调（长宽比优先于绝对尺寸）。

### Step 4 选配色

≤ 5 色，从 07 篇 §2 的常量表挑：主体 + 暗部 + 1 强调 + `GUN` + `GLASS`。金属/玻璃/晶体加 `shiny=True`。

### Step 5 定节点树（先写下来，再写代码）

```
root: hull
├ turret            ← 引擎会转，必须叫这个名字
│  ├ barrel         ← 后坐，必须叫 barrel*
│  └ antenna
├ wheel_l0..6 / wheel_r0..6
├ wheel_idler_l/r, wheel_sprocket_l/r
└ （可选）rail / drill / scoop / crane / arm
```

### Step 6 写几何

按"大 → 小"顺序：车体 `frustum` → 斜甲 `wedge` → 履带/轮（用 `_tracked_hull`，拿 `hull.root` / `hull.wheels` / `hull.deck_y`）→ 炮塔 `_turret_node(hull.root, (x, hull.deck_y + 0.0x, 0), ...)` → 炮管 `_barrel` → 细节（舱盖、瞄镜、储物箱、天线）。

### Step 7 写动画

```python
anims = {
    "Idle": _turret_idle("hull", {"barrel": {"rz": [(0,0),(2.5,-1.5),(5,0)]}}),
    "Move": {"hull": {"ty": [(0,0),(0.18,0.025),(0.36,0)]}, **_spin_anim(hull.wheels)},
}
```

`Fire` 不用写（`rts.fire_auto` 自动补）。`Move` 会被 `rts.finalize` 改名 `Walk` 并归一 0.7 s。

### Step 8 出口

```python
return finalize("ra2_soviet_rhino", hull.root, anims)          # from .rts import finalize
# 推断不对时：return finalize("ra2_<faction>_<unit>", root, anims, unit_type="sea")
```

### Step 9 GLB 门禁

```powershell
python -m proc.build_ra2 ra2_soviet_rhino
# 期望：[OK] ra2_soviet_rhino.glb  61,836 B  anims=['Idle', 'Walk', 'Fire']  wheel_*=1 turret=1
```

`build_ra2` 会跑 `check_rts`（三轨 + 节点名唯一 + `meta.unitType` 合法 + 旧轮命名）+ `verify_glb`。

### Step 10 对称审计

```powershell
python -m proc.check_symmetry ra2_soviet_rhino
# 期望：[ ok ] … unmirrored=0
```

若非 0：要么补 `mirrored_z`，要么在 `ALLOWED` 里加条目**并写明真实理由**（如"车长舱盖实车单侧"）。

### Step 11 出图验收

```powershell
python -m proc.main ra2_soviet_rhino --dirs 8 --anim
```

检查 `generated/anim/ra2_soviet_rhino_Walk.png`：轮子是否转、车身是否颠、有没有面缺失（缺面通常是朝外校准误判或背面剔除）。

### Step 12 全量回归 + 文档

```powershell
python -m proc.build_ra2          # 全部（约 4.5–5.7 s）
python -m proc.check_symmetry     # 全部（约 1 s）
python -m unittest discover -s tests -t .    # 111 case，约 30–40 s；几何变化会触发 golden 差异
```

把新单位补进 07 篇 §7 的清单表（值从 GLB 里读，不要手猜）：

```powershell
python -c "import json,struct;b=open('generated/glb/ra2_soviet_rhino.glb','rb').read();n=struct.unpack('<I',b[12:16])[0];j=json.loads(b[20:20+n]);print(j['extras'],len(j['nodes']))"
```

新增单位会改变 59 这个数字：同步更新 07 篇 §7、README 的产物快照、`tests/golden/glb_sha256.json`（见 §9）。

---

## 2. 可复制模板（七类）

### 2.1 履带战斗车辆

```python
def build_ra2_<faction>_<unit>():
    hull = _tracked_hull(3.35, 1.62, 0.5, S_BODY, S_DARK)
    t = _turret_node(hull.root, (0.1, hull.deck_y + 0.03, 0), (1.65, 1.4), 0.55, S_BODY)
    _put(t, geom.wedge((0.6, 0.5, 1.0)), S_BODY, (1.05, 0.25, 0))          # 前斜甲
    _put(t, geom.box((0.5, 0.38, 1.1)),  S_BODY, (-1.0, 0.2, 0))           # 尾舱
    _put(t, geom.cylinder(0.17, 0.18, 14, "y"), S_DARK, (-0.25, 0.58, 0.25))  # 车长塔
    _put(t, geom.box((0.02, 0.1, 0.16)), GLASS, (0.22, 0.56, -0.18), shiny=True)  # 瞄准镜玻璃
    _barrel(t, 2.1, 0.065)
    ant = t.add(Node("antenna", pos=(-0.9, 0.4, 0.42)))
    _put(ant, geom.cylinder(0.012, 1.0, 6, "y"), GUN, (0, 0.5, 0))
    anims = {
        "Idle": _turret_idle("hull", {
            "barrel":  {"rz": [(0,0),(2.5,-1.5),(5,0)]},
            "antenna": {"rz": [(0,0),(1,4),(2,-3),(3,2),(4,0)]},
        }),
        "Move": {"hull": {"ty": [(0,0),(0.18,0.025),(0.36,0)]}, **_spin_anim(hull.wheels)},
    }
    return finalize("ra2_<faction>_<unit>", hull.root, anims)
```

### 2.2 轮式车辆

```python
def build_ra2_<faction>_<unit>():
    root = Node("hull")
    _put(root, geom.box((2.9, 0.7, 1.5)), GREEN, (0, 0.75, 0))             # 底盘/车厢
    _put(root, geom.box((1.05, 0.65, 1.4)), GREEN, (1.15, 1.35, 0))        # 驾驶室
    _put(root, geom.box((0.85, 0.35, 1.3)), A_DARK, (1.15, 1.45, 0))       # 风挡框
    xs = _linspace(-1.05, 1.05, 4)
    wl = _wheel_row(root, "l", xs,  0.8, r=0.3, thick=0.22)
    wr = _wheel_row(root, "r", xs, -0.8, r=0.3, thick=0.22)
    anims = {"Idle": {}, "Move": {"hull": {"ty": [(0,0),(0.15,0.018),(0.3,0)]}, **_spin_anim(wl+wr)}}
    return finalize("ra2_<faction>_<unit>", root, anims)
```

⚠️ 轮式**不能有** `wheel_idler*`（否则 `rts.infer_unit_type` 判为 tracked）。

### 2.3 飞机

```python
def build_ra2_<faction>_<unit>():
    root = Node("root")
    secs = [(1.0,0.025,0.025), (0.75,0.1,0.08), (0.25,0.15,0.12),
            (-0.35,0.13,0.1), (-0.85,0.07,0.05), (-1.05,0.02,0.02)]
    _put(root, _loft(secs, 8), A_ACC)                                       # 机身
    _wing_pair(root, [(0.35,0.1), (-0.6,0), (-0.85,0.75), (0.05,0.5)], 0.045, A_ACC)
    _wing_pair(root, [(-0.35,0), (-0.85,0), (-0.8,0.35), (-0.45,0.25)], 0.04, A_ACC, (0,0.05,0))
    _put(root, geom.prism([(-0.35,0), (-0.9,0), (-0.75,0.48), (-0.45,0.32)], 0.05), S_RED, (0,0.1,0))
    for sgn in (1,-1):
        _put(root, geom.cylinder(0.045,0.55,8,"x"), STEEL, (0.05,-0.05,sgn*0.5), shiny=True)
    anims = {"Idle": {"root": {"ty": [(0,0),(1.5,0.025),(3,0)]}},
             "Move": {"root": {"ry": [(0,0),(0.8,2),(1.6,0)]}}}
    return finalize("ra2_<faction>_<unit>", root, anims)
```

单位名必须含 air 关键词（`black_eagle`/`harrier`/`mig`/`kirov`/`nighthawk`）**或**有 `rotor` 节点，否则判 `building`；`terror_drone` 走 `unit_type="air"` 覆盖（07 篇 §6）。

### 2.4 舰船

```python
def build_ra2_<faction>_<unit>():
    root = Node("root")
    secs = [(-1.7,0.22,0.42), (-1.1,0.26,0.55), (0,0.3,0.62), (1.0,0.26,0.52), (1.55,0.12,0.28)]
    _put(root, _loft(secs, 10), A_BODY, (0, 0.12, 0))
    _put(root, geom.box((1.3,0.22,0.7)), A_ACC, (-0.15,0.72,0))
    _put(root, geom.box((0.55,0.45,0.45)), A_BODY, (-0.35,1.05,0))
    _put(root, geom.cylinder(0.03,0.85,6,"y"), STEEL, (-0.35,1.6,0))
    anims = {"Idle": {"root": {"ty": [(0,0),(2.2,0.025),(4.4,0)]}},
             "Move": {"root": {"ty": [(0,0),(1.1,0.035),(2.2,0)]}}}
    return finalize("ra2_<faction>_<unit>", root, anims)
```

名字必须含 `sub`/`dreadnought`/`carrier`/`destroyer`/`sea_scorpion`，否则判 `building`；`squid` 走 `unit_type="sea"` 覆盖（07 篇 §6）。

### 2.5 建筑

```python
def build_ra2_<faction>_<unit>():
    root = Node("base")
    _put(root, geom.frustum((1.25,1.25), (0.95,0.95), 0.5), S_DARK, (0, 0.25, 0))
    t = root.add(Node("turret", pos=(0, 0.72, 0)))            # 有可转部件才建
    _put(t, geom.box((0.75,0.4,0.75)), S_BODY)
    for sgn in (1,-1):
        _put(t, geom.cylinder(0.06,1.15,10,"x"), GUN, (0.5,0.18,sgn*0.16), (0,0,22), shiny=True)
    anims = {"Idle": _turret_idle("base"), "Move": {}}        # bob_node 必须是 "base"
    return finalize("ra2_<faction>_<unit>", root, anims)
```

纯静态（墙/地雷/掩体）：`anims = {"Idle": {}, "Move": {}}` → 只导出 `Fire`。

### 2.6 人形

```python
def build_ra2_<faction>_<unit>():
    return _simple_infantry("ra2_<faction>_<unit>", (SKIN, GREEN, A_DARK),
                            hat="helmet", gun=True, backpack=True)

# 带专属加件（英雄/特殊兵）
def build_ra2_<faction>_<hero>():
    def extra(r):
        _put(r, geom.cylinder(0.025, 1.15, 6), _c("8A6AC0"), (0.18, 1.15, 0), shiny=True)
        _put(r, geom.uv_sphere(0.09, 8, 6), CRYSTAL, (0.18, 1.78, 0), shiny=True)
    return _simple_infantry("ra2_<faction>_<hero>", (SKIN, _c("4A2A6A"), _c("4A2A6A")),
                            hat=None, gun=False, extra=extra)
```

需要自定义姿态/IK 时抄 `build_gi_soldier`（`_ik_pose` + `_hang` + `_aim_x_rot`；注意它在 `units.py`，是 legacy 写实单位，不套三轨契约，新 RA2 步兵优先 `_simple_infantry`）。

### 2.7 四足

```python
def build_ra2_<faction>_dog():
    return _dog("ra2_<faction>_dog", A_BODY)     # coat 换 S_BODY 即苏军版
```

---

## 3. 新增几何原语

```python
# geom.py 末尾
def cone(radius, height, segments=12):
    """圆锥：底在 -h/2、尖在 +h/2。参数为半径与全长。"""
    verts = []
    for k in range(segments):
        a = 2 * math.pi * k / segments
        verts.append((radius * math.cos(a), -height / 2, radius * math.sin(a)))
    verts.append((0.0, height / 2, 0.0))                    # 顶点
    faces = [list(range(segments))]                         # 底盖
    for k in range(segments):
        k2 = (k + 1) % segments
        faces.append([k, k2, segments])                      # 侧面三角
    return Mesh(verts, faces)
```

约定：

1. 以原点为中心、y-up（除显式带 `axis` 者）；
2. 参数用**全長**（半径类参数命名 `radius`）；
3. 面用凸多边形，环绕序尽量朝外（导出/渲染有校准，但可读性重要）；
4. **不要在 `geom.py` 顶部 `from .model import ...`**（循环导入），需要变换时用 `transformed()` 或在函数体内延迟 import；
5. 加完必须：`build_ra2` 全绿 + `check_symmetry` 全绿 + 在 03 篇 §1/§4 补条目。

---

## 4. 新增动画/新通道

### 4.1 只是给现有单位加动作

```python
anims["Walk"]["turret"] = {"ry": [(0, 0), (0.35, 4), (0.7, 0)]}    # 行进中炮塔微晃
```

注意：`turret` 在 Walk 里动是允许的（引擎的行进指令优先），但 **Idle 里不许**（会与索敌抢控制权）。

### 4.2 新增第四轨（如 `Die`）

需要同时检查 4 处（真正必须改的是 1/2/3；loop 判定已经收归 `Unit.loop_anims` / `model.LOOP_ANIM_NAMES`，GLB 与 meta.json 共用 `model.anim_extras`，不再有两份副本）：

| # | 位置 | 改动 |
|---|---|---|
| 1 | `rts.finalize`（`ra2_units.py` 出口自动生效） | 若 `Die` 是自动补的轨，`a.setdefault("Die", {...})`；或由 builder 直接写 `"Die": {...}` |
| 2 | `model.LOOP_ANIM_NAMES`（及 `units.LEGACY_LOOP_ANIMS` 如需） | 一次性动画 `Die` 默认不在集合里即 `loop=False`；要循环才加进去 |
| 3 | `build_ra2.check_rts` | 若 `Die` 变成必备轨，把它加进 `missing` 的集合 |
| 4 | `tests/golden/glb_sha256.json` | 新 clip 会改变 GLB 字节，按 §9 流程更新基线 |

不要在 `glb.py` / `main.py` 里给 clip 名写死 `loop` 分支（`cycleDistance` 的 `name == "Walk"` 判断除外）——两边都走 `model.anim_extras`，否则 `meta.json` 与 GLB 会漂移。

### 4.3 新增可动部件（会被引擎读的）

| 新部件 | 必须同步 |
|---|---|
| 新的轮组 | 命名 `wheel_*`；`rts.infer_unit_type` 的 tracked/wheeled 判定依赖前缀（`wheel_idler*` 优先） |
| 新的炮塔 | 名字必须 `turret` 且每单位一个 |
| 新的武器管 | `barrel` / `barrel<N>`；`rts.fire_auto` 用 `startswith("barrel")` |
| 新的腿/臂 | `leg_l/leg_r`、`arm_l/arm_r`（狗：`leg_fl/fr/bl/br`） |
| 新的旋翼 | 名字含 `rotor`（air 判定） |
| 新类型/关键词猜不到的单位 | 出口传 `unit_type=`（07 篇 §6），不要往关键词表塞单位名 |

---

## 5. 已知问题与修复建议（按严重度）

**已修复（重构后不再是问题，保留在此便于对照）**：

| 问题 | 修复 |
|---|---|
| bufferView 未显式 4 字节对齐 | `glb.add_view` 无条件补 4 字节对齐 + `verify_glb` 逐个校验（05 篇 §8.1） |
| `squid` / `terror_drone` 元数据误判为 `building` | 出口显式 `unit_type="sea"` / `"air"`（07 篇 §6），实测 extras 已为 `sea`/`air` |
| 节点名唯一性无校验 | `glb._check_unique_names`（`build_glb` 开头）+ `check_rts` + `tests/test_assets.py:test_node_names_unique` |
| `--dirs` 旧实现仅允许 8/16/32 | 统一 `DIR_CHOICES = (4, 8, 16, 32, 64)`；`main._dirs_value` 非法值 `SystemExit` |
| 未知单位名直接抛 `KeyError` | `main.main` 记 `[??] … 未注册` 为失败并 `continue`，最终返回 1 |
| sprite 每个方向独立计算视窗 | `render_dirs` 两阶段：并集一次 `_lock_of`，所有方向共用（06 篇 §4.2） |
| `duration` 精度不一致 | 统一 `model.anim_extras` 的 `round(..., 3)`，GLB 与 meta.json 同源 |
| legacy 6 单位 loop 契约双份 | `Unit.loop_anims` + `units._legacy_unit` + `LEGACY_LOOP_ANIMS`，GLB extras 与 meta.json 逐字段一致 |
| 无贴图能力（P1） | `proc/texture.py` + `geom.Mesh.texture/uv_mode` + GLB 内嵌 PNG（`images/textures/samplers`）+ render 逐像素采样；`tools/demo_textured.py` 出对照图，Khronos 校验 errors=0 |
| 贴图路径无 z-buffer / 最近邻 / 无描边（P1.5） | `_draw_textured` 加逐像素 z-buffer、双线性 + mipmap、过深度测试的面描边；`SS_TEXTURED=2`，单 tile 约 3.7 s；`tests/test_texture.py` 有 z-buffer/采样回归 |
| 无骨骼蒙皮（P3） | `geom.Mesh.weights/joints` + `glb` 的 `skins/JOINTS_0/WEIGHTS_0/IBM` + `render._world_parts` 的 CPU LBS；演示 `skin_demo.py`（连续管 vs 刚性分段），Khronos 校验 errors=0 |
| 蒙皮未落到真实单位（P3 落地） | `skinned_units.py`：GI / 狗 的"刚性躯干 + 蒙皮腿"变体（根节点承载蒙皮、原根动画/刚性件挪到 `rig` 子节点），不注册进 59 单位；Khronos 0 error / 0 warning，原单位 golden 不变 |
| 蒙皮质量/性能（P3.5） | `skinning.py` 向量化 LBS + DQS（sprite 可选 `skinning_mode="dqs"`）；`ik.py` 脚部贴地 IK；蒙皮 UV 锚绑定姿势；`--jobs` 多进程出图（与单进程逐字节一致）；demo 见 `generated/p35/` |
| 手部/足部 IK 与更多单位蒙皮（P3.6） | 3D 两骨骼 IK（肩肘 3 自由度）实现 GI 双手握枪；腿加 ankle 骨 + planted-foot（支撑相不滑步、脚掌水平）+ rig 下沉；squid 6 触手连续蒙皮（12 joints）；三个变体 GLB Khronos 0/0 |
| 精确握把 / 三段触手 / 脚底双点（P3.7） | 枪节点 + `grip_rear/grip_front` 挂点直接作为手 IK 目标，hand 下加 3 根手指骨并在 Fire 收拢；squid 触手升为 arm→elbow→tip 三段（18 joints）带相位行波；脚掌改平底盒，支撑相脚跟/脚尖双点同时贴地（单测） |
| 武器独立动画 / 真实脚底 IK / 多骨触手（P3.8） | `gun` 节点独立做 Fire 后坐与 Reload 换弹（`mag` 弹匣），`bake_hand_ik_nodes` 按枪关键帧逐帧烘焙双手；鞋底 heel/toe 两点解脚掌俯仰（支撑相双点贴地，toe 骨摆动下压）；squid 每条触手 6 骨（36 joints）按骨序相位行波 |
| **CI 在 Ubuntu 上 golden 全红** | Windows/Linux `sin/cos` 差 1 ulp → GLB 字节漂移。`proc/dmath.py`（纯四则运算三角函数）+ `model.quantize()` 1e-6 量化；重新生成 59 GLB/golden；`tests/test_determinism.py` 用 1 ulp 扰动回归。另修 `tools/validate_glb.mjs` 的 ESM `require` 与 `.tools/node_modules` 解析 |

**仍成立的问题 / 风险**：

| # | 严重度 | 问题 | 位置 | 影响 | 修复 / 建议 |
|---|---|---|---|---|---|
| 1 | 低 | **legacy 6 单位不满足 RTS 三轨** | `units.py` | 保留 `Move/Run/Bomb/Launch/Land`，无 `finalize` 归一、无 `unit.meta` | 若要进正式管线：套 `rts.finalize` 风格后处理（改名 Move→Walk、补 Fire、加 meta）并重导 golden；当前设计上就隔离在 `generated/legacy/` |
| 2 | 低 | **painter 无 z-buffer** | `render._draw` | 深度交叉部件绘制顺序错误 | 建模避免穿插、拆小面片（06 篇 §3） |
| 3 | 低 | **同色重合顶点会被 weld 并平滑** | `glb._build_geom` | 两个贴合零件之间出现"连续曲面"的错觉/亮线 | 留 0.002–0.005 缝或换渐变近色（05 篇 §8.3） |
| 4 | 低 | **legacy `grizzly_tank` 的 `Move` 里有一条恒 0 的 `turret` 通道** | `units.build_grizzly_tank` 遗留 | 多 1 条 channel（≈8 字节），无害 | 删掉 `move["turret"] = {"ry": [(0,0),(0.7,0)]}`（属 legacy 的 `grizzly_tank`，不在 RA2 的 `ra2_allies_grizzly`；见 07 篇 §7.3） |
| 5 | 提示 | **`wedge(axis=...)` 参数无效** | `geom.wedge` | 误以为能转 | 用 `transformed(rot_deg=...)`；或删掉该死参数（会破坏调用方兼容，当前无人传） |
| 6 | 提示 | **开壳/偏心多体的朝外校准** | `geom.iter_world_faces` | `loft(arc=...)` 或 `merge` 后的多体可能整片翻向内侧 | 拆件/避免 arc 壳；或按子体分别 `_put`（03 篇 §3.2） |
| 7 | 提示 | **`render._bleed_rgb` 是出图瓶颈** | `render._bleed_rgb` | 顶点色路径单 tile 约 0.6 s；贴图路径单 tile 约 3.7 s（SS=2） | 减 `cell`/`SS`、只渲关键方向；P1.6 再做增量/并行 |
| 7b | 提示 | **贴图仍无透明混合 / 各向异性过滤** | `render._draw_textured` | 玻璃/火焰只能用不透明近似；极端斜视角轻微闪烁 | 材质系统扩展（alpha blend / depth sort）+ 更好的 mip 过滤（详见 06 篇 §5.5/§7） |
| 8 | 提示 | **`check_symmetry` 未知单位名直接 `KeyError`** | `check_symmetry.main` | 无友好提示（审计入口） | 传 `RA2_BUILDERS` 里存在的名字；或按 `main` 的方式先查表 |
| 9 | 提示 | **`--legacy` 时与 RA2 重名会拒绝启动** | `main._registry` | 当前两张表无交集，属保护 | 正常；新增 legacy 单位时避开 RA2 名字 |
| 10 | 提示 | **sprite 未全量生成** | `generated/sprites/` | 当前只有 `ra2_allies_grizzly`（32 向）；legacy 6 个有 32 向 | 需要时跑 `python -m proc.main`（约 22 分钟量级）；文档不要写死 sprite 数量 |

---

## 6. 故障树（症状 → 定位 → 修复）

### 6.1 "GLB 能打开但模型是黑/缺面"

```
1) sprite 里也缺面？
   ├─ 是 → 几何问题：朝外校准误判（开壳/merge 偏心）→ 03 篇 §3.2；拆件或避免 arc 壳
   └─ 否 → 导出问题：
       2) 检查 primitive 是否有 NORMAL/TEXCOORD_0（verify_glb 会拦）
       3) 检查该节点的材质：shiny=True 的件 metallic 0.55，暗环境下会偏黑 → 引擎光照是否够
       4) 检查节点 scale 是否为负（负缩放会翻转法线）→ 不要用负 scale，用 mirrored_z
```

### 6.2 "动画不播 / 播了没变化"

```
1) GLB 里有该 clip 吗？
   python -c "…print([a['name'] for a in j['animations']])"
   ├─ 没有 → unit.animations 里是空 spec（空 spec 不导出，05 篇 §5）
   └─ 有 ↓
2) clip 里有该节点的 channel 吗？
   ├─ 没有 → 通道写在了不存在的节点名上：sample_anim 静默忽略；走 finalize 的已在出口 ContractError，build_glb 的 _require 是第二道
   └─ 有 ↓
3) channel 的 target.node 指向哪个节点？名字是否重复（index_of 覆盖；_check_unique_names 已拦）
4) 关键帧值是否恒等（如 [(0,0),(0.7,0)]）→ 采样出常量
5) extras.duration 是否为 0 → 只有单帧且 t=0
```

### 6.3 "sprite 边缘有黑边/暗边"

```
1) 是否用 RGBA 直接 resize → 预乘 alpha 清零 bleed 色（06 篇 §5.2）
2) numpy 是否可用 → _bleed_rgb 抛 ImportError 会让整个渲染失败（不是静默）
3) alpha 与 RGB 是否分离缩放（rgb_s / a_s）
4) 引擎侧是否做了颜色键控（应只按 alpha 混合）
```

### 6.4 "换方向时模型抖动/大小跳"

```
1) render_dirs 是否走两阶段共享 lock（06 篇 §4.2；当前实现已共享，测试钉住 _lock_of 只调 1 次）
2) pivot 与底部对齐是否一致（meta.json pivot=[0.5,1.0] ↔ _lock_of 的 oy）
3) 引擎是否对每帧做了自己的紧包围盒裁剪（应使用 meta 的 cell/pivot）
4) 是否用了 --dirs 8 的图硬当 32 向用（方向数必须与引擎期望一致）
```

### 6.5 "引擎里滑步/步频不对"

```
1) Walk 是否被 rts.normalize_walk 归一（duration 必须 0.7）
2) extras.walkCycleDistance 是否存在（air/sea 没有，速率应固定 1.0）
3) rate = speed / (cycleDistance / duration) 是否按 02 篇 §5.3 计算
4) 改过 speed 却没重导 → meta 与 GLB 的 extras 不一致
5) legacy 单位是否被误当 RA2 播放（先看 meta.rtsCompliant）
```

### 6.6 "构建失败：超 uint16 上限 / 矩阵奇异 / 动画数不符"

| 报错 | 修复 |
|---|---|
| `GLBError: weld 后顶点 N 超 uint16 上限（65535）` | 降 `segments`/`rings`；拆节点；或改 uint32 索引（05 篇 §8.2） |
| `GLBError: 矩阵奇异：节点 scale 含 0` | 某节点静态 `scale` 含 0；动画里的 0 用 `0.001` 代替 |
| `GLBError: 动画数 N != 期望 M` | `expect_anims` 必须是"非空 clip 数"：`sum(1 for a in anims.values() if a)` |
| `ContractError: … 旧轮命名 wl0` | 改成 `wheel_l0`（`check_rts` 拦的） |
| `ContractError: … 缺动画轨 {'Walk'}` | 用 `finalize` 出口；或显式 `"Walk": {}` |
| `ContractError: … 节点名重复` | 改名（`wheel_l0` / `leg_l` 等唯一命名） |
| `ContractError: … meta.unitType 非法` | 出口传 `unit_type=`（合法值见 `rts.UNIT_TYPES`） |
| `RenderError: 无可见面` | 空 Unit 或朝外校准把所有面剔掉；检查几何 |

### 6.7 "sprite 文件数不对"

```
1) --dirs 与引擎期望是否一致（4/8/16/32/64）
2) 目录里是否混着旧宽度命名（dir_0 与 dir_00 并存）→ 删目录重跑（main 会清 dir_*.png）
3) 32 向降采到 8 向是否用"取偶数下标"（02 篇 §2.2），而不是重新按 45° 采样
```

---

## 7. 改动影响矩阵（提交前自查）

| 你改了 | 必须重跑 | 受影响的产物 |
|---|---|---|
| `ra2_units.py` 某个 `build_*` | `build_ra2 <unit>` + `main <unit>` + 测试（golden 会变） | 该单位的 GLB + sprite + meta |
| `units.py` 的 `_put/_hang/_aim_rot/_ik_pose` | 全部 | 所有单位（`_put/_c` 被 `ra2_units` 复用） |
| `units.py` 的 legacy 单位 | `main --legacy` | `generated/legacy/` 下的 GLB/sprite/meta（不影响 RA2 golden） |
| `geom.py` 任一原语 / 共享面内核 | 全部 | 所有单位 |
| `model.py`（`mat_trs`/`euler_to_quat`/`sample_anim`/`anim_extras`） | **全部** | 全部 GLB + 全部 sprite（旋转约定/动画采样/extras 变了） |
| `rts.py`（三轨/归一/推断/速率表） | `build_ra2` + `main` 全部 | 全部 RA2 GLB extras + meta.json（推断/时长变化） |
| `glb.py`（UV_SCALE/smooth_deg/材质/weld/对齐/缓存） | `build_ra2` 全部 | 全部 GLB（字节全变） |
| `render.py`（CAM/光照/pad/SS/方向数/bleed） | `main` 全部 | 全部 sprite + sheet + anim |
| `main.py`（`_meta_of`/命名/CLI/隔离） | `main` 全部 | 全部 meta.json + sprite 命名/目录 |
| `build_ra2.py`（`check_rts`） | `build_ra2` 全部 | 门禁结论（不改变产物字节） |
| `build_ra2.py` / `main.py` 的产物路径 | 对应入口 | 产物位置（如 `generated/legacy/`） |

---

## 8. 验收 checklist（以自动化测试为主）

```powershell
# 1) 单元测试 + golden 基线（56 个 case，约 13–18 s；最优先）
python -m unittest discover -s tests -t .

# 2) 结构 + RTS 合规门禁（三轨/节点名唯一/unitType/旧轮命名/GLB 结构）
python -m proc.build_ra2                     # 期望：ok=59 fail=0，退出码 0

# 3) 对称审计
python -m proc.check_symmetry                # 期望：0/59 个单位存在非预期 z 不对称

# 4) 产物一致性（可选；若只改了 GLB，可跳过 4/5）
python -m proc.main                          # 期望：59 个 [GLB] + [SPR] 行（全量 32 向约 22 分钟）

# 5) 抽查单个单位的 GLB 头与 extras
python -c "import json,struct;b=open('generated/glb/ra2_allies_grizzly.glb','rb').read();n=struct.unpack('<I',b[12:16])[0];j=json.loads(b[20:20+n]);print(j['extras'],[a['name'] for a in j['animations']],len(j['nodes']))"

# 6) 视觉抽查（序列图 + 方向表）
python -m proc.main ra2_allies_grizzly --dirs 8 --anim
#    看 generated/anim/ra2_allies_grizzly_Walk.png 与 sprites/ra2_allies_grizzly_sheet.png

# 7) 可选外部校验（需自备 node/npm）
node tools/validate_glb.mjs                  # 期望：validated 65 files, errors=0
```

自动化测试覆盖（`tests/` 56 case）：

| 文件 | 覆盖 |
|---|---|
| `test_model.py` | `mat_trs`/`euler_to_quat` 同构、`_lerp_keys` clamp、`anim_extras` 单源、`sample_anim` 基础 TRS |
| `test_geom.py` | 8 原语闭合性/朝外法线、`loft(arc)` 开壳、`mirrored_z`、`iter_faces` 变换、Newell 正交 |
| `test_assets.py` | 59 个 RA2 单位三轨、Walk 0.7s、meta 合法、节点名唯一、类型覆盖（含 squid/drone）、旧轮命名 |
| `test_glb.py` | 全部 GLB 门禁、4 字节对齐、轮子几何共享、必需属性、extras==meta、`-O` 门禁仍 raise、golden 哈希、`generated/` 与 builder 一致 |
| `test_render.py` | `validate_dirs`、共享 lock（1 次）、`_world_parts` 1 次、确定性、空 Unit `RenderError`、bleed 逐位等价 |
| `test_pipeline.py` | 注册表隔离、`_parse_args`、meta 与 GLB extras 同源（RA2+legacy）、CLI 端到端、legacy 隔离、未知单位失败 |

人工验收要点（按优先级）：

1. **姿态**：头和武器朝向 +x；车轮/履带在 -z/+z 正确两侧；炮塔不在车体里；
2. **动画**：轮子朝前滚（`rz` 递减）；腿反相；开火后坐末帧归零；Idle 不摇炮塔；
3. **sprite**：无黑边、无缺面、底部触地线一致、方向间无缩放跳变；
4. **元数据**：类型/速度/循环与设计一致（`squid`=`sea`、`terror_drone`=`air` 已修复，不再需要人工核对误判）。

---

## 9. 维护约定

- **单一出口**：任何 `build_ra2_*` 必须 `return finalize(...)`（`_simple_infantry`/`_dog` 内部已出口）。绕过它 = 放弃三轨/归一/meta，`build_ra2` 会失败。
- **命名即契约**：节点名（02 篇 §3）是被引擎、烘焙、类型推断三方消费的接口，改名属于**破坏性变更**，需同步引擎与文档。
- **特例走参数**：类型推断不准时传 `finalize(..., unit_type=...)`，**不要**往 `rts.infer_unit_type` 的关键词表里塞单位名（squid/drone 就是这么修的）；速度/周期特例用 `speed=` / `cycle=`。
- **契约只改一处**：三轨/归一/loop 集合/`anim_extras` 都是单源（`rts.py` / `model.py`）；改契约后必须跑测试并重算 golden。
- **golden 更新流程**（`tests/golden/glb_sha256.json`，59 条）：
  1. `python -m proc.build_ra2` 确认 59 个 GLB 能重新生成且门禁全绿；
  2. 用 `tests/README.md` 里的一行脚本重算 sha256 基线；
  3. `python -m unittest tests.test_glb -v` 确认新基线全绿；
  4. 提交信息里写明"几何/动画确实变化"的原因（纯重构不应改 golden）。
- **`-O` 门禁回归**：`tests/test_glb.py:test_verification_survives_python_optimized_mode` 用 `python -O` 子进程验证 `verify_glb` 在断言被剥离时仍 `raise GLBError`；改门禁后必须保留它。
- **文档同步**：改了原语 → 03 篇；改了节点/元数据/契约 → 02 篇；改了导出 → 05 篇；改了渲染 → 06 篇；加了单位 → 07 篇清单表；改了 CLI/产物 → 08 篇；改了测试/验收 → 本篇。
- **产物入库**：`generated/` 是确定性输出，入库才能用 `git diff` 做二进制回归；全量重导出的提交请在信息里标注。legacy 产物在 `generated/legacy/`，与 RA2 隔离。
