# 08 · 流水线、CLI 与产物

三个入口，职责不重叠（都是 `main(argv=None) -> int`，返回 1 表示有失败，可直接接 CI）：

| 入口 | 作用 | 是否渲染 | 是否有 RTS 门禁 | 退出码 |
|---|---|---|---|---|
| `python -m proc.main` | GLB + N 向 sprite + meta.json（+ 可选序列图） | ✅ | ❌（只跑 `verify_glb`） | 有单位失败 → 1 |
| `python -m proc.build_ra2` | 只出 GLB | ❌ | ✅ `check_rts` + `verify_glb` | 有失败 → 1 |
| `python -m proc.check_symmetry` | 只审计，不出文件 | ❌ | — | 有 ASYM → 1 |

三个都在 `proc/` 包内，必须**以模块方式**运行（`-m`），因为它们用相对导入（`from .glb import ...`）。直接 `python proc/main.py` 会 `ImportError: attempted relative import with no known parent package`。

> 输出统一走 `logging`（格式 `%(message)s`，不再裸 `print`）。`main` 默认 `INFO`，`-v/--verbose` 开 `DEBUG`；`build_ra2` / `check_symmetry` 固定 `INFO`。单单位失败用 `log.exception("[FAIL] %s", name)` 打印完整 traceback，但**不中断整批**。

---

## 1. `python -m proc.main`

```powershell
python -m proc.main                                  # 全部 RA2（59），32 向，512px
python -m proc.main ra2_allies_grizzly ra2_soviet_kirov
python -m proc.main --dirs 16                        # 或 --dirs=16；4/8/16/32/64
python -m proc.main --anim                           # 额外输出 6 帧序列图
python -m proc.main --legacy                         # 追加 6 个 legacy 单位（输出到 generated/legacy/）
python -m proc.main --out D:\tmp\out                 # 自定义输出根目录（默认仓库内 generated/）
python -m proc.main --dirs 32 --jobs 4                 # P3.5：4 进程并行出方向图/序列图
python -m proc.main -v                               # DEBUG 级日志
python -m proc.main ra2_allies_grizzly --dirs 8 --anim
```

### 1.1 参数解析（`main._parse_args` → `main.Options`）

`_parse_args(argv)` 顺序扫描 argv，返回 `Options` dataclass；`main._dirs_value` 把非法值转成 `SystemExit`。

| 参数 | 解析方式 | 说明 |
|---|---|---|
| `--dirs N` / `--dirs=N` | `_parse_args` → `_dirs_value` → `render.validate_dirs` | 只接受 **4 / 8 / 16 / 32 / 64**（`render.DIR_CHOICES`），否则 `SystemExit("--dirs 非法：dirs 须为 (4, 8, 16, 32, 64) 之一，收到 N")`；缺省 32 |
| `--out DIR` / `--out=DIR` | `_parse_args` | 输出根目录；缺省 `main.OUT`（仓库内 `generated/`） |
| `--jobs N` / `--jobs=N` | `_parse_args` → `_jobs_value` | P3.5：多进程出图（方向/帧切给 N 个 worker，必须 ≥1，缺省 1）；结果与单进程逐字节一致 |
| `--anim` | `_parse_args` | 生成 `<out>/anim/<unit>_<Clip>.png`（legacy 在 `<out>/legacy/anim/`） |
| `--legacy` | `_parse_args` | 把 `units.BUILDERS` 的 6 个并入注册表；**与 RA2 重名时拒绝启动**（`main._registry` 抛 `SystemExit`） |
| `-v` / `--verbose` | `_parse_args` | `logging` 开 `DEBUG` |
| 未知 `-` 开头参数 | `_parse_args` | `SystemExit("未知参数：…")` |
| 其它位置参数 | `_parse_args` | 单位名列表 |

`names = opt.names or sorted(registry)` —— 不传单位名就跑全部（有序，便于 diff）。

⚠️ 单位名写错时不再裸抛 `KeyError`：`main.main` 先查 `if name not in registry`，记 `[??] <name>: 未注册（--legacy 才会加入写实单位）` 为失败并 `continue`；跑批前可用 `python -c "from proc.ra2_units import RA2_BUILDERS as R; print(len(R))"` 确认（应为 59）。

### 1.2 每个单位做什么（`main._emit`，严格顺序）

```python
unit = registry[name]()                                   # ① 构建（一次）
glb  = build_glb(unit)                                    # ② 导出
n_anims = sum(1 for a in unit.animations.values() if a)   # ③ 只数非空 clip
verify_glb(glb, expect_anims=n_anims)                     # ④ 结构门禁
(glb_dir / f"{name}.glb").write_bytes(glb)                # ⑤ 落盘
# ⑥ sprite
udir = spr_dir / name; udir.mkdir(exist_ok=True)
for old in udir.glob("dir_*.png"): old.unlink()           # 清旧命名（dirs 变化时宽度不同）
tiles = render_dirs(unit, dirs=opt.dirs, cell=512)
width = len(str(opt.dirs - 1))                            # 4/8→1 位, 16/32/64→2 位
for k, tile in enumerate(tiles): tile.save(udir / f"dir_{k:0{width}d}.png")
sheet_of(tiles, cols=4 if opt.dirs <= 8 else 8).save(spr_dir / f"{name}_sheet.png")  # 复用已渲染 tile
(udir / "meta.json").write_text(json.dumps(_meta_of(unit, opt.dirs, 512, legacy=...), indent=2, ensure_ascii=False), "utf-8")
# ⑦ 可选序列图
if opt.with_anim:
    action = [a for a, spec in unit.animations.items() if a != "Idle" and spec] or ["Idle"]
    for anim in action:
        anim_strip(unit, anim, frames=6, yaw_deg=45.0, cell=384).save(anim_dir / f"{name}_{anim}.png")
```

关键细节：

- **先删后写** `dir_*.png`：`--dirs 32`（`dir_00`…）与 `--dirs 8`（`dir_0`…）命名宽度不同，不删会混着两份，引擎按固定宽度读会错位。
- **拼板复用已渲染 tile**：`main._emit` 用 `render.sheet_of(tiles, ...)`，不再调 `render_sheet` 二次渲染（旧实现是 2× 白给开销）。
- **GLB 与 sprite 共用同一个 `unit` 实例**：sprite 用 `anim_name=None`（基础姿态），GLB 用整段动画；不存在两次构建导致的几何漂移。
- `_meta_of(unit, dirs, cell, *, legacy=False)` 是 `meta.json` 的唯一来源（字段见 02 篇 §5.1 与 §4.1 下方）。`pivot` 写死 `[0.5, 1.0]`，与渲染器的底部对齐（06 篇 §4.2）配套；`legacy=name in LEGACY_BUILDERS` 决定 `rtsCompliant`。
- `--anim` 的 clip 选择：**跳过 `Idle`**；若只有 Idle（纯静态建筑）则退回 `["Idle"]`。
- 单个单位异常被 `try/except Exception` 捕获：`log.exception("[FAIL] %s", name)` 打印 traceback，`fail += 1`，继续下一个；循环结束 `return 1 if fail else 0`。

### 1.3 控制台输出（logging）

```
[GLB] glb/ra2_allies_grizzly.glb  67,956 B  动画: ['Idle', 'Walk', 'Fire']
[SPR] ra2_allies_grizzly: 32 方向 + sheet + meta 完成
[ANIM] ra2_allies_grizzly/Walk: 6 帧
[LEGACY] gi_soldier: 非 RTS 合规（保留写实动作名，输出到 legacy/ 子目录）
完成：ok=1 fail=0，1 个单位 × 32 方向 → E:\...\generated
```

`[LEGACY]` 是 `WARNING` 级，仅 legacy 单位打印；`[FAIL]` 走 `log.exception`。`[GLB]` 行里的字节数用千分位格式（`f"{len(glb):,}"`）。

---

## 2. `python -m proc.build_ra2`

```powershell
python -m proc.build_ra2                            # 59 个全部
python -m proc.build_ra2 ra2_soviet_apocalypse      # 指定
```

只出 GLB，**不渲染**，因此是 CI 的首选入口（快、无 numpy 依赖）。

### 2.1 `check_rts(unit)` 门禁（`ContractError`）

```python
missing = {"Idle", "Walk", "Fire"} - set(unit.animations)
if missing: raise ContractError(f"{unit.name} 缺动画轨: {sorted(missing)}")
names = [n.name for n in unit.nodes()]
dupes = sorted({n for n in names if names.count(n) > 1})
if dupes: raise ContractError(f"{unit.name} 节点名重复: {dupes}")
unit_type = (unit.meta or {}).get("unitType")
if unit_type not in UNIT_TYPES: raise ContractError(f"{unit.name} meta.unitType 非法: {unit_type!r}")
for n in names:
    if n.startswith(("wl", "wr")) and n[2:3].isdigit():
        raise ContractError(f"{unit.name} 旧轮命名 {n}（应为 wheel_*）")
```

四项检查的含义：

1. **三轨存在**（`spec` 可以为空，因为建筑 `Walk={}` 是合法的）；
2. **节点名唯一**（`build_glb` 里 `_check_unique_names` 是第二道）；
3. **`meta.unitType` 合法**（∈ `rts.UNIT_TYPES`，`meta` 缺失/为空也会被拦）；
4. **旧轮命名拦截**：`wl0`/`wr3` 这类历史命名必须改成 `wheel_l0`。实现是"前缀 `wl`/`wr` 且第 3 个字符是数字"——所以 `wheel_l0` 安全（第 3 字符是 `e`），`wrench` 也安全。

门禁**不检查**：`turret` 是否存在（不是所有单位都有）、`barrel`、动画是否真的有通道、`speed` 是否与类型表一致。后两项分别由 `rts.finalize`（meta 推断/校验）与 `verify_glb`（结构/动画数）分担；`speed` 查表由 `rts.infer_meta` 保证（`finalize` 出口默认就是查表值）。

### 2.2 输出与汇总（logging）

```
[OK] ra2_allies_grizzly.glb  67,956 B  anims=['Idle', 'Walk', 'Fire']  wheel_*=1 turret=1
[FAIL] ra2_xxx: weld 后顶点 70000 超 uint16 上限（65535）
完成：ok=58 fail=1 wheel_*=19 turret=14 → E:\...\generated\glb
```

- 每个单位独立 `try/except`：一个失败不影响后续，`log.exception("[FAIL] %s", name)` 打印完整 traceback；
- `wheel_*=N` 统计"含 `wheel*` 节点的单位数"，`turret=N` 统计"含 `turret` 节点的单位数"（实测：59 个 RA2 单位中 wheel 19 个、turret 14 个；含 6 个 legacy 的全量为 21 / 15）；
- 未知单位名记 `[??] <name>: 未定义` 为失败（`fail += 1`）而非抛 `KeyError`；
- `main()` 返回 1 当且仅当有失败；`python -m proc.build_ra2` 用 `raise SystemExit(main())` 把退出码传出去。

---

## 3. `python -m proc.check_symmetry`

```powershell
python -m proc.check_symmetry                       # 59 个
python -m proc.check_symmetry ra2_soviet_squid
```

### 3.1 算法

```python
GRID = 50.0                                    # 0.02 格量化
world_verts = 所有节点 parts 的顶点 × 世界矩阵（静态 TRS，不含动画）
keys = {(round(x*50), round(y*50), round(z*50))}
for 每个 z≠0 的顶点 k:
    if 在 ±1 邻格里存在 (kx+dx, ky+dy, -kz+dz)  → 有镜像孪生
    else → 计入 unmirrored
```

- **只查静态几何**：动画里的镜像（如两条腿摆动）不算；
- **0.02 格容差 + ±1 邻格**：消除浮点边界误报；
- **中心线顶点（`k.z == 0`）豁免**：它们自身就在对称面上；
- 返回 `(顶点键数, 失配数, 前 6 个样例坐标)`。

### 3.2 白名单 `ALLOWED`（真实装备本身就偏置）

| 单位 | 理由 |
|---|---|
| `ra2_allies_carrier` | 舰岛/天线（真实航母舰岛在右舷） |
| `ra2_allies_grizzly` | 天线 + 车长舱盖（实车单侧） |
| `ra2_allies_tanya` | 马尾（单束发型） |
| `ra2_allies_gi` / `_seal` / `_paratrooper` / `ra2_soviet_paratrooper` / `_conscript` / `_desolator` / `ra2_allies_sniper` / `ra2_soviet_boris` / `_flak_trooper` / `_tesla_trooper` / `_ivan` | 手持武器（单侧） |

命中白名单时输出 `OK*`，否则 `ASYM` 并计入失败数。**新增单侧件时，正确做法是加白名单并写明理由，而不是随手镜像一个假零件来"骗过"检查。**

### 3.3 输出（logging，`check_symmetry.main(argv=None) -> int`）

```
[ ok ] ra2_soviet_rhino                        verts= 1098 unmirrored=   0
[OK* ] ra2_allies_grizzly                      verts= 1134 unmirrored=  36   [已知单侧: 天线+车长舱盖（实车单侧）]
[ASYM] ra2_xxx                                 verts= 1200 unmirrored=   8   (0.12,0.74,0.31); ...
--- 1/59 个单位存在非预期 z 不对称（白名单单侧件除外）
```

`verts` 是**去重后的量化顶点键数**（不是 GLB 的顶点数，也不等于 07 篇的 `v`），`unmirrored` 是失配顶点数。全量 59 个 RA2 单位实测 `0/59` 非预期不对称（`python -m proc.check_symmetry` 约 1 s）。输出改为 `logging`（`%(message)s`），`main(argv=None) -> int` 返回 1 当且仅当有非白名单 ASYM；未知单位名会直接 `KeyError`（该入口不吞异常）。

---

## 4. 产物目录与命名

```
generated/
├─ glb/
│  ├─ ra2_allies_grizzly.glb          # <单位名>.glb（59 个 RA2）
│  └─ …
├─ sprites/
│  ├─ ra2_allies_grizzly/
│  │  ├─ dir_00.png … dir_31.png      # 宽度 = len(str(dirs-1))
│  │  └─ meta.json
│  ├─ ra2_allies_grizzly_sheet.png    # 拼板（≤8 向 4 列 / 16·32·64 向 8 列）
│  └─ …
├─ anim/
│  └─ ra2_allies_grizzly_Walk.png     # 仅 --anim；<unit>_<Clip>.png
└─ legacy/                            # 6 个 legacy 单位（仅 --legacy）
   ├─ glb/<unit>.glb                  # 与 RA2 的 generated/glb 隔离
   ├─ sprites/<unit>/dir_NN.png + meta.json + <unit>_sheet.png
   └─ anim/<unit>_<Clip>.png
```

> **legacy 物理隔离**：`main.main` 对 legacy 单位把 `out_root` 换成 `out / "legacy"`（`main._emit` 里的 `glb/`、`sprites/`、`anim/` 都相对它），所以 `--legacy` 不会把 legacy 混进 RA2 目录。当前产物快照：`generated/glb` 59 个 RA2 GLB（≈2.6 MB）；`generated/legacy/glb` 6 个；`generated/sprites` 目前只有 `ra2_allies_grizzly`（32 向 + 拼板）；`generated/legacy/sprites` 有 6 个 legacy 的 32 向 sprite + 拼板；`generated/anim` 有 grizzly 的 Walk/Fire 序列图，`generated/legacy/anim` 有 6 个 legacy 的序列图。**sprite 未全量生成**（全量 32 向约 22 分钟量级），不要写死 sprite 文件数量。

命名契约（三处必须一致）：

```
units/<照片名>.<ext>  ⟷  def build_<照片名>()  ⟷  generated/glb/<照片名>.glb
                                                    generated/sprites/<照片名>/
```

`RA2_BUILDERS` 的 key 就是"去掉 `build_` 前缀的函数名"，所以**函数名 = 文件名 = 照片名**，没有别名映射层。legacy 用另一张表 `units.BUILDERS`（6 个 key），产物在 `generated/legacy/` 下同名。

### 4.1 `meta.json` schema

```jsonc
{
  "name": "<单位名>",
  "unitType": "tracked|wheeled|infantry|dog|air|sea|building",
  "speed": 3.2,
  "walkCycleDistance": 1.26,          // 可选：仅 Walk 非空且类型有 CYCLE_DISTANCE_BY_TYPE 时
  "rtsCompliant": true,               // RA2=true；legacy=false
  "sprite": {
    "dirs": 32,                       // 与 --dirs 一致
    "cell": 512,
    "yaw0": "front(+x)",
    "yawStep": 11.25,                 // 360/dirs
    "pivot": [0.5, 1.0]               // 水平居中、垂直底部
  },
  "anims": {                          // 只含非空 clip；由 model.anim_extras 生成
    "Idle": { "duration": 4,   "loop": true },
    "Walk": { "duration": 0.7, "loop": true, "cycleDistance": 1.26 },
    "Fire": { "duration": 0.3, "loop": false }
  }
}
```

legacy 的 meta.json 没有 `unitType/speed/walkCycleDistance`（`unit.meta` 为空 dict），只有 `name/rtsCompliant:false/sprite/anims`；`anims` 里的 `loop` 来自 `LEGACY_LOOP_ANIMS`（含 `Walk`/`Run` 等），与 GLB extras 逐字段一致。

生成代码（`main._meta_of`）：

```python
anims = {name: anim_extras(unit, name, spec)
         for name, spec in unit.animations.items() if spec}      # 唯一来源，不传 loop_names
return {"name": unit.name,
        **{k: v for k, v in unit.meta.items()},                 # unitType/speed/walkCycleDistance
        "rtsCompliant": not legacy,
        "sprite": {"dirs": dirs, "cell": cell, "yaw0": "front(+x)",
                   "yawStep": 360.0 / dirs, "pivot": [0.5, 1.0]},
        "anims": anims}
```

`anim_extras` 返回 `{"duration": round(anim_duration(spec), 3), "loop": name in unit.loop_anims[, "cycleDistance": ...]}`；`glb.build_glb` 写 `animations[i].extras` 时调用**同一个**函数（两边都不传 `loop_names`，统一走 `unit.loop_anims`），所以 `meta.json.anims` 与 GLB extras 对 RA2 与 legacy 都逐字段一致。

注意 `duration` 在 JSON 里可能写成 `4`（Python float 4.0 被 `json` 序列化为 `4`）——解析端按 number 处理即可。

---

## 5. 构建时间与体积（实测）

| 阶段 | 实测 | 说明 |
|---|---|---|
| `build_*()` | 每单位毫秒级 | 纯 Python 拼 `Mesh` + 列表拷贝 |
| `build_glb` | 单单位 < 0.1 s | weld 的 27 次邻域查表是主要常数；blake2b 摘要缓存命中后同形轮子不重复打包 |
| `python -m proc.build_ra2`（59 个） | **约 4.5–5.7 s** | 建模 + `check_rts` + `build_glb` + `verify_glb` + 写盘 + 日志 |
| `python -m proc.check_symmetry`（59 个） | **约 0.7–1.1 s** | 纯静态几何审计 |
| `render_dirs(32)` | **约 22–25 s / 单位** | 32 方向 × 每方向约 367–521 面 × 3× 超采样绘制 + 12 次 bleed（numpy） |
| 全量 59 单位（32 向） | 约 22 分钟量级 | 瓶颈在 `_bleed_rgb`（单 tile 约 0.6 s，占 ~85%），不在 GLB 也不在 `_collect`（约 0.05 s） |

体积（实测，见 07 篇全表）：

- GLB：RA2 共 **59 个 / 2,680,368 B ≈ 2.6 MB**，单文件 7 KB（`ra2_soviet_bunker`，7,032 B）– 85 KB（`ra2_allies_paratrooper`，86,788 B）；legacy 6 个在 `generated/legacy/glb/`，59 KB（`intruder`）– 170 KB（`grizzly_tank`，173,648 B）；
- sprite：512² RGBA PNG 实测约 10–47 KB/张（grizzly 32 向平均约 33 KB），32 向合计约 1 MB；拼板约 1.2–1.7 MB/张；
- `anim` 序列图：384×6 帧约 40–165 KB/张。

**只改 GLB 时用 `build_ra2`**（不渲染），可以省掉 99% 的时间。

---

## 6. 确定性（能否进 git / 做二进制回归）

| 产物 | 确定性 | 依据 |
|---|---|---|
| GLB | ✅ 字节级确定 | 无时间戳/无随机；字典插入序在 Py3.7+ 保序；`json.dumps` 无 `sort_keys` 但 key 顺序由代码固定 |
| sprite 目录 PNG | ✅ 确定 | painter 排序是稳定排序（`list.sort`），无抖动/无随机采样 |
| `meta.json` | ✅ 确定 | 同上 |

所以 `generated/` 可以入库，用 `git diff --stat` 就能看出"哪些单位被改动了"。**注意**：任何影响全部资产的改动（`UV_SCALE`、`smooth_deg`、`mat_*`、材质参数、`pad`、`SS`、`CAM`）会让 65 个 GLB / 全部 PNG 一起变化 —— 这类提交请在信息里写明"全量重导出"。

---

## 7. 接 CI 的最小配置

```yaml
# 示例（GitHub Actions / GitLab CI 同理）
- run: pip install -e ".[dev]"            # pillow + numpy（+ 可选 pytest）
- name: 单元测试 + golden 基线
  run: python -m unittest discover -s tests -t .     # 100 个 case，约 30–40 s（含多进程用例）；非 0 即失败
- name: GLB 合规门禁
  run: python -m proc.build_ra2                      # 退出码 1 即失败（三轨/节点名唯一/unitType/旧轮命名/结构/顶点上限）
- name: 对称审计
  run: python -m proc.check_symmetry                  # 非白名单 ASYM 即失败
- name: 产物确定性
  run: git diff --exit-code -- generated/             # 保证入库产物与代码同步
```

- 测试（`tests/`，100 case）已经覆盖"节点名唯一 / 三轨 / Walk 0.7s / meta 合法 / GLB 结构 / golden 哈希 / CLI 端到端 / legacy 隔离"，**不再需要手写一次性检查脚本**（旧文档里"建议再加一条节点名唯一性检查"已由 `tests/test_assets.py:test_node_names_unique` 与 `check_rts` 覆盖）。
- `python -m proc.build_ra2` 与 `tests/test_glb.py:test_generated_dir_matches_builders` 一起保证"入库 GLB 与当前 builder 一致"。
- 可选外部校验（需自备 node/npm）：`node tools/validate_glb.mjs` 调 Khronos glTF-Validator 校验 `generated/glb` 与 `generated/legacy/glb`，实测 **65/65 个 GLB errors=0 / warnings=0**（59 RA2 + 6 legacy）；退出码 0/1/2 = 无 error / 有 error / 运行失败。它覆盖 `verify_glb` 不做的数值级校验，适合进 CI 前跑一次，**不是运行依赖**。
- 仓库远端：`origin = https://github.com/yunmapper-tomas-lee/RTS-glb-assets`（默认分支 `main`；本地分支为 `master`，推送时推 `main`）。

---

## 8. 常见运行问题

| 现象 | 原因 | 解决 |
|---|---|---|
| `ImportError: attempted relative import` | 直接 `python proc/main.py` | 用 `python -m proc.main`，且在仓库根目录执行 |
| `[??] ra2_allies_xxx: 未注册` | 单位名拼错/函数没以 `build_` 开头（legacy 需 `--legacy`） | 查 `RA2_BUILDERS` / `units.BUILDERS` 的 key（=函数名去掉 `build_`）；`main` 会记失败并返回 1 |
| `ModuleNotFoundError: PIL` | 没装 Pillow | `pip install pillow`（`build_ra2` 不需要） |
| `ModuleNotFoundError: numpy` | 没装 numpy | `pip install numpy`（只有渲染需要，`_bleed_rgb`） |
| `--dirs 非法：…` | 传了 4/8/16/32/64 以外的值 | 用 `render.DIR_CHOICES` 里的值；`--dirs 12` 之类会 `SystemExit` |
| sprite 只有 8 张但引擎要 32 | 上次跑的是 `--dirs 8`，本次没跑 | 重跑 `--dirs 32`；旧 `dir_*.png` 会被自动清理 |
| `dir_00.png` 和 `dir_0.png` 同时存在 | 早期版本残留（当前 `main.py` 会删 `dir_*.png`） | 手动删目录后重跑 |
| `verify_glb` 报"动画数 N != M" | `expect_anims` 用了 `len(animations)` 而不是非空数 | 用 `sum(1 for a in anims.values() if a)` |
| `[FAIL] … 超 uint16 上限` | weld 后单 primitive 顶点 ≥ 65535 | 降段数/拆节点（05 篇 §8.2） |
| `GLBError: 矩阵奇异：节点 scale 含 0` | 某节点静态 `scale` 含 0 | 静态 `scale` 不要写 0（动画里可以用 `s=0.001` 做显隐） |
| `ContractError: … 缺动画轨` / `节点名重复` / `meta.unitType 非法` | 绕过 `rts.finalize` 或手拼 `Unit` | 走 `finalize(...)` 出口；`unit_type=` 覆盖类型 |
| `RenderError: 无可见面` | 背面剔除/朝外校准把所有面剔掉，或空 Unit | 检查几何与 `iter_world_faces` 朝外校准（03 篇 §3.2） |
