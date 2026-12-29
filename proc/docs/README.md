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
                                   │ rts.finalize(): 三轨补全 + Walk 归一到 0.7 s
                                   │                 + meta 推断 / unit_type 覆盖
                                   │                 + 通道引用校验
                                   ▼
                    glb.build_glb()  ──►  generated/glb/<照片名>.glb
                                   │（同一 Unit 实例，可选旁路）
                                   ├──►  generated/sprites/<照片名>/dir_NN.png + meta.json
                                   └──►  generated/anim/<照片名>_<Clip>.png（--anim）
                    legacy 6 个单位 ──►  generated/legacy/{glb,sprites,anim}/
```

- **照片名 = 单位名 = GLB 文件名**：`ra2_units.py` 里 `def build_ra2_allies_grizzly()` 对应 `units/ra2_allies_grizzly.*` 与 `generated/glb/ra2_allies_grizzly.glb`。注册靠 `globals()` 前缀扫描（`ra2_units._lazy_all`），没有手工注册表。
- **RTS 接入契约只有一份实现**（`proc/rts.py`）：三轨补全、Walk 归一、Fire 自动生成、`meta` 推断/覆盖、动画通道引用校验全在 `rts.finalize()`；`ra2_units.py` 顶部 `from .rts import finalize`，59 个出口一律 `return finalize(...)`。
- **GLB 与 sprite 共用同一个 `Unit` 实例**，`meta` 与 clip extras 由同一处（`rts.infer_meta` + `model.anim_extras`）产出；clip extras 的 `loop` 集合来自 `Unit.loop_anims`（默认 `LOOP_ANIM_NAMES`，legacy 用 `LEGACY_LOOP_ANIMS`），所以**两条产物的 extras 对 RA2 与 legacy 都逐字段一致**，不存在"两套元数据各自演化"。
- 照片**只作造型参照**（轮廓比例、部件构成、涂装配色），不做像素级贴图/描摹；代码里没有任何图片读取路径，`proc/` 的输入是纯代码。
- `units/` 照片目录属于建模时的**外部输入**，**当前仓库与工作区都没有**；缺照片不影响构建（构建只读代码），但新增单位时必须有照片才能定比例与配色。
- **legacy 与 RA2 物理隔离**：6 个写实比例 legacy 单位只在 `--legacy` 时导出，产物落到 `generated/legacy/` 下（`glb/`、`sprites/`、`anim/` 都隔离），`meta.json` 带 `"rtsCompliant": false`；`--legacy` 时若与 RA2 单位重名会直接拒绝启动。

本目录文档面向"要直接改代码/加单位"的读者。每篇都可独立阅读，但推荐按顺序过一遍 01→03。

---

## 文档索引

| 文件 | 内容 | 何时读 |
|---|---|---|
| [01-architecture.md](01-architecture.md) | 模块分层、数据流、依赖关系、关键设计决策与不变量 | 第一次接触本项目 |
| [02-coordinates-and-contract.md](02-coordinates-and-contract.md) | 坐标系/朝向/节点命名/动画三轨/extras 契约、引擎侧换算公式、legacy 边界 | 要接引擎、要定命名 |
| [03-geometry-primitives.md](03-geometry-primitives.md) | `geom.py` 8 种原语的顶点与面表、环绕序与法线数学、共享面内核、镜像/变换/合并、常见陷阱 | 要拼新形体 |
| [04-model-animation.md](04-model-animation.md) | `Node`/`Unit` 树、矩阵与四元数约定、动画通道语义与采样、`anim_extras`、IK 与朝向助手 | 要做动画/摆姿 |
| [05-glb-export.md](05-glb-export.md) | GLB 二进制布局、weld、auto-smooth、三平面 UV、静态烘焙、primitive 共享、动画合并、`verify_glb` 校验清单 | 要改导出器/查 loader 问题 |
| [06-sprite-renderer.md](06-sprite-renderer.md) | 投影与光照推导、painter 排序、超采样、RGB bleed、premultiplied alpha 陷阱、共享视窗锁定、拼板 | 要改渲染/查暗边与抖动 |
| [07-unit-library.md](07-unit-library.md) | 59 个 RA2 单位 + 6 个 legacy 单位的建模配方、参数表、实际导出元数据全表 | 要建同类型单位 |
| [08-pipeline-and-cli.md](08-pipeline-and-cli.md) | `python -m proc.main` / `build_ra2` / `check_symmetry` 用法、产物目录结构、`meta.json` schema、性能与 CI | 要跑批/接 CI |
| [09-extension-and-qa.md](09-extension-and-qa.md) | 新增单位 checklist、可复制模板、故障树、测试与 golden 基线维护 | 要动手加东西 |

---

## 快速开始

```powershell
cd E:\softwareproject\redelert-assets

# 可选：以可编辑模式安装（顺便拿到 pytest；跑 unittest 不需要它）
pip install -e ".[dev]"

# 全量：GLB + 32 向 sprite + meta.json（59 个 RA2 单位）
python -m proc.main

# 单个单位，16 向（4/8/16/32/64 均可），并额外输出动画序列图
python -m proc.main ra2_allies_grizzly ra2_soviet_kirov --dirs 16 --anim

# 只出 GLB（带 RTS 合规门禁：Idle/Walk/Fire 三轨 + wheel_*/turret 命名 + unitType 合法）
python -m proc.build_ra2
python -m proc.build_ra2 ra2_soviet_apocalypse

# z 镜像对称审计（几何手拼最容易犯的错）
python -m proc.check_symmetry

# 追加导出 6 个早期的 legacy 单位（grizzly_tank / attack_dog / gi_soldier / intruder / howitzer / carrier）
# 产物隔离到 generated/legacy/
python -m proc.main --legacy

# 单元测试（零第三方依赖，约 18 s；兼容 pytest）
python -m unittest discover -s tests -t .
```

全部入口都是 `main(argv=None) -> int`（返回非 0 表示有失败），可直接接 CI。

依赖：Python ≥ 3.10（见 `pyproject.toml` 的 `requires-python`）、`Pillow`（渲染必需）、`numpy`（只在 `render._bleed_rgb` 里用，函数内延迟 import）。

可选外部校验（**不是运行依赖**，需自备 node/npm）：`tools/validate_glb.mjs` 用 Khronos glTF-Validator 复核 `generated/glb` 与 `generated/legacy/glb`，安装方式见文件头，退出码 0/1/2 = 无 error / 有 error / 运行失败。
---

## 仓库结构

```
redelert-assets/
├─ units/                          # 【外部参考】单位照片，命名 = 单位名（当前仓库/工作区未包含）
├─ proc/                           # 生成器源码（本目录）
│  ├─ __init__.py        (58 行)   # 全局约定速查（坐标/命名/三轨契约/sprites/几何）—— 改代码前先读
│  ├─ rts.py            (129 行)   # ★RTS 契约层：finalize/infer_meta/infer_unit_type/normalize_walk/
│  │                               #   fire_auto + SPEED_BY_TYPE/CYCLE_DISTANCE_BY_TYPE/WALK_DURATION/ContractError
│  ├─ geom.py           (315 行)   # 8 原语 + transformed/mirrored_z/merge + 共享面内核
│  │                               #   (newell_normal/centroid/iter_world_faces/iter_faces)
│  ├─ model.py          (261 行)   # Node/Unit 树、4x4 矩阵、四元数、_lerp_keys/sample_anim/
│  │                               #   anim_duration/anim_extras、AnimationSet/UnitMeta 类型
│  ├─ units.py          (534 行)   # 6 个写实比例 legacy 单位 + 建模助手(_put/_hang/_aim_rot/_ik_pose)
│  ├─ ra2_units.py     (1035 行)   # 59 个 RA2 单位 + 通用零件(_tracked_hull→Hull/_wheel_row/_turret_node…)
│  ├─ glb.py            (792 行)   # GLB 导出/校验：weld/auto-smooth/三平面UV/静态烘焙/
│  │                               #   贴图内嵌（P1）/blake2b primitive 缓存/verify_glb
│  ├─ texture.py        (206 行)   # P1：程序化贴图（camo/metal/rubber/glass/贴花）+ 共享 UV 投影
│  ├─ render.py         (583 行)   # 斜轴软光栅：投影/光照/painter/超采样/RGB bleed/共享 lock/拼板
│  │                               #   P1：带贴图面走 numpy 逐像素采样（_draw_textured）
│  ├─ textured_demo.py   (66 行)
│  ├─ skinning.py       (135 行)   # P3.5：向量化 LBS / DQS（对偶四元数）蒙皮
│  ├─ ik.py             (226 行)    # P3.5：两骨骼解析 IK（脚/手贴地，烘焙进动画）
│  ├─ skin_demo.py      (145 行)   # P3 对照演示：连续蒙皮管 vs 刚性分段（不注册）
│  ├─ skinned_units.py  (309 行)   # P3 落地：GI/狗 的"刚性躯干+蒙皮四肢"变体（不注册）
│  ├─ skinned_squid.py  (60 行)    # P3.6：squid 6 条触手蒙皮（不注册）   # P1 对照演示：同几何 grizzly + 贴图（不注册进 59 单位）
│  ├─ main.py           (209 行)   # 批处理入口：GLB + N 向 sprite + meta.json (+ --anim 序列图)
│  ├─ build_ra2.py       (78 行)   # 只出 GLB 的入口 + RTS 合规门禁 check_rts
│  ├─ check_symmetry.py (103 行)   # z=0 镜像对称审计
│  └─ docs/                        # ← 本目录
├─ tests/                          # 106 个 unittest case（零依赖，兼容 pytest）+ golden/glb_sha256.json
├─ tools/
│  ├─ validate_glb.mjs             # 可选：Khronos glTF-Validator 外部校验（node 脚本，不进 Python 管线）
│  ├─ demo_textured.py             # P1 对照：生成 generated/demo_textured/ 的 GLB 与对照图
│  ├─ demo_skin.py                 # P3 对照：生成 generated/skin_demo/ 的蒙皮 GLB 与动画对照图
│  ├─ demo_skinned_units.py        # P3 落地：GI/狗 变体 + rigid/skinned/IK 对照图
│  └─ demo_p35.py                  # P3.5：DQS vs LBS + 蒙皮贴图 + 多进程基准
├─ pyproject.toml                  # 依赖与打包（项目名 redelert-assets，setuptools 只打包 proc）
├─ .gitignore                      # 排除 __pycache__/、generated/smoke*/、verify/、samples/ 等冒烟残留
├─ .gitattributes                  # 统一 LF（* text=auto eol=lf），*.glb/*.png 标为 binary
└─ generated/                      # 产物（整目录删掉也能重跑出来）
   ├─ glb/<unit>.glb               # ★主产物：59 个 RA2 GLB，约 2.6 MB（单文件 7–85 KB）
   ├─ sprites/<unit>/dir_NN.png    # RGBA 透明底，512×512，dir 数与 --dirs 一致（4/8/16/32/64）
   ├─ sprites/<unit>/meta.json     # 与 GLB extras 同源，含 rtsCompliant 标记
   ├─ sprites/<unit>_sheet.png     # 拼板（≤8 向 4 列 / 16·32·64 向 8 列）
   ├─ anim/<unit>_<Anim>.png       # 仅 --anim 时生成，6 帧序列图
   └─ legacy/                      # 6 个 legacy 单位的 glb/、sprites/、anim/（--legacy 才生成）
```

`generated/` 的历史冒烟残留（`smoke/`、`smoke_out/`、`smoke_sheet.png`、`verify/`、`samples/`，共 544 个文件）已移出仓库并写进 `.gitignore`，**不要再提交**。仓库已 `git init`，`839e195` 是重构前快照、`a681ada` 是重构提交、`a09f40c` 重新生成了全部产物。

---

## 术语表

| 术语 | 含义 |
|---|---|
| **格 / cell** | 长度单位，1 格 ≈ 1 米。GLB 直接以米为单位，不做缩放。 |
| **unitType** | `infantry` / `dog` / `tracked` / `wheeled` / `air` / `sea` / `building`，决定引擎动画速率与 UI 归类。 |
| **rts.py 契约层** | 三轨/meta/Walk 归一/Fire 自动生成的**唯一实现**。绕过它就没有契约保证（`build_ra2.check_rts` 会失败）。 |
| **动画三轨** | `Idle` / `Walk` / `Fire`。空 spec（如建筑 `Walk={}`）**不导出 clip**。 |
| **cycleDistance** | Walk 一个循环对应的位移（格）。和 `duration` 一起决定播放速率。 |
| **rtsCompliant** | `meta.json` 专有字段：RA2 单位为 `true`，legacy 单位为 `false`（它们不套三轨契约）。 |
| **part** | `Node.parts` 里的 `(Mesh, color, shiny)`。同一节点的多个 part 在导出时按材质分组、与兄弟节点静态几何一起烘焙合并。 |
| **烘焙（bake）** | 把"无动画节点"的几何变换到最近可动祖先的局部空间，减少节点数与 drawcall。 |
| **primitive 共享** | 导出器按几何字节的 blake2b 摘要缓存 glTF primitive，同形轮子只存一份 accessor。 |
| **Hull** | `ra2_units._tracked_hull()` 的返回值（frozen dataclass）：`root/wheels/deck_y/half_z/skirt_z`，给调用方提供基准面而不是魔法数。 |
| **方向密度同源** | 方向数只取 2 的幂 4/8/16/32/64；64→32→16→8→4 逐级取偶数下标，因此五档可混用而不错位。 |
| **ok/ASYM** | `check_symmetry` 的结论标记，ASYM = 存在非白名单的 z 单侧几何。 |

---

## 必须记住的 13 条不变量

这些是代码里用 `GLBError`/`ContractError`、循环或"约定"保证的东西。改动时破坏了它们，产物会在引擎里静默出错。

1. **y-up，+x 是模型前方**；`+z` 是模型**左侧**（面向 +x 时）。`wheel_l*` 在 +z、`wheel_r*` 在 -z。
2. 长度参数一律是**全长**，不是半径（`box(size)`、`cylinder(radius, height)` 例外：cylinder 第一个参数就是半径）。
3. `Mesh.faces` 的环绕序**从外侧看逆时针**；导出/渲染都走 `geom.iter_faces` / `geom.iter_world_faces` 做「面心 − 顶点均值中心」朝外校准并自动翻转，所以**轻微写错不致命**（但对非凸/开壳 mesh 可能翻错，见 03 篇）。
4. `mat_trs` 的旋转顺序是 **Rz·Ry·Rx**（先 x，后 y，再 z）；`euler_to_quat` 必须与之同构：`q = qz⊗qy⊗qx`。二者不一致 → GLB 与 sprite 姿态不符。
5. GLB 里**同一节点同一 path 只允许一条 channel**；`rx/ry/rz` 必须先合成为单条 quaternion，`tx/ty/tz` 合成为单条 translation（`verify_glb` 用 `GLBError` 拦）。
6. 任何 primitive 必须带 `NORMAL` 与 `TEXCOORD_0`（引擎着色与贴图依赖，`verify_glb` 拦）。
7. `POSITION` accessor 必须带 `min`/`max`（缺了部分 loader 会直接拒绝）。
8. 单 mesh **顶点数 < 65535**（索引是 uint16，`_build_geom` 用 `_require` 抛 `GLBError`）。
9. Walk 全通道统一 **0.7 s/循环**（`rts.normalize_walk`，由 `rts.finalize` 强制调用），否则不同单位/不同通道会滑步。
10. Idle **不允许驱动 `turret`**（炮塔朝向归引擎索敌）；`_turret_idle()` 是唯一正确的 Idle 写法。
11. sprite 必须 **RGBA 透明底 + RGB bleed + RGB/alpha 分离缩放**，否则缩放后出现黑边（06 篇有原理）。
12. 单位内**节点名全局唯一**（`glb._check_unique_names` 在 `build_glb` 开头校验，重名会绑错动画 channel）。
13. 新单位命名 `build_<照片名>`（`ra2_units.RA2_BUILDERS` 靠 `globals()` 前缀扫描自动注册，**没有手工注册表**），出口必须 `finalize(...)`；类型推断不对就传 `unit_type=`。

---

## 产物实测快照（供回归比对）

对当前产物实测（59 个 RA2 GLB 合计 2,680,368 B ≈ 2.6 MB；另有 6 个 legacy GLB 在 `generated/legacy/glb/`）：

| 指标 | 值 |
|---|---|
| RA2 文件大小 | 7 KB（`ra2_soviet_bunker`，7,032 B）– 85 KB（`ra2_allies_paratrooper`，86,788 B，1,558 顶点） |
| legacy 文件大小 | 59 KB（`intruder`，59,984 B）– 170 KB（`grizzly_tank`，173,648 B，2,924 顶点 / 1,988 三角面） |
| 节点数 | 1–22（`ra2_allies_grizzly` 22：hull + 14 负重轮 + 4 惰/主动轮 + turret + barrel + antenna） |
| 顶点数（单文件总和） | RA2 最大 1,558（`ra2_soviet_paratrooper`）；legacy 最大 2,924（`grizzly_tank`） |
| 三角面（单文件总和） | RA2 最大 1,536；legacy 最大 1,988（`grizzly_tank`） |
| 动画 clip 组合（59 RA2） | `Idle/Walk/Fire` ×46、`Idle/Fire` ×6、`Fire` ×5、`Walk/Fire` ×2 |
| unitType 分布（59 RA2） | tracked 14、wheeled 5、infantry 15、dog 2、air 6、sea 6、building 11 |
| bufferView 4 字节对齐 | `glb.add_view` 强制补齐 + `verify_glb` 逐个校验（不再依赖"索引数恒为偶"） |
| 外部校验（可选） | `node tools/validate_glb.mjs`：59 RA2 + 6 legacy = 65 个文件 errors=0 / warnings=0 |

示例（`ra2_allies_grizzly.glb`，67,956 B）：

```
nodes=22  meshes=22  primitives=40  accessors=90  bufferViews=90
extras={"unitType":"tracked","speed":3.2,"walkCycleDistance":1.26}
Idle: channels=3   duration=4    loop=true
Walk: channels=19  duration=0.7  loop=true  cycleDistance=1.26
Fire: channels=3   duration=0.3  loop=false
materials: matte(metallic 0.0, roughness 0.92) | shiny(metallic 0.55, roughness 0.28)
```

> `duration` 由 `model.anim_extras` 统一 `round(..., 3)`：整数秒会序列化成 `4` 而不是 `4.0`；`loop` 取 `unit.loop_anims`。GLB extras 与 `meta.json` 的 `anims` 因此对 RA2 与 legacy 都逐字段一致（各有测试）。
>
> **sprite 目前只生成了 `ra2_allies_grizzly`（32 向）+ 其拼板与 `anim/` 序列图**；全量出图慢（32 向单单位约 22 s，59 单位约 22 分钟量级），当前**未全量生成**。legacy 的 sprite 已随 `--legacy` 导出到 `generated/legacy/sprites/`（6 个单位 × 32 向 + 拼板）。文档中不要写死 sprite 文件数量。
