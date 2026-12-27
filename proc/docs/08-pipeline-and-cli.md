# 08 · 流水线、CLI 与产物

三个入口，职责不重叠：

| 入口 | 作用 | 是否渲染 | 是否有 RTS 门禁 | 退出码 |
|---|---|---|---|---|
| `python -m proc.main` | GLB + N 向 sprite + meta.json（+ 可选序列图） | ✅ | ❌（只跑 `verify_glb`） | 恒 0（异常直接抛栈） |
| `python -m proc.build_ra2` | 只出 GLB | ❌ | ✅ `check_rts` + `verify_glb` | 有失败 → 1 |
| `python -m proc.check_symmetry` | 只审计，不出文件 | ❌ | — | 有 ASYM → 1 |

三个都在 `proc/` 包内，必须**以模块方式**运行（`-m`），因为它们用相对导入（`from .glb import ...`）。直接 `python proc/main.py` 会 `ImportError: attempted relative import with no known parent package`。

---

## 1. `python -m proc.main`

```powershell
python -m proc.main                                  # 全部 RA2（59），32 向，512px
python -m proc.main ra2_allies_grizzly ra2_soviet_kirov
python -m proc.main --dirs 16                        # 或 --dirs=16
python -m proc.main --anim                           # 额外输出 6 帧序列图
python -m proc.main --legacy                         # 追加 6 个 legacy 单位
python -m proc.main ra2_allies_grizzly --dirs 8 --anim
```

### 1.1 参数解析（`main._parse_dirs` + `main.main`）

| 参数 | 解析方式 | 说明 |
|---|---|---|
| `--dirs N` / `--dirs=N` | `_parse_dirs` 顺序扫描，遇到即返回 | 只接受 **8 / 16 / 32**，否则 `SystemExit("--dirs 只支持 8/16/32，收到 N")`；缺省 32 |
| `--anim` | `"--anim" in argv` | 生成 `generated/anim/<unit>_<Clip>.png` |
| `--legacy` | `"--legacy" in argv` | 把 `units.BUILDERS` 的 6 个并入注册表（**同名覆盖 RA2**） |
| 其它位置参数 | `[a for a in argv if not a.startswith("--") and not a.isdigit()]` | 单位名列表；**纯数字会被丢弃**（所以 `--dirs 16` 的 `16` 不会当单位名） |

`names = args or sorted(registry)` —— 不传单位名就跑全部（有序，便于 diff）。

⚠️ 单位名写错时 `registry[name]` 抛 `KeyError`，**没有友好提示**（`build_ra2.py` 才有 `[??] 未定义`）。跑批前先用 `python -c "from proc.ra2_units import RA2_BUILDERS as R; print(len(R))"` 确认名字。

### 1.2 每个单位做什么（严格顺序）

```python
unit = registry[name]()                                   # ① 构建（一次）
glb  = build_glb(unit)                                    # ② 导出
n_anims = sum(1 for a in unit.animations.values() if a)   # ③ 只数非空 clip
verify_glb(glb, expect_anims=n_anims)                     # ④ 结构断言
(glb_dir / f"{name}.glb").write_bytes(glb)                # ⑤ 落盘
# ⑥ sprite
udir = spr_dir / name; udir.mkdir(exist_ok=True)
for old in udir.glob("dir_*.png"): old.unlink()           # 清旧命名（dirs 变化时宽度不同）
tiles = render_dirs(unit, dirs=dirs, cell=512)
width = len(str(dirs - 1))                                # 8→1 位, 16/32→2 位
for k, tile in enumerate(tiles): tile.save(udir / f"dir_{k:0{width}d}.png")
render_sheet(unit, cell=512, dirs=dirs).save(spr_dir / f"{name}_sheet.png")
(udir / "meta.json").write_text(json.dumps(_meta_of(unit, dirs, 512), indent=2, ensure_ascii=False), "utf-8")
# ⑦ 可选序列图
if with_anim:
    action = [a for a, spec in unit.animations.items() if a != "Idle" and spec] or ["Idle"]
    for anim in action:
        anim_strip(unit, anim, frames=6, yaw_deg=45.0, cell=384).save(anim_dir / f"{name}_{anim}.png")
```

关键细节：

- **先删后写** `dir_*.png`：`--dirs 32`（`dir_00`…）与 `--dirs 8`（`dir_0`…`dir_7`）命名宽度不同，不删会混着两份，引擎按固定宽度读会错位。
- **GLB 与 sprite 共用同一个 `unit` 实例**：sprite 用 `anim_name=None`（基础姿态），GLB 用整段动画；不存在两次构建导致的几何漂移。
- `_meta_of(unit, dirs, cell)` 是 `meta.json` 的唯一来源（字段见 02 篇 §5.1）。`pivot` 写死 `[0.5, 1.0]`，与渲染器的底部对齐（06 篇 §4.2）配套。
- `--anim` 的 clip 选择：**跳过 `Idle`**；若只有 Idle（纯静态建筑）则退回 `["Idle"]`。

### 1.3 控制台输出

```
[GLB] glb/ra2_allies_grizzly.glb  67,504 B  动画: ['Idle', 'Walk', 'Fire']
[SPR] ra2_allies_grizzly: 8 方向 + sheet + meta 完成
[ANIM] ra2_allies_grizzly/Walk: 6 帧
```

`[ANIM]` 行在 `main.py` 尾部（`print(f"[ANIM] {name}/{anim}: 6 帧")`）。

---

## 2. `python -m proc.build_ra2`

```powershell
python -m proc.build_ra2                            # 59 个全部
python -m proc.build_ra2 ra2_soviet_apocalypse      # 指定
```

只出 GLB，**不渲染**，因此是 CI 的首选入口（快、无 numpy 依赖）。

### 2.1 `check_rts(unit)` 门禁

```python
anims = set(unit.animations)
missing = {"Idle","Walk","Fire"} - anims
if missing: raise AssertionError(f"{unit.name} 缺动画轨: {missing}")
for n in [n.name for n in unit.nodes()]:
    if n.startswith(("wl","wr")) and n[2:3].isdigit():
        raise AssertionError(f"{unit.name} 旧轮命名 {n}（应为 wheel_*）")
```

两条检查的含义：

1. **三轨存在**（`spec` 可以为空，因为建筑 `Walk={}` 是合法的）；
2. **旧轮命名拦截**：`wl0`/`wr3` 这类历史命名必须改成 `wheel_l0`。实现是"前缀 `wl`/`wr` 且第 3 个字符是数字"——所以 `wheel_l0` 安全（第 3 字符是 `e`），`wrench` 也安全。

门禁**不检查**：`turret` 是否存在（不是所有单位都有）、`barrel`、节点名唯一性、动画是否真的有通道。那些由 `_finalize` 与 `verify_glb` 分担。

### 2.2 输出与汇总

```
[OK] ra2_soviet_rhino.glb  60,412 B  anims=['Idle','Walk','Fire']  wheel_*=1 turret=1
[FAIL] ra2_xxx: weld 后顶点 70000 超 uint16 上限
完成：ok=58 fail=1 wheel_*=40 turret_*=24 → E:\...\generated\glb
```

- 每个单位独立 `try/except`：一个失败不影响后续；
- `wheel_*=N` 统计"含 `wheel*` 节点的单位数"，`turret=N` 统计"含 `turret` 节点的单位数"（实测：59 个 RA2 单位中 wheel 19 个、turret 14 个；含 6 个 legacy 的全量为 21 / 15）；
- 任何失败 → `raise SystemExit(main())` 返回 1。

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

### 3.3 输出

```
[ ok ] ra2_soviet_rhino                        verts= 3294 unmirrored=   0
[OK* ] ra2_allies_grizzly                      verts= 6174 unmirrored=  12   [已知单侧: 天线+车长舱盖（实车单侧）]
[ASYM] ra2_xxx                                 verts= 1200 unmirrored=   8   (0.12,0.74,0.31); ...
--- 1/59 个单位存在非预期 z 不对称（白名单单侧件除外）
```

`verts` 是**去重后的量化顶点键数**（不是顶点总数），与 GLB 的顶点数不同。

---

## 4. 产物目录与命名

```
generated/
├─ glb/
│  ├─ ra2_allies_grizzly.glb          # <单位名>.glb
│  └─ …（59 + 6 legacy）
├─ sprites/
│  ├─ ra2_allies_grizzly/
│  │  ├─ dir_00.png … dir_31.png      # 宽度 = len(str(dirs-1))
│  │  └─ meta.json
│  ├─ ra2_allies_grizzly_sheet.png    # 拼板（8 向 4 列 / 16·32 向 8 列）
│  └─ …
└─ anim/
   └─ ra2_allies_grizzly_Walk.png     # 仅 --anim；<unit>_<Clip>.png
```

命名契约（三处必须一致）：

```
units/<照片名>.<ext>  ⟷  def build_<照片名>()  ⟷  generated/glb/<照片名>.glb
                                                    generated/sprites/<照片名>/
```

`RA2_BUILDERS` 的 key 就是"去掉 `build_` 前缀的函数名"，所以**函数名 = 文件名 = 照片名**，没有别名映射层。

### 4.1 `meta.json` schema

```jsonc
{
  "name": "<单位名>",
  "unitType": "tracked|wheeled|infantry|dog|air|sea|building",
  "speed": 3.2,
  "walkCycleDistance": 1.26,          // 可选：仅 Walk 非空且类型有 _CYCLE 时
  "sprite": {
    "dirs": 8,                        // 与 --dirs 一致
    "cell": 512,
    "yaw0": "front(+x)",
    "yawStep": 45.0,                  // 360/dirs
    "pivot": [0.5, 1.0]               // 水平居中、垂直底部
  },
  "anims": {                          // 只含非空 clip
    "Idle": { "duration": 4,   "loop": true },
    "Walk": { "duration": 0.7, "loop": true, "cycleDistance": 1.26 },
    "Fire": { "duration": 0.3, "loop": false }
  }
}
```

生成代码（`main._meta_of`）：

```python
anims[name] = {"duration": round(anim_duration(spec), 3), "loop": name in ("Idle","Walk","Move")}
if name == "Walk" and unit.meta.get("walkCycleDistance"):
    anims[name]["cycleDistance"] = unit.meta["walkCycleDistance"]
return {"name": unit.name, **unit.meta, "sprite": {...}, "anims": anims}
```

注意 `duration` 在 JSON 里可能写成 `4`（Python float 4.0 被 `json` 序列化为 `4`）——解析端按 number 处理即可。

---

## 5. 构建时间与体积

无法在此环境实测（本机无 Python），但可以从代码结构定性给出：

| 阶段 | 复杂度 | 说明 |
|---|---|---|
| `build_*()` | 每单位毫秒级 | 纯 Python 拼 `Mesh` + 列表拷贝 |
| `build_glb` | O(三角形数 × 邻域查找) | weld 的 27 次查表是主要常数；单单位 < 0.1 s |
| `render_dirs(32)` | **主导项** | 32 方向 × 每方向约 1900 面 × 3× 超采样绘制 + 12 次 bleed（numpy） |
| 全量 59 单位（32 向） | 数十秒～分钟级 | 瓶颈在 PIL，不在 GLB |

体积（实测，见 07 篇全表）：

- GLB：7 KB（`ra2_soviet_wall`）– 246 KB（legacy `grizzly_tank`）；RA2 主体 54–85 KB；
- sprite：512² RGBA PNG ≈ 30–80 KB/张 × dirs × 单位数（32 向时单个重型单位 ≈ 2 MB）；
- `anim` 序列图：384×6 帧 ≈ 100 KB/张。

**只改 GLB 时用 `build_ra2`**（不渲染），可以省掉 90% 的时间。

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
- run: pip install pillow numpy
- name: GLB 合规门禁
  run: python -m proc.build_ra2                    # 退出码 1 即失败（三轨/命名/结构/顶点上限）
- name: 对称审计
  run: python -m proc.check_symmetry                # 非白名单 ASYM 即失败
- name: 产物确定性
  run: git diff --exit-code -- generated/           # 保证入库产物与代码同步
```

建议再加一条**节点名唯一性**检查（当前没有，见 09 篇 §5）：

```powershell
python -c "from proc.ra2_units import RA2_BUILDERS as R; import sys; \
bad=[n for n,b in R.items() if len({x.name for x in b().nodes()})!=len(b().nodes())]; print(bad); sys.exit(1 if bad else 0)"
```

---

## 8. 常见运行问题

| 现象 | 原因 | 解决 |
|---|---|---|
| `ImportError: attempted relative import` | 直接 `python proc/main.py` | 用 `python -m proc.main`，且在仓库根目录执行 |
| `KeyError: 'ra2_allies_xxx'` | 单位名拼错/函数没以 `build_` 开头 | 查 `RA2_BUILDERS` 的 key（=函数名去掉 `build_`） |
| `ModuleNotFoundError: PIL` | 没装 Pillow | `pip install pillow`（`build_ra2` 不需要） |
| `ModuleNotFoundError: numpy` | 没装 numpy | `pip install numpy`（只有渲染需要，`_bleed_rgb`） |
| sprite 只有 8 张但引擎要 32 | 上次跑的是 `--dirs 8`，本次没跑 | 重跑 `--dirs 32`；旧 `dir_*.png` 会被自动清理 |
| `dir_00.png` 和 `dir_0.png` 同时存在 | 早期版本残留（当前 `main.py` 会删 `dir_*.png`） | 手动删目录后重跑 |
| `verify_glb` 报"动画数 N != M" | `expect_anims` 用了 `len(animations)` 而不是非空数 | 用 `sum(1 for a in anims.values() if a)` |
| `[FAIL] … 超 uint16 上限` | weld 后顶点 ≥ 65535 | 降段数/拆节点（05 篇 §8.2） |
| `ValueError: 矩阵奇异` | 某节点 `scale` 含 0 | 静态 `scale` 不要写 0（动画里可以用 `s=0.001` 做显隐） |
