# proc — 程序化 RTS 资产管线（技术文档）

> **算法一句话**：拿 `units/` 里的单位照片当造型参照，用 `proc/` 这套几何体拼装路线（`box/cylinder/frustum/wedge/uv_sphere/loft/prism/hexa`）把每个单位**逐个手工建模**成一个 `Node` 树，再手写成 GLB 二进制，**输出到 `generated/glb/<照片名>.glb`**。
>
> 没有外部资源、没有贴图、没有第三方 3D 库：几何是手写的凸多面体，GLB 是手写的二进制封装，sprite 是手写的 painter 软光栅（GLB 的附属产物）。

### 主流程（这就是全部算法）

```
units/<照片名>.png  ──人工看图──►  拆部件（车体/炮塔/轮/头/腿/翼…）
                                   │ 选原语 + 量尺寸 + 摆位（格≈米）
                                   ▼
                    ra2_units.build_<照片名>()  →  Node 树 + 动画 spec
                                   │ _finalize(): 三轨 Idle/Walk/Fire + meta
                                   ▼
                    glb.build_glb()  ──►  generated/glb/<照片名>.glb
                                   │（同一 Unit 实例，可选旁路）
                                   ├──►  generated/sprites/<照片名>/dir_NN.png + meta.json
                                   └──►  generated/anim/<照片名>_<Clip>.png（--anim）
```

- **照片名 = 单位名 = GLB 文件名**：`ra2_units.py` 里 `def build_ra2_allies_grizzly()` 对应 `units/ra2_allies_grizzly.*` 与 `generated/glb/ra2_allies_grizzly.glb`。注册靠 `globals()` 前缀扫描，没有手工注册表。
- 照片**只作造型参照**（轮廓比例、部件构成、涂装配色），不做像素级贴图/描摹；代码里没有任何图片读取路径，`proc/` 的输入是纯代码。
- `units/` 照片目录属于建模时的外部参考物料，**当前仓库未包含**；缺照片不影响构建（构建只读代码），但新增单位时必须有照片才能定比例与配色。

本目录文档面向"要直接改代码/加单位"的读者。每篇都可独立阅读，但推荐按顺序过一遍 01→03。

---

## 文档索引

| 文件 | 内容 | 何时读 |
|---|---|---|
| [01-architecture.md](01-architecture.md) | 模块分层、数据流、依赖关系、关键设计决策与不变量 | 第一次接触本项目 |
| [02-coordinates-and-contract.md](02-coordinates-and-contract.md) | 坐标系/朝向/节点命名/动画三轨/extras 契约、引擎侧换算公式 | 要接引擎、要定命名 |
| [03-geometry-primitives.md](03-geometry-primitives.md) | `geom.py` 8 种原语的顶点与面表、环绕序与法线数学、镜像/变换/合并、常见陷阱 | 要拼新形体 |
| [04-model-animation.md](04-model-animation.md) | `Node`/`Unit` 树、矩阵与四元数约定、动画通道语义与采样、IK 与朝向助手 | 要做动画/摆姿 |
| [05-glb-export.md](05-glb-export.md) | GLB 二进制布局、weld、auto-smooth、三平面 UV、静态烘焙、primitive 共享、动画合并、`verify_glb` 断言 | 要改导出器/查 loader 问题 |
| [06-sprite-renderer.md](06-sprite-renderer.md) | 投影与光照推导、painter 排序、超采样、RGB bleed、premultiplied alpha 陷阱、视窗锁定、拼板 | 要改渲染/查暗边与抖动 |
| [07-unit-library.md](07-unit-library.md) | 59 个 RA2 单位 + 6 个 legacy 单位的建模配方、参数表、实际导出元数据全表 | 要建同类型单位 |
| [08-pipeline-and-cli.md](08-pipeline-and-cli.md) | `python -m proc.main` / `build_ra2` / `check_symmetry` 用法、产物目录结构、`meta.json` schema、性能 | 要跑批/接 CI |
| [09-extension-and-qa.md](09-extension-and-qa.md) | 新增单位 checklist、可复制模板、故障树、已知问题与修复建议 | 要动手加东西 |

---

## 快速开始

```powershell
cd E:\softwareproject\redelert-assets

# 全量：GLB + 32 向 sprite + meta.json（59 个 RA2 单位）
python -m proc.main

# 单个单位，16 向，并额外输出动画序列图
python -m proc.main ra2_allies_grizzly ra2_soviet_kirov --dirs 16 --anim

# 只出 GLB（带 RTS 合规门禁：Idle/Walk/Fire 三轨 + wheel_*/turret 命名）
python -m proc.build_ra2
python -m proc.build_ra2 ra2_soviet_apocalypse

# z 镜像对称审计（几何手拼最容易犯的错）
python -m proc.check_symmetry

# 追加导出 6 个早期的 legacy 单位（grizzly_tank / attack_dog / gi_soldier / intruder / howitzer / carrier）
python -m proc.main --legacy
```

依赖：Python 3.8+、`Pillow`（渲染必需）、`numpy`（仅在 RGB bleed 里用到，缺失会在 `_bleed_rgb` 里 ImportError）。

---

## 仓库结构

```
redelert-assets/
├─ units/                       # 【外部参考】单位照片，命名 = 单位名（当前仓库未包含）
├─ proc/                        # 生成器源码（本目录）
│  ├─ __init__.py               # 全局约定速查（坐标/命名/播放速率/sprites/几何）—— 改代码前先读
│  ├─ geom.py        (163 行)   # 几何原语：box/cylinder/frustum/wedge/uv_sphere/loft/prism/hexa + 变换/镜像/合并
│  ├─ model.py       (175 行)   # 节点树 Node/Unit、4x4 矩阵、四元数、动画采样与时长
│  ├─ units.py       (485 行)   # 6 个写实比例 legacy 单位 + 通用建模助手(_put/_hang/_aim_rot/_ik_pose)
│  ├─ ra2_units.py   (1083 行)  # 59 个 RA2 单位 + 通用零件(_tracked_hull/_wheel_row/_turret_node…)
│  ├─ glb.py         (503 行)   # GLB 导出：weld/auto-smooth/三平面UV/静态烘焙/动画通道合并/verify_glb
│  ├─ render.py      (235 行)   # 斜轴软光栅：投影/光照/painter/超采样/RGB bleed/拼板
│  ├─ main.py        (112 行)   # 批处理入口：GLB + N 向 sprite + meta.json (+ --anim 序列图)
│  ├─ build_ra2.py   (63 行)    # 只出 GLB 的入口 + RTS 合规门禁 check_rts
│  ├─ check_symmetry.py (92 行) # z=0 镜像对称审计
│  └─ docs/                     # ← 本目录
└─ generated/                   # 产物（不入库时可整目录删）
   ├─ glb/<unit>.glb            # ★主产物：65 个（59 RA2 + 6 legacy），7–246 KB
   ├─ sprites/<unit>/dir_NN.png # RGBA 透明底，512×512，dir 数与 --dirs 一致
   ├─ sprites/<unit>/meta.json  # 与 GLB extras 同源
   ├─ sprites/<unit>_sheet.png  # 拼板（8 向 4列 / 16·32 向 8列）
   └─ anim/<unit>_<Anim>.png    # 仅 --anim 时生成，6 帧序列图
```

`generated/` 下的 `samples/`、`smoke/`、`smoke_out/`、`verify/`、`smoke_sheet.png` 是历史冒烟测试残留，**不参与构建**，可安全删除。

---

## 术语表

| 术语 | 含义 |
|---|---|
| **格 / cell** | 长度单位，1 格 ≈ 1 米。GLB 直接以米为单位，不做缩放。 |
| **unitType** | `infantry` / `dog` / `tracked` / `wheeled` / `air` / `sea` / `building`，决定引擎动画速率与 UI 归类。 |
| **动画三轨** | `Idle` / `Walk` / `Fire`。空 spec（如建筑 `Walk={}`）**不导出 clip**。 |
| **cycleDistance** | Walk 一个循环对应的位移（格）。和 `duration` 一起决定播放速率。 |
| **part** | `Node.parts` 里的 `(Mesh, color, shiny)`。同一节点的多个 part 在导出时按材质分组、与兄弟节点静态几何一起烘焙合并。 |
| **烘焙（bake）** | 把"无动画节点"的几何变换到最近可动祖先的局部空间，减少节点数与 drawcall。 |
| **primitive 共享** | 导出器按几何字节哈希缓存 glTF primitive，同形轮子只存一份 accessor。 |
| **方向密度同源** | 32 向取偶数下标 = 16 向；再取偶数 = 8 向。三层可混用而不错位。 |
| **ok/ASYM** | `check_symmetry` 的结论标记，ASYM = 存在非白名单的 z 单侧几何。 |

---

## 必须记住的 12 条不变量

这些是代码里用断言、循环或"约定"隐含保证的东西。改动时破坏了它们，产物会在引擎里静默出错。

1. **y-up，+x 是模型前方**；`+z` 是模型**左侧**（面向 +x 时）。`wheel_l*` 在 +z、`wheel_r*` 在 -z。
2. 长度参数一律是**全长**，不是半径（`box(size)`、`cylinder(radius, height)` 例外：cylinder 第一个参数就是半径）。
3. `Mesh.faces` 的环绕序**从外侧看逆时针**；但导出/渲染都会用「面心 − mesh 顶点均值中心」做朝向校准并自动翻转，所以**轻微写错不致命**（但对非凸/开壳 mesh 可能翻错，见 03 篇）。
4. `mat_trs` 的旋转顺序是 **Rz·Ry·Rx**（先 x，后 y，再 z）；`euler_to_quat` 必须与之同构：`q = qz⊗qy⊗qx`。二者不一致 → GLB 与 sprite 姿态不符。
5. GLB 里**同一节点同一 path 只允许一条 channel**；`rx/ry/rz` 必须先合成为单条 quaternion，`tx/ty/tz` 合成为单条 translation（`verify_glb` 有断言）。
6. 任何 primitive 必须带 `NORMAL` 与 `TEXCOORD_0`（引擎着色与贴图依赖，`verify_glb` 断言）。
7. `POSITION` accessor 必须带 `min`/`max`（缺了部分 loader 会直接拒绝）。
8. 单 mesh **顶点数 < 65535**（索引是 uint16，`_build_geom` 有 assert）。
9. Walk 全通道统一 **0.7 s/循环**（`_normalize_walk`），否则不同单位/不同通道会滑步。
10. Idle **不允许驱动 `turret`**（炮塔朝向归引擎索敌）；`_turret_idle()` 是唯一正确的 Idle 写法。
11. sprite 必须 **RGBA 透明底 + RGB bleed + RGB/alpha 分离缩放**，否则缩放后出现黑边（06 篇有原理）。
12. 新单位命名 `build_<照片名>`（`ra2_units.py` 里 `RA2_BUILDERS` 靠 `globals()` 前缀扫描自动注册，**没有手工注册表**）。

---

## 产物实测快照（供回归比对）

对 `generated/glb` 全量实测（65 个 GLB、1061 个 primitive）：

| 指标 | 值 |
|---|---|
| 文件大小 | 7 KB（`ra2_soviet_wall` 级）– 246 KB（`carrier`） |
| 节点数 | 1–22（`ra2_allies_grizzly` 22：hull + 14 负重轮 + 4 惰/主轮 + turret + barrel + antenna） |
| 顶点数（单文件总和） | 最大 6174（legacy `grizzly_tank`），RA2 最大 3774（`carrier`） |
| 三角面（单文件总和） | 最大 3668（`grizzly_tank`） |
| 动画 clip 组合 | `Idle/Walk/Fire` ×46、`Idle/Fire` ×7、`Fire` ×5、`Walk/Fire` ×2、legacy 各自命名（`Idle/Move`、`Idle/Run`、`Idle/Bomb`、`Idle/Launch/Land`、`Idle/Walk`、`Idle/Fire`） |
| bufferView 4 字节对齐 | 65/65 全部对齐（依赖索引数为偶，见 05 篇风险项） |

示例（`ra2_allies_grizzly.glb`）：

```
nodes=22  meshes=22  primitives=40  accessors=90  bufferViews=90
extras={"unitType":"tracked","speed":3.2,"walkCycleDistance":1.26}
Idle: channels=3  duration=4.0  loop=true
Walk: channels=19 duration=0.7  loop=true  cycleDistance=1.26
Fire: channels=3  duration=0.3  loop=false
materials: matte(metallic 0.0, roughness 0.92) | shiny(metallic 0.55, roughness 0.28)
```
