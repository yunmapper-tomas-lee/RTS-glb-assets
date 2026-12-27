# 01 · 架构与数据流

## 1. 定位

`proc` 是一个**离线资产工厂**，其算法非常直接：

> 拿 `units/` 里的单位照片当造型参照 → 用 `geom.py` 的原语把**每个单位逐个手工拼装**成 `Node` 树 + 动画 spec → 手写成 glTF 2.0 二进制 → **GLB 落盘到 `generated/glb/<照片名>.glb`**。

照片→代码的映射是人完成的（看轮廓比例、数部件、取配色），**代码里不存在任何图片读取/图像识别路径**；`units/` 只是建模时的参考物料（当前仓库未包含，不影响构建）。GLB 是主产物；`generated/sprites/`（32/16/8 向 PNG）与 `generated/anim/`（序列图）是同一 `Unit` 实例的旁路输出，用于 2D 精灵图路线与人工验收。

它**不**做：贴图烘焙、蒙皮/骨骼权重、LOD 生成、物理碰撞体、场景组装。所有形体都是"刚性块拼装 + 节点层级动画"，这是本项目最核心的技术取舍（决定了代码量、渲染器可行性与引擎侧开销）。

## 2. 分层

```
┌──────────────────────────────────────────────────────────────────────┐
│ 入口层      main.py（GLB+sprite+meta）  build_ra2.py（仅 GLB+门禁）   │
│             check_symmetry.py（对称审计）                             │
├──────────────────────────────────────────────────────────────────────┤
│ 资产层      ra2_units.py（59 单位，_finalize 统一 RTS 规范）           │
│             units.py（6 写实单位 + 建模助手 _put/_hang/_aim_rot/_ik）  │
├──────────────────────────────────────────────────────────────────────┤
│ 模型层      model.py   Node/Unit 树、mat_trs/mat_apply、euler_to_quat  │
│                        sample_anim/_lerp_keys/anim_duration            │
├──────────────────────────────────────────────────────────────────────┤
│ 几何层      geom.py    box/cylinder/frustum/wedge/uv_sphere/loft/      │
│                        prism/hexa + transformed/mirrored_z/merge       │
├───────────────────────────────┬──────────────────────────────────────┤
│ 导出后端                      │ 渲染后端                              │
│ glb.py                        │ render.py                             │
│ weld/auto-smooth/三平面UV/    │ 斜轴投影/painter/超采样/RGB bleed      │
│ 静态烘焙/primitive 共享/动画  │ /视窗锁定/拼板                        │
└───────────────────────────────┴──────────────────────────────────────┘
```

依赖方向**严格单向**：`main/build_ra2/check_symmetry → ra2_units|units → model → geom`，两个后端只依赖 `model`（`glb.py` 额外 import `model` 的 `_lerp_keys/anim_duration/euler_to_quat`，`render.py` 依赖 PIL + numpy）。

一个反向边需要留意：`geom.transformed()` 内部 `from .model import mat_apply, mat_trs`（函数内延迟 import），用来避免 `model↔geom` 的循环导入。**不要在 geom 顶部写 `from .model import ...`**，会形成环。

## 3. 一次批处理的数据流

```
units/<照片名>.*  ──人工看图拆部件──┐
                                    ▼
Unit 节点树                      (ra2_units.build_* → _finalize)
  │
  ├─ glb.build_glb(unit)
  │    ├─ unit.nodes()                先序遍历，name→index
  │    ├─ _bake_parts(unit)           静态几何烘焙到最近可动祖先
  │    ├─ _build_geom(entries)        逐面三角化 → weld → auto-smooth
  │    ├─ emit_primitive()            几何字节哈希 → primitive 缓存（共享 accessor）
  │    ├─ 动画：每节点 rx/ry/rz→单条 quaternion；tx/ty/tz→单条 translation；s→scale
  │    └─ 拼装 JSON+BIN chunk → bytes
  │
  ├─ glb.verify_glb(glb, expect_anims)  结构断言（越界/缺属性/重复 channel/动画数）
  │
  └─ render.render_dirs(unit, dirs, cell=512)
       ├─ sample_anim(unit, anim, t)   只有 --anim/动画 sprite 时传入
       ├─ _world_parts(unit, pose)     节点 TRS 累乘 → 世界顶点
       ├─ _collect(yaw)                绕 y 旋转 + 面法线/背面剔除/光照/投影
       ├─ _lock_of(all_faces)          视窗锁定（同一单位多帧共用）
       ├─ _draw()                      3× 超采样绘制 → RGB bleed → LANCZOS → 合成 alpha
       └─ sheet_of()/anim_strip()      拼板
```

注意 GLB 与 sprite **共用同一个 `Unit` 实例**（`main.py` 里 `unit = registry[name]()` 只调用一次构建函数），因此几何是同一份内存对象，不存在"GLB 和 sprite 不一样"的可能。唯一差异是采样时刻：sprite 默认 `t=0`（`anim_name=None`，即**基础姿态**），GLB 存的是整段动画。

## 4. 关键设计决策（为什么是这样）

| # | 决策 | 理由 / 代价 |
|---|---|---|
| D1 | 几何全部是**凸多面体面表**（`verts + faces`），不做 CSG、不做平滑曲面 | 手写成本最低；导出/渲染可共用一套"逐面 fan 三角化 + Newell 法线"。代价：曲面只能靠 `loft`/`uv_sphere` 近似，圆形边数需手工权衡（球 10~14 段）。 |
| D1b | 建模是**看图手拼**，不是参数化生成/照片重建 | 每个单位都是几十行 `_put(节点, 原语, 颜色, 位置, 旋转, 缩放)`，比例来自照片目测（1 格≈米）。代价：不可自动化扩产，风格靠约定（配色常量 + 原语粒度）维持一致。 |
| D2 | 动画是**节点 TRS 覆盖**，不是骨骼蒙皮 | glTF 侧零 skin/joint 数据，引擎侧播放器极简；与"刚体块拼装"的造型一致。代价：软组织形变（布料、橡胶）做不了。 |
| D3 | 动画关键帧只支持 6 种标量属性：`tx/ty/tz/rx/ry/rz` + `s/sx/sy/sz` | `_lerp_keys` 只做标量线性插值，实现 40 行。代价：没有缓动曲线、没有路径约束；曲线只能靠多打关键帧近似。 |
| D4 | 导出用**顶点色 COLOR_0**，无贴图 | 一个材质 0 字节纹理；"涂装"= 改一个 RGB 常量。代价：无细节花纹；细节靠几何（缝隙、护栏、辐条）。 |
| D5 | 三平面 UV（`UV_SCALE=0.5`）而非手工展开 | 顶点色不需要 UV，但引擎的贴图/后处理管线要求 `TEXCOORD_0` 存在；三平面投影给出**连续且无 seam** 的兜底 UV。代价：斜面上有拉伸，不适合做精细贴图。 |
| D6 | weld + auto-smooth(30°) | weld 去掉重复顶点省显存；按 30° 阈值聚簇法线让 box 的棱锐利、loft 的曲面平滑，**同一套参数适配所有形体**。 |
| D7 | 静态烘焙（`_bake_parts`）+ primitive 字节哈希共享 | 22 个轮子只存 1 份 accessor；节点层级保留（挂点用），但 mesh 只在有几何的节点上。GLB 从"每节点一次 drawcall"降到"每(可动祖先, 材质)"。 |
| D8 | sprite 用**软光栅 painter**（PIL `ImageDraw.polygon`）而非 OpenGL | 零 GPU 依赖、可在无头 CI 上跑、像素结果确定（便于 diff 回归）。代价：painter 有穿插错误（见 06 篇 §7）。 |
| D9 | 视窗**锁定**（`_lock_of`）跨帧/跨方向复用 | 同一单位的 32 向 sprite 必须同比例同锚点，否则引擎里换向会"跳"。动画序列帧同理。 |
| D10 | 32 向同源，偶数下标降采样 | 一套文件支持 8/16/32 三种密度，混用不错位；改 `--dirs` 只需重跑，不需改引擎。 |
| D11 | RA2 单位靠 `globals()` 前缀扫描注册（`_lazy_all`） | 加单位 = 加一个 `build_xxx` 函数，零注册样板。代价：函数名必须唯一且以 `build_` 开头；`--legacy` 的 6 个单位是另一张表 `units.BUILDERS`。 |
| D12 | 元数据（`unitType/speed/cycleDistance`）**从节点名推断** | 建模函数不必重复声明。代价：推断靠关键词，特殊单位会误判（见 07 篇 §6「已知误判」）。 |

## 5. 两条产物的"同一性"契约

GLB 与 sprite 的元数据必须同源，否则引擎里"GLB 走 3.2 格/秒、sprite 走别的速度"会撕裂：

- GLB：`root.extras = unit.meta`，每个 clip 的 `animations[i].extras = {duration, loop[, cycleDistance]}`；
- sprite：`sprites/<unit>/meta.json` 由 `main._meta_of(unit, dirs, cell)` 生成，字段 `unitType/speed/walkCycleDistance` 直接来自 `unit.meta`，`anims[name].duration` 用同一个 `model.anim_duration()` 计算。

**改一处必须改另一处**。`main._meta_of` 与 `glb.build_glb` 里两段 `loop/cycleDistance` 逻辑是重复实现（当前一致：`loop = name in ("Idle","Walk","Move")`，`cycleDistance` 仅 Walk 且 meta 有值时才写）。若新增第四轨（如 `Die`），必须同时改这两处：

```python
# glb.py  build_glb() 内
extras = {"duration": anim_duration(spec),
          "loop": anim_name in ("Idle", "Walk", "Move")}
# main.py   _meta_of() 内
"loop": name in ("Idle", "Walk", "Move"),
```

## 6. 代码规模与改动热点

| 文件 | 行数 | 改动频率 | 改这里通常意味着 |
|---|---|---|---|
| `geom.py` | 163 | 低 | 新增一种原语（改完必须更新 03 篇的面表与陷阱章节） |
| `model.py` | 175 | 低 | 改坐标/旋转约定（**危险**：会让所有已导出资产与新资产不一致） |
| `glb.py` | 503 | 中 | 加材质、加 UV、加新动画通道、修 loader 兼容 |
| `render.py` | 235 | 中 | 改光照/对比度/视窗/去黑边 |
| `ra2_units.py` | 1083 | **高** | 99% 的日常改动：加单位、调造型、修命名 |
| `units.py` | 485 | 低 | legacy 单位 + 助手函数（`_put/_hang/_ik_pose` 被 ra2_units 复用） |
| `main.py` / `build_ra2.py` | 112 / 63 | 低 | 改 CLI 与输出布局 |
| `check_symmetry.py` | 92 | 低 | 加白名单 |

`ra2_units.py` 的隐含结构（改动时保持）：
```
配色常量 (21-40) → 通用助手 (43-154) → 通用零件 (156-281) → 59 个单位 (283-1070) → 注册表 (1072-1083)
```
`_finalize()` 是**唯一出口**：任何 `build_ra2_*` 都必须 `return _finalize(name, root, anims)`（唯一例外是 `build_ra2_allies_gi` 等 9 个直接返回 `_simple_infantry(...)` 的包装函数——它们内部已经 `_finalize` 过）。绕过 `_finalize` 会导致缺 `Idle/Walk/Fire`、缺 meta、Walk 未归一化，`build_ra2.check_rts` 会立刻失败。

## 7. 运行环境事实

- 纯标准库 + PIL + numpy；无 GPU、无 OpenGL、无 trimesh/pygltflib。
- 单进程串行；59 单位全量构建约数十秒（瓶颈是 32 向 × 512² × 3× 超采样的 PIL 绘制，不是 GLB）。
- GLB 输出是确定性字节（无时间戳、无随机数），**可直接进 git 做二进制 diff 回归**；sprite 同理（painter 无抖动）。
- 唯一的不确定源：`prim_cache` 的字典插入顺序（Python 3.7+ 保序，因此仍确定）。
