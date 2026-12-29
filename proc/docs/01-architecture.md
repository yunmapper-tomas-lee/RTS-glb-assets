# 01 · 架构与数据流

## 1. 定位

`proc` 是一个**离线资产工厂**，其算法非常直接：

> 拿 `units/` 里的单位照片当造型参照 → 用 `geom.py` 的原语把**每个单位逐个手工拼装**成 `Node` 树 + 动画 spec → `rts.finalize()` 把 spec 收敛成 RTS 契约 → 手写成 glTF 2.0 二进制 → **GLB 落盘到 `generated/glb/<照片名>.glb`**。

照片→代码的映射是人完成的（看轮廓比例、数部件、取配色），**代码里不存在任何图片读取/图像识别路径**；`units/` 只是建模时的参考物料（照片是外部输入，当前仓库与工作区都未包含，不影响构建）。GLB 是主产物；`generated/sprites/`（4/8/16/32/64 向 PNG）与 `generated/anim/`（序列图）是同一 `Unit` 实例的旁路输出，用于 2D 精灵图路线与人工验收。6 个写实比例 legacy 单位的产物**物理隔离**在 `generated/legacy/` 下，不混进 RA2 产物目录。

它**不**做：贴图烘焙、蒙皮/骨骼权重、LOD 生成、物理碰撞体、场景组装。所有形体都是"刚性块拼装 + 节点层级动画"，这是本项目最核心的技术取舍（决定了代码量、渲染器可行性与引擎侧开销）。

## 2. 分层

```
┌──────────────────────────────────────────────────────────────────────────┐
│ 入口层   main.py（GLB+sprite+meta）   build_ra2.py（仅 GLB+门禁）          │
│          check_symmetry.py（对称审计）                                     │
├──────────────────────────────────────────────────────────────────────────┤
│ 资产层   ra2_units.py（59 单位，出口 rts.finalize；Hull/_tracked_hull）     │
│          units.py（6 写实单位 + 建模助手 _put/_hang/_aim_rot/_ik_pose）     │
├──────────────────────────────────────────────────────────────────────────┤
│ 契约层   rts.py   finalize/infer_meta/infer_unit_type/normalize_walk/     │
│                   fire_auto + SPEED_BY_TYPE/CYCLE_DISTANCE_BY_TYPE/       │
│                   UNIT_TYPES/WALK_DURATION/ContractError                  │
├──────────────────────────────────────────────────────────────────────────┤
│ 模型层   model.py Node/Unit、mat_trs/mat_apply、euler_to_quat、            │
│                   _lerp_keys/sample_anim/anim_duration/anim_extras        │
├──────────────────────────────────────────────────────────────────────────┤
│ 几何层   geom.py  box/cylinder/frustum/wedge/uv_sphere/loft/prism/hexa +  │
│                   transformed/mirrored_z/merge + 共享面内核                │
├────────────────────────────────┬─────────────────────────────────────────┤
│ 导出后端 glb.py                │ 渲染后端 render.py                       │
│ weld/auto-smooth/三平面UV/     │ 斜轴投影/painter/超采样/RGB bleed/       │
│ 静态烘焙/primitive 共享/动画   │ 共享 lock/世界坐标缓存/拼板              │
└────────────────────────────────┴─────────────────────────────────────────┘
┌──────────────────────────────────────────────────────────────────────────┐
│ 质量层   tests/（108 个 unittest case：契约、几何、GLB 门禁、渲染、CLI、   │
│          golden 哈希；零第三方依赖，兼容 pytest）                          │
└──────────────────────────────────────────────────────────────────────────┘
```

依赖方向**严格单向**：`入口 → 资产（ra2_units/units）→ 契约（rts）→ 模型（model）→ 几何（geom）`。细节：

- `rts.py` 只 `from .model import Unit, anim_duration`，**不反向依赖资产层**——所以任何 builder 都能复用它，契约不绑死在某个单位文件里。
- `ra2_units.py` 依赖 `geom`、`model.Node`、`rts.finalize`，并从 `units.py` 借建模助手（`_put/_c`）。
- 两个后端都依赖 `model` + `geom`：`glb.py` 额外 import `_lerp_keys/anim_extras/euler_to_quat`，`render.py` 额外依赖 PIL + numpy。
- `geom.transformed()` / `geom.iter_faces()` 内部**延迟 import** `model`（函数体内 `from .model import ...`），用来避免 `model↔geom` 的循环导入。**不要在 geom 顶部写 `from .model import ...`**，会形成环。
- `units.py` 的 6 个 legacy 单位**不经 `rts`**：出口是 `units._legacy_unit(name, root, anims)`，只写 `loop_anims=LEGACY_LOOP_ANIMS`（没有 meta），所以它们不受三轨契约约束，也不参与 `build_ra2.check_rts`。

## 3. 一次批处理的数据流

```
units/<照片名>.*  ──人工看图拆部件──┐
                                    ▼
Unit 节点树                (ra2_units.build_* → rts.finalize)
  │                         │ 三轨补全 / Walk 归一到 0.7 s / 缺 Fire 自动补
  │                         │ meta 推断或 unit_type= 覆盖 / 通道引用校验
  ├─ glb.build_glb(unit)
  │    ├─ _check_unique_names(unit)      节点名唯一（重名 → GLBError）
  │    ├─ unit.nodes()                   先序遍历，name → index
  │    ├─ _bake_parts(unit)              静态几何烘焙到最近可动祖先
  │    ├─ _build_geom(entries)           geom.iter_faces → weld → auto-smooth
  │    ├─ emit_primitive()               几何字节 blake2b-128 → primitive 缓存（共享 accessor）
  │    ├─ 动画：每节点 rx/ry/rz → 单条 quaternion；tx/ty/tz → 单条 translation；s → scale
  │    ├─ clip extras = model.anim_extras(unit, name, spec)
  │    └─ 拼装 JSON+BIN chunk → bytes
  │
  ├─ glb.verify_glb(glb, expect_anims)  GLBError 门禁（长度/对齐/名字/越界/重复 channel/动画数）
  │
  └─ render.render_dirs(unit, dirs, cell=512)
       ├─ sample_anim(unit, anim, t)       只有 --anim/动画 sprite 时传入
       ├─ _world_parts(unit, pose)         每帧一次：节点 TRS 累乘 → 世界顶点
       ├─ _collect_from_parts(parts, yaw)  逐方向只做绕 y 旋转 + 面法线/背面剔除/光照/投影
       ├─ _lock_of(union)                  全部方向的并集求一次视窗锁定（换向不跳）
       ├─ _draw()                          3× 超采样 → RGB bleed → LANCZOS → 合成 alpha
       └─ sheet_of()/anim_strip()          拼板（复用已渲染 tile）/ 动画序列图
```

注意 GLB 与 sprite **共用同一个 `Unit` 实例**（`main.py` 里 `unit = registry[name]()` 只调用一次构建函数），因此几何是同一份内存对象，不存在"GLB 和 sprite 不一样"的可能。唯一差异是采样时刻：sprite 默认 `t=0`（`anim_name=None`，即**基础姿态**），GLB 存的是整段动画。

legacy 单位走同一条代码路径，只是 `main.py` 把输出根目录换成 `out_root / "legacy"`，并在 `meta.json` 里写 `"rtsCompliant": false`。

## 4. 关键设计决策（为什么是这样）

  #   决策   理由 / 代价  
 --- --- --- 
  D1   几何全部是**凸多面体面表**（`verts + faces`），不做 CSG、不做平滑曲面   手写成本最低；导出/渲染共用一套"逐面 fan 三角化 + Newell 法线 + 朝外校准"（`geom.iter_faces`）。代价：曲面只能靠 `loft`/`uv_sphere` 近似，圆形边数需手工权衡（球 10~14 段）。  
  D1b   建模是**看图手拼**，不是参数化生成/照片重建   每个单位都是几十行 `_put(节点, 原语, 颜色, 位置, 旋转, 缩放)`，比例来自照片目测（1 格≈米）。代价：不可自动化扩产，风格靠约定（配色常量 + 原语粒度）维持一致。  
  D2   动画是**节点 TRS 覆盖**，不是骨骼蒙皮   glTF 侧零 skin/joint 数据，引擎侧播放器极简；与"刚体块拼装"的造型一致。代价：软组织形变（布料、橡胶）做不了。  
  D3   动画关键帧只支持 6 种标量属性：`tx/ty/tz/rx/ry/rz` + `s/sx/sy/sz`   `_lerp_keys` 只做标量线性插值。代价：没有缓动曲线、没有路径约束；曲线只能靠多打关键帧近似。  
  D4   导出用**顶点色 COLOR_0**，无贴图   一个材质 0 字节纹理；"涂装"= 改一个 RGB 常量。代价：无细节花纹；细节靠几何（缝隙、护栏、辐条）。  
  D5   三平面 UV（`UV_SCALE=0.5`）而非手工展开   顶点色不需要 UV，但引擎的贴图/后处理管线要求 `TEXCOORD_0` 存在；三平面投影给出**连续且无 seam** 的兜底 UV。代价：斜面上有拉伸，不适合做精细贴图。  
  D6   weld + auto-smooth(30°)   weld 去掉重复顶点省显存；按 30° 阈值聚簇法线让 box 的棱锐利、loft 的曲面平滑，**同一套参数适配所有形体**。  
  D7   静态烘焙（`_bake_parts`）+ primitive 摘要共享   18 个轮子只存 1 份 accessor；节点层级保留（挂点用），但 mesh 只在有几何的节点上。缓存键是全部属性字节的 **blake2b-128 摘要**（旧实现把几十 KB 字节串当 dict key，内存与哈希代价都高）。  
  D8   sprite 用**软光栅 painter**（PIL `ImageDraw.polygon`）而非 OpenGL   零 GPU 依赖、可在无头 CI 上跑、像素结果确定（便于 diff 回归）。代价：painter 有穿插错误（见 06 篇）。  
  D9   视窗**锁定**（`_lock_of`）跨帧/跨方向复用   同一单位的 32 向 sprite 必须同比例同锚点，否则引擎里换向会"跳"。`render_dirs` 先对**所有方向的并集**求一次 lock，动画序列帧同理。  
  D10   方向数只取 2 的幂：4/8/16/32/64，偶数下标降采样   一套文件支持 4/8/16/32/64 五档密度，混用不错位；改 `--dirs` 只需重跑，不需改引擎。`render.validate_dirs` 拒收非 2 的幂。  
  D11   RA2 单位靠 `globals()` 前缀扫描注册（`_lazy_all`）   加单位 = 加一个 `build_xxx` 函数，零注册样板。代价：函数名必须唯一且以 `build_` 开头；`--legacy` 的 6 个单位是另一张表 `units.BUILDERS`。  
  D12   元数据（`unitType/speed/cycleDistance`）**从节点名推断**，失败可显式覆盖   建模函数不必重复声明。旧的"两个已知误判"已修复（`ra2_soviet_squid` 传 `unit_type="sea"`、`ra2_soviet_terror_drone` 传 `unit_type="air"`）；新增特例也**不要再往关键词表塞字符串**，直接传 `unit_type=`。  
  D13   RTS 契约**单一出口** `rts.finalize()`   三轨/Walk 归一/Fire 自动生成/meta/通道校验只写一遍，59 个单位不会各自漂移；`build_ra2.check_rts` 与 `tests/test_assets.py` 都依赖这个不变式。代价：所有 builder 必须过这个函数，特例只能走参数。  
  D14   门禁用 `GLBError`/`ContractError` + `_require`，**不用 assert**   `python -O` 会剥离 assert，历史上一度让门禁变成空函数（P0-1）。`tests/test_glb.py` 有一条用 `python -O` 子进程验证"仍然 raise"的回归测试。代价：错误路径要手写消息，不能图省事用 assert。  
  D15   legacy **物理隔离**到 `generated/legacy/` + `meta.json` 标 `rtsCompliant:false`   写实单位保留 `Move/Run/Bomb/Launch/Land` 等动作名，不套三轨契约；混在同一目录会让引擎/sprite 消费方误读。代价：两套输出根目录、两套 `loop` 集合（`LOOP_ANIM_NAMES` vs `LEGACY_LOOP_ANIMS`，都挂在 `Unit.loop_anims` 上，所以两条产物仍一致）。  

## 5. 两条产物的"同一性"契约

GLB 与 sprite 的元数据必须同源，否则引擎里"GLB 走 3.2 格/秒、sprite 走别的速度"会撕裂。现在这条契约由**一处实现**保证：

- GLB：`root.extras = unit.meta`；每个 clip 的 `animations[i].extras = model.anim_extras(unit, name, spec)`；
- sprite：`sprites/<unit>/meta.json` 由 `main._meta_of(unit, dirs, cell)` 生成，字段 `unitType/speed/walkCycleDistance` 直接来自 `unit.meta`，`anims[name]` 用**同一个** `model.anim_extras`。

```python
# model.py  anim_extras()：GLB（glb.build_glb）与 meta.json（main._meta_of）共用的唯一实现
if loop_names is None:                                    # 调用方都不传，统一取 unit.loop_anims
    loop_names = getattr(unit, "loop_anims", None) or LOOP_ANIM_NAMES
extras = {"duration": round(anim_duration(spec), 3),      # 两条产物都保留 3 位小数
          "loop": name in loop_names}                     # RA2 默认 {Idle, Walk, Move}；legacy 自带 {Idle, Walk, Move, Run}
cycle = (unit.meta or {}).get("walkCycleDistance")
if name == "Walk" and cycle:
    extras["cycleDistance"] = cycle                       # 只有 Walk 且 meta 有值时才写
```

因此**新增第四轨（如 `Die`）只需改 `rts.finalize` 与 `model.LOOP_ANIM_NAMES`**，不再有"两处副本必须同步"的坑（旧实现是 `glb.build_glb` 与 `main._meta_of` 各写一遍 `loop` 逻辑）。

loop 集合挂在 `Unit` 上：`model.Unit.__init__(..., loop_anims=None)` 默认 `LOOP_ANIM_NAMES`，legacy 单位经 `units._legacy_unit(...)` 传 `LEGACY_LOOP_ANIMS`。`glb.build_glb` 与 `main._meta_of` 都**不传** `loop_names`（走 `anim_extras` 默认读 `unit.loop_anims`），所以 GLB extras 与 `meta.json.anims` 对 RA2 与 legacy 都逐字段一致（`tests/test_pipeline.py` 有两条断言）。

仍存在的唯一边界差异：legacy 的 `unit.meta` 是空 dict（`units._legacy_unit` 只传 `loop_anims`），所以 legacy GLB 的 `root.extras == {}`、`meta.json` 里也没有 `unitType/speed/walkCycleDistance`，只有 `name/rtsCompliant/sprite/anims`；`cycleDistance` 自然也不会出现在 legacy 的 clip extras 里。

## 6. 代码规模与改动热点

（行数为当前快照的总行数，含空行；读代码请用符号名检索，不要依赖行号。）

  文件   行数   改动频率   改这里通常意味着  
 --- --- --- --- 
  `rts.py`   129   低   **改契约**（三轨集合/归一时长/速率表/推断顺序）→ 影响全部 59 单位的 GLB 与 sprite，改完必须跑测试 + 重算 golden  
  `geom.py`   315   低   新增一种原语或改共享面内核（改完必须更新 03 篇的面表与陷阱章节）  
  `model.py`   261   低   改坐标/旋转约定（**危险**：会让所有已导出资产与新资产不一致）；`anim_extras` 是两条产物 extras 的唯一来源  
  `glb.py`   792   中   加材质、加 UV/贴图、加新动画通道、修 loader 兼容、加校验项  
  `texture.py`   206   低   P1：程序化贴图与 UV 投影（GLB 与 render 共用；改它会改变带贴图资产的字节）  
  `textured_demo.py`   66   低   P1 对照演示（不注册进 59 单位）  
  `skinning.py`   135   低   P3.5：向量化 LBS / DQS（对偶四元数）蒙皮（GLB 仍只导出 LBS）  
  `ik.py`   226   低   P3.5：两骨骼解析 IK，脚/手贴地（作者期烘焙进动画通道）  
  `skin_demo.py`   145   低   P3 对照演示：连续蒙皮 vs 刚性分段（不注册进 59 单位）  
  `skinned_units.py`   328   低   P3 落地：GI/狗 的"刚性躯干 + 蒙皮四肢"变体（不注册进 59 单位）  
  `skinned_squid.py`   75   低   P3.6：squid 6 条触手蒙皮（不注册进 59 单位）  
  `render.py`   583   中   改光照/对比度/视窗/去黑边/方向数；P1 贴图光栅路径也在这一层  
  `ra2_units.py`   1035   **高**   99% 的日常改动：加单位、调造型、修命名  
  `units.py`   534   低   legacy 单位 + 助手函数（`_put/_c` 被 ra2_units 复用）；`_legacy_unit` 是 legacy 出口  
  `main.py`   209   低   改 CLI 与输出布局（legacy 隔离、meta schema）  
  `build_ra2.py`   78   低   改 RTS 门禁 `check_rts`  
  `check_symmetry.py`   103   低   加白名单  
  `tests/`   108 case   中   改契约或几何时同步更新（`golden/glb_sha256.json` 是 59 个 GLB 的 sha256 基线）  

`ra2_units.py` 的隐含结构（改动时保持）：

```
配色常量 (A_BODY…OLIVE) → 通用助手 (_linspace/_loft/_spin_anim/_turret_idle)
  → 底盘基准常量 (_HULL_CENTER_Y/_TRACK_TOP_Y/_TRACK_BOTTOM_Y/_TRACK_END_Y/
                   _SKIRT_Y/_SKIRT_OUTSET/_SKIRT_THICKNESS/_WHEEL_RADIUS/_IDLER_Y)
  → 通用零件 (_wheel_row/_tracks/_wing_pair/_turret_node/_barrel/
              Hull/_tracked_hull/_simple_infantry/_dog)
  → 59 个单位 (build_ra2_*) → 注册表 (_lazy_all/RA2_BUILDERS)
```

`rts.finalize()` 是**唯一出口**：任何 `build_ra2_*` 都必须 `return finalize(name, root, anims)`（例外是 15 个走 `_simple_infantry(...)` 的步兵单位——它们在 `_simple_infantry` 内部已经 `finalize` 过）。绕过它会导致缺 `Idle/Walk/Fire`、缺 meta、Walk 未归一化，`build_ra2.check_rts` 会立刻失败。

## 7. 运行环境事实

- 纯标准库 + PIL + numpy；无 GPU、无 OpenGL、无 trimesh/pygltflib。
- 单进程串行；59 单位"建模 + `build_glb` 打包"实测约 **5.4 s**（`python -m proc.build_ra2` 另外还有 `check_rts`/`verify_glb`/写盘与日志，量级相同）——GLB 侧不是瓶颈。
- 瓶颈在 sprite 出图：单张 512² 超采样 tile 约 **0.7 s**（其中 `_bleed_rgb` 约 0.61 s，`_collect` 约 0.05 s）。32 向单单位约 22 s，加拼板后全量 59 单位约 22 分钟量级；旧实现单 tile 约 6.4 s（RGB bleed 占 97%）。
- GLB 输出是确定性字节（无时间戳、无随机数），**可直接进 git 做二进制 diff 回归**（`tests/golden/glb_sha256.json` 就是干这个的）；sprite 同理（painter 无抖动）。
- `prim_cache` 的键是几何字节的 blake2b 摘要，摘要只取决于字节内容，因此字典迭代顺序不影响产物字节（Python 3.7+ 保序，仍是确定的）。
- 门禁在 `python -O` 下依然生效（`GLBError` 而非 assert）；`tests/` 108 个 case 约 30–40 s 全绿（含多进程用例）。
