# 09 · 扩展、验收与已知问题

本篇是"动手改"的部分：加一个单位、加一个原语、加一条动画、修一个 bug，以及出问题时的故障树。

---

## 1. 新增一个单位（照片 → GLB）的 12 步

以 `units/ra2_soviet_rhino.png` 为例。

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

按"大 → 小"顺序：车体 `frustum` → 斜甲 `wedge` → 履带/轮（用 `_tracked_hull`）→ 炮塔 `_turret_node` → 炮管 `_barrel` → 细节（舱盖、瞄镜、储物箱、天线）。

### Step 7 写动画

```python
anims = {
    "Idle": _turret_idle("hull", {"barrel": {"rz": [(0,0),(2.5,-1.5),(5,0)]}}),
    "Move": {"hull": {"ty": [(0,0),(0.18,0.025),(0.36,0)]}, **_spin_anim(wheels)},
}
```

`Fire` 不用写（`_fire_auto` 自动补）。`Move` 会被 `_finalize` 改名 `Walk` 并归一 0.7 s。

### Step 8 出口

```python
return _finalize("ra2_soviet_rhino", root, anims)
```

### Step 9 GLB 门禁

```powershell
python -m proc.build_ra2 ra2_soviet_rhino
# 期望：[OK] ra2_soviet_rhino.glb  …  anims=['Idle','Walk','Fire']  wheel_*=1 turret=1
```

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
python -m proc.build_ra2          # 全部（约 1 分钟）
python -m proc.check_symmetry     # 全部
```

把新单位补进 07 篇 §7 的清单表（值从 GLB 里读，不要手猜）：

```powershell
python -c "import json,struct,sys;b=open('generated/glb/ra2_soviet_rhino.glb','rb').read();n=struct.unpack('<I',b[12:16])[0];j=json.loads(b[20:20+n]);print(j['extras'],len(j['nodes']))"
```

---

## 2. 可复制模板（六类）

### 2.1 履带战斗车辆

```python
def build_ra2_<faction>_<unit>():
    root, wheels = _tracked_hull(3.35, 1.62, 0.5, S_BODY, S_DARK)
    t = _turret_node(root, (0.1, 1.0, 0), (1.65, 1.4), 0.55, S_BODY)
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
        "Move": {"hull": {"ty": [(0,0),(0.18,0.025),(0.36,0)]}, **_spin_anim(wheels)},
    }
    return _finalize("ra2_<faction>_<unit>", root, anims)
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
    return _finalize("ra2_<faction>_<unit>", root, anims)
```

⚠️ 轮式**不能有** `wheel_idler*`（否则 `_infer_meta` 判为 tracked）。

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
    return _finalize("ra2_<faction>_<unit>", root, anims)
```

单位名必须含 air 关键词（`black_eagle`/`harrier`/`mig`/`kirov`/`nighthawk`）**或**有 `rotor` 节点，否则判 `building`。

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
    return _finalize("ra2_<faction>_<unit>", root, anims)
```

名字必须含 `sub`/`dreadnought`/`carrier`/`destroyer`/`sea_scorpion`，否则判 `building`。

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
    return _finalize("ra2_<faction>_<unit>", root, anims)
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

需要自定义姿态/IK 时抄 `build_gi_soldier`（`_ik_pose` + `_hang` + `_aim_x_rot`）。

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

需要同时改 4 处，漏一处就会不一致：

| # | 位置 | 改动 |
|---|---|---|
| 1 | `ra2_units._finalize` | `a.setdefault("Die", {...})`（可选） |
| 2 | `glb.build_glb` 的 `extras` | `loop` 判定加入/排除 `Die`（一次性动画应为 `False`） |
| 3 | `main._meta_of` | 同上，`loop` 判定保持一致 |
| 4 | `build_ra2.check_rts` | 若 `Die` 变成必备轨，加入 `need` 集合并更新 `expect_anims` 的调用方注释 |

不要在 `glb.py` 里给 clip 名写死分支（除了 `Walk` 的 `cycleDistance`），否则 `meta.json` 与 GLB 会漂移。

### 4.3 新增可动部件（会被引擎读的）

| 新部件 | 必须同步 |
|---|---|
| 新的轮组 | 命名 `wheel_*`；`_infer_meta` 的 tracked/wheeled 判定依赖前缀 |
| 新的炮塔 | 名字必须 `turret` 且每单位一个 |
| 新的武器管 | `barrel` / `barrel<N>`；`_fire_auto` 用 `startswith("barrel")` |
| 新的腿/臂 | `leg_l/leg_r`、`arm_l/arm_r`（狗：`leg_fl/fr/bl/br`） |
| 新的旋翼 | 名字含 `rotor`（air 判定） |

---

## 5. 已知问题与修复建议（按严重度）

| # | 严重度 | 问题 | 位置 | 影响 | 修复 |
|---|---|---|---|---|---|
| 1 | 中 | **bufferView 未显式 4 字节对齐** | `glb.add_view` | 索引数为奇数时，后续 float 视图偏移不是 4 的倍数，违反 accessor 对齐规则（实测 65/65 未触发，因索引数恒偶） | 在 `add_view` 里先 `bin_data.extend(b"\0" * (-len(bin_data) % 4))`（05 篇 §8.1） |
| 2 | 中 | **`squid` / `terror_drone` 元数据误判为 `building`**（speed 0） | `ra2_units._infer_meta` | 引擎会把它们当建筑，不移动/不归类 | 在 air/sea 关键词表里加 `"squid"` / `"terror_drone"`（07 篇 §6） |
| 3 | 中 | **节点名唯一性无校验** | `glb.build_glb` | 重名 → `index_of` 覆盖 → 动画打到错误节点、`find()` 取第一个；静默出错 | `assert len({n.name for n in nodes}) == len(nodes), "节点名重复"` |
| 4 | 低 | **legacy 6 单位不满足 RTS 三轨** | `units.py` | `Move/Run/Bomb/Launch/Land` 命名，无 `_normalize_walk`，无 `speed/cycleDistance` | 若要进正式管线：给它们套 `_finalize` 风格后处理（改名 Move→Walk、补 Fire、加 meta） |
| 5 | 低 | **sprite 每个方向独立计算视窗** | `render.render_dirs` | 换向时模型轻微缩放跳动 | 改成全局 lock（06 篇 §4.2 代码片段） |
| 6 | 低 | **painter 无 z-buffer** | `render._draw` | 深度交叉部件绘制顺序错误 | 建模避免穿插、拆小面片（06 篇 §3） |
| 7 | 低 | **同色重合顶点会被 weld 并平滑** | `glb._build_geom` | 两个贴合零件之间出现"连续曲面"的错觉/亮线 | 留 0.002–0.005 缝或换渐变近色（05 篇 §8.3） |
| 8 | 低 | **`--dirs` 只允许 8/16/32** | `main._parse_dirs` | 想用 12/24 向会被拒 | 放开校验并同步引擎密度映射（`render_dirs` 本身支持 4–64） |
| 9 | 低 | **未知单位名直接抛 `KeyError`** | `main.main` | 无友好提示 | 包一层 `if name not in registry: print("[??]…"); continue` |
| 10 | 低 | **`ra2_allies_grizzly` 的 Walk 里有一条恒 0 的 `turret` 通道** | `units.build_grizzly_tank` 遗留 | 多 1 条 channel（≈8 字节），无害 | 删掉 `move["turret"] = {"ry": [(0,0),(0.7,0)]}` |
| 11 | 提示 | **`wedge(axis=...)` 参数无效** | `geom.wedge` | 误以为能转 | 用 `transformed(rot_deg=...)`；或删掉该死参数（会破坏调用方兼容，当前无人传） |
| 12 | 提示 | **`duration` 精度不一致** | `main._meta_of` 用 `round(...,3)`，GLB 用原值 | 极端浮点下字符串不同（数值等价） | 两边统一 `round(...,3)` |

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
   ├─ 没有 → 通道写在了不存在的节点名上：sample_anim 静默忽略，build_glb 的 find() 会 KeyError
   └─ 有 ↓
3) channel 的 target.node 指向哪个节点？名字是否重复（index_of 覆盖）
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
1) render_dirs 每方向独立 lock → 06 篇 §4.2（改全局 lock）
2) pivot 与底部对齐是否一致（meta.json pivot=[0.5,1.0] ↔ _lock_of 的 oy）
3) 引擎是否对每帧做了自己的紧包围盒裁剪（应使用 meta 的 cell/pivot）
```

### 6.5 "引擎里滑步/步频不对"

```
1) Walk 是否被 _normalize_walk 归一（duration 必须 0.7）
2) extras.walkCycleDistance 是否存在（air/sea 没有，速率应固定 1.0）
3) rate = speed / (cycleDistance / duration) 是否按 02 篇 §5.3 计算
4) 改过 speed 却没重导 → meta 与 GLB 的 extras 不一致
```

### 6.6 "构建失败：超 uint16 上限 / 矩阵奇异 / 动画数不符"

| 报错 | 修复 |
|---|---|
| `weld 后顶点 N 超 uint16 上限` | 降 `segments`/`rings`；拆节点；或改 uint32 索引（05 篇 §8.2） |
| `矩阵奇异` | 某节点静态 `scale` 含 0；动画里的 0 用 `0.001` 代替 |
| `动画数 N != M` | `expect_anims` 必须是"非空 clip 数"：`sum(1 for a in anims.values() if a)` |
| `旧轮命名 wl0` | 改成 `wheel_l0`（`check_rts` 拦的） |
| `缺动画轨 {'Walk'}` | 用 `_finalize` 出口；或显式 `"Walk": {}` |

### 6.7 "sprite 文件数不对"

```
1) --dirs 与引擎期望是否一致（8/16/32）
2) 目录里是否混着旧宽度命名（dir_0 与 dir_00 并存）→ 删目录重跑（main 会清 dir_*.png）
3) 32 向降采到 8 向是否用"取偶数下标"（02 篇 §2.2），而不是重新按 45° 采样
```

---

## 7. 改动影响矩阵（提交前自查）

| 你改了 | 必须重跑 | 受影响的产物 |
|---|---|---|
| `ra2_units.py` 某个 `build_*` | `build_ra2 <unit>` + `main <unit>` | 该单位的 GLB + sprite + meta |
| `units.py` 的 `_put/_hang/_aim_rot/_ik_pose` | 全部 | 所有单位 |
| `geom.py` 任一原语 | 全部 | 所有单位 |
| `model.py`（`mat_trs`/`euler_to_quat`/`sample_anim`） | **全部** | 全部 GLB + 全部 sprite（旋转约定变了） |
| `glb.py`（UV_SCALE/smooth_deg/材质/weld） | `build_ra2` 全部 | 全部 GLB（字节全变） |
| `render.py`（CAM/光照/pad/SS） | `main` 全部 | 全部 sprite + sheet + anim |
| `main.py`（`_meta_of`/命名） | `main` 全部 | 全部 meta.json + sprite 命名 |
| `_SPEED` / `_CYCLE` | `build_ra2` + `main` 全部 | 全部 GLB extras + 全部 meta.json |
| `_infer_meta` 判定顺序 | 全部 | 受影响单位的 `unitType/speed`（GLB + meta） |
| `_finalize`（归一/补轨） | 全部 | 全部 RA2 GLB + meta |

---

## 8. 验收 checklist（每个改动都要过）

```powershell
# 1) 结构 + 合规
python -m proc.build_ra2                     # 期望：ok=59 fail=0，退出码 0

# 2) 对称
python -m proc.check_symmetry                # 期望：0/59 个单位存在非预期 z 不对称

# 3) 产物
python -m proc.main                          # 期望：59 个 [GLB] + [SPR] 行

# 4) 抽查单个单位的 GLB 头与 extras
python -c "import json,struct;b=open('generated/glb/ra2_allies_grizzly.glb','rb').read();n=struct.unpack('<I',b[12:16])[0];j=json.loads(b[20:20+n]);print(j['extras'],[a['name'] for a in j['animations']],len(j['nodes']))"

# 5) 视觉抽查（序列图 + 方向表）
python -m proc.main ra2_allies_grizzly --dirs 8 --anim
#    看 generated/anim/ra2_allies_grizzly_Walk.png 与 sprites/ra2_allies_grizzly_sheet.png
```

人工验收要点（按优先级）：

1. **姿态**：头和武器朝向 +x；车轮/履带在 -z/+z 正确两侧；炮塔不在车体里；
2. **动画**：轮子朝前滚（`rz` 递减）；腿反相；开火后坐末帧归零；Idle 不摇炮塔；
3. **sprite**：无黑边、无缺面、底部触地线一致、32 向连续无跳变；
4. **元数据**：类型/速度/循环与设计一致（尤其 squid/drone 两个已知误判）。

---

## 9. 维护约定

- **单一出口**：任何 `build_ra2_*` 必须 `return _finalize(...)`（`_simple_infantry`/`_dog` 内部已出口）。绕过它 = 放弃三轨/归一/meta，`build_ra2` 会失败。
- **命名即契约**：节点名（§02 篇 §3）是被引擎、烘焙、类型推断三方消费的接口，改名属于**破坏性变更**，需同步引擎与文档。
- **约定优于配置**：不要给建模函数加参数来"配置类型/速度"，那会让 `_infer_meta` 与参数双轨。需要特例就在 `_infer_meta` 里加关键词。
- **文档同步**：改了原语 → 03 篇；改了节点/元数据 → 02 篇；改了导出 → 05 篇；改了渲染 → 06 篇；加了单位 → 07 篇清单表；改了 CLI/产物 → 08 篇。
- **产物入库**：`generated/` 是确定性输出，入库才能用 `git diff` 做二进制回归；全量重导出的提交请在信息里标注。
