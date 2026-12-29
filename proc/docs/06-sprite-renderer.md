# 06 · sprite 渲染器（`render.py` 完全参考）

渲染器是一个**纯 CPU 的斜轴（2.5D）painter**：把每个面投影成 2D 多边形，按深度从远到近填充，得到 RA2 那种"等轴测斜视角"的 sprite。它不追求物理正确，追求**稳定、可重复、边缘干净**（RTS 精灵图需要大量方向帧，任何抖动/黑边都会在游戏里被放大）。

`render.py` 共 538 行：投影/光照/painter/超采样/RGB bleed/共享视窗/拼板。两个入口约定：

- 方向数只接受 **`DIR_CHOICES = (4, 8, 16, 32, 64)`**（`render.validate_dirs`，非法值 `raise RenderError`）。
- 渲染失败（无可见面 / 方向数非法）统一 `raise RenderError`，不是 `assert`。

产出：`generated/sprites/<unit>/dir_NN.png`（512×512 RGBA）、`<unit>_sheet.png`、`--anim` 时的 6 帧序列图；legacy 单位在 `generated/legacy/` 下同样结构。

---

## 1. 相机与投影（为什么是这个角度）

```python
_D, _H = 1.0, 1.4
_n  = sqrt(2*_D² + _H²) = sqrt(3.96) = 1.98997
CAM = (0.50252, 0.70353, 0.50252)      # 物体 → 相机 的单位向量
```

- 相机位于 `(d, h, d)` 方向：正前偏右 45°、俯视。
- **仰角** = `asin(0.70353) ≈ 44.7°`（`atan(h/(√2·d)) = atan(1.4/1.4142) ≈ 44.7°`）。这是 RA2/红警系斜视角的经典取值：既能看到顶面（甲板、舱盖），又能看到正面（首上装甲、炮口）和侧面（履带、车轮）。
- `up` 对准世界 `+y`，所以**屏幕垂直轴严格对应世界高度**（不是透视相机的倾斜 up）。这就是 `EY` 的来源：

```python
EX = (0.7071, 0.0, -0.7071)                                  # 屏幕右：世界 +x/-z 的对角
EY = normalize(0.7071*CAM.y, -1.4142*CAM.x, 0.7071*CAM.y)
   ≈ (0.49747, -0.71067, 0.49747)                            # 屏幕上
```

`EY.y < 0`：世界高度增加 → `v·EY` 减小 → PIL 的屏幕 y 减小 → **画得更高**（PIL y 轴向下）。

投影就是两次点积（正交投影，无透视）：

```python
def _project(v):  return (dot(v, EX), dot(v, EY))
```

透视会破坏"同一单位 32 向大小一致"和"多单位拼接对齐"，因此**刻意不用透视**。

---

## 2. 每个面的处理

`_mesh_faces(color, verts, faces, shiny=False, center=None, *, mesh=None, uv_verts=None)` 返回 `[(depth, [屏幕点], fill, edge, tex)]`（`tex=None` 时与旧实现一致；带贴图的面 `tex=(贴图数组, 逐顶点UV, wrap, 光照系数)`）：

1. **世界法线 + 朝外校准**：走 `geom.iter_world_faces(verts, faces, center)`（与 GLB 共用的共享面内核，见 03 篇 §3；`center` 缺省 = 该 mesh 世界坐标顶点均值）。重构前 render 自己写了一份 Newell/朝外/归一化，现已删除。
2. **深度**：`depth = dot(面心, CAM)`。
3. **背面剔除**：`facing = dot(n̂, CAM) > 0.01`（`FACE_EPS`）。
   ⚠️ 注释里特别强调：**先归一化再判阈值**，因为阈值是角度判据（≈cos 89.4°）。如果直接拿未归一化的 `n` 与 `CAM` 比较，小面（头、手指、耳朵、半径 0.012 的天线）因 `|n|` 太小会被整体误杀 —— 这是历史 bug。
4. **光照**：

```python
light = AMBIENT + DIFFUSE * max(0, dot(n̂, LIGHT))
if shiny: light += SPEC_STRENGTH * max(0, dot(n̂, HALF))**SPEC_POWER
light = min(light, 1.12)
fill  = color * light                      # clamp 到 255
edge  = color * light * 0.58               # 描边色（同色压暗 42%）
```

参数实测值：

| 常量 | 值 | 说明 |
|---|---|---|
| `LIGHT` | `(-0.3491, 0.8479, 0.3990)` | 由 `(-0.35,0.85,0.40)` 归一化：**左上前方**打光 |
| `AMBIENT` | 0.32 | 暗面最低亮度 |
| `DIFFUSE` | 0.78 | 最强直射：0.32+0.78 = 1.10 |
| 上限 | 1.12 | 轻微过曝，让高光面纯白 |
| `HALF` | `(0.0852, 0.8615, 0.5006)` | Blinn-Phong 半程向量 `normalize(LIGHT+CAM)` |
| `SPEC_STRENGTH` | 0.30 | 金属/玻璃高光强度（`shiny=True`） |
| `SPEC_POWER` | 22 | 高光锐度 |
| `edge` 系数 | 0.58 | 描边压暗 |

**渲染是逐面平直着色（flat）**，没有平滑法线：`render` 只用面法线，而 GLB 用 auto-smooth 顶点法线。所以同一个模型 sprite 会更"块面化"、GLB 更圆润 —— 这是设计取舍（sprite 要的就是硬朗的像素感），不是 bug。

---

## 3. painter 排序与绘制

```python
all_faces.sort(key=lambda f: f[0])          # 按 depth 升序 = 从远到近
for _d, sp, fill, edge in all_faces:
    draw.polygon([to_px(p) for p in sp], fill=fill+(255,), outline=edge+(255,))
```

- `CAM` 指向相机，所以 `depth` 越大越靠近相机；升序排序 → **先画远的**，后画的自然覆盖前面的。
- **没有 z-buffer**。painter 算法对"互相穿插的面"会出错（典型症状：远处细杆穿过近处块体时，杆的片段被整片盖住或整片盖住别人）。缓解手段（按有效性排序）：
  1. 建模时避免深度交叉（细长件不要穿过大块体内部，尽量贴表面）；
  2. 把穿插的部件拆成多个小 `part`（面级别更细 → 排序粒度更细）；
  3. 能拆成独立节点就拆（`render` 是先按 mesh 分面再全局排序，拆不拆网格不影响，但小面片排序更准）。
- 每面都画 `outline`，形成一圈深色描边。描边宽度在 3× 超采样后 ≈ 0.33 px，视觉上是一条细暗线，用来在"同色相邻面"之间提供边界。

---

## 4. 超采样与视窗锁定

### 4.1 `SS = 3`

```python
img = Image.new("RGBA", (cell*SS, cell*SS), (0,0,0,0))   # 512 → 1536²
... 绘制 ...
rgb_s = img.convert("RGB").resize((cell,cell), Image.LANCZOS)
a_s   = img.getchannel("A").resize((cell,cell), Image.LANCZOS)
out = rgb_s.convert("RGBA"); out.putalpha(a_s)
```

- 3× 超采样 = 边缘抗锯齿（多边形边缘在降采样时被平均）。
- 内存：1536×1536 RGBA ≈ 9.4 MB/帧；32 向串行处理，峰值约 2 张（原图 + numpy 副本）。

### 4.2 `_lock_of(all_faces, cell, pad)` — 视窗锁定

```python
xs, ys = 投影后全部顶点
span  = max(max_x-min_x, max_y-min_y) or 1.0     # 退化（单点/退化面）时不除零
scale = cell*SS*(1-2*pad)/span
ox    = cell*SS/2            - (min_x+max_x)/2 * scale
oy    = cell*SS*(1-pad)      - max_y*scale
```

性质：

| 性质 | 含义 | 为什么重要 |
|---|---|---|
| `span` 取**长边** | 正方形 cell 里等比缩放，留白在短边 | 不同朝向的单位不会被拉伸 |
| 水平居中 | `ox` 让包围盒中心落在 cell 中心 | 转向时模型不会左右漂移（RTS 里漂移会被看成"抖动"） |
| 底部对齐 + `pad` | `oy` 让最高点落在 `cell*(1-pad)`，即底部留 `pad` | 脚/轮触地线一致；`pivot=[0.5,1.0]` 才成立 |
| 同一 `lock` 复用 | `render_dirs` 对**所有方向的并集**求一次 lock；`anim_strip` 对整段动画求并集 | 换向/换帧时模型缩放不跳；否则每帧独立居中 → 走路时"原地踏步不位移"、爆炸时画面乱缩 |

`pad` 默认 0.06（`render_unit`/`render_dirs`），`anim_strip` 默认 0.08（序列图更宽松）。

**`render_dirs` 的两阶段（当前实现）**：

```python
pose = sample_anim(unit, anim_name, t) if anim_name else None
parts = _world_parts(unit, pose)              # ① 世界坐标只算一次（所有方向复用）
step  = 360.0 / dirs
collected = [_collect_from_parts(parts, k * step) for k in range(dirs)]  # ② 逐方向只做绕 y 旋转
union = [f for fs in collected for f in fs]
lock  = _lock_of(union, cell, pad)            # ③ 所有方向的并集求一次 lock
return [_draw(fs, lock, cell) for fs in collected]
```

- 测试钉住：`_world_parts` 只调用 1 次、`_lock_of` 只调用 1 次（`tests/test_render.py:test_render_dirs_uses_one_shared_lock` / `test_render_dirs_walks_node_tree_once`）。
- 因此 32→16→8→4 不只是"取偶数下标同源"，**换向时模型缩放也不跳**（旧实现是每个方向独立 `render_unit`，每向各自 lock → 换向时模型大小"呼吸"）。
- 便捷入口 `_collect(unit, yaw_deg, pose)` 仍保留（内部 = `_world_parts` + `_collect_from_parts`），`anim_strip` 用它；`render_dirs` 不走它，避免重复算世界坐标。
- 无可见面时 `render_unit` / `render_dirs` / `_collect` 都 `raise RenderError("无可见面（检查背面剔除与朝外校准）")`。

**性能实测**（本机，`ra2_allies_grizzly`，512² tile、SS=3）：`_world_parts` ~0.002 s，`_collect_from_parts`（单方向）~0.01 s，`_lock_of` ~0.001 s；单 tile `_draw` 约 0.7 s（其中 `_bleed_rgb` 约 0.6 s），32 向整单位约 22–25 s。**旧实现单 tile ~6.4 s（其中 `_bleed_rgb` 约 6.5 s，占 97%）**。`_collect` 不是瓶颈（旧文档"32× 顶点变换是瓶颈"的说法已按实测更正）；世界坐标缓存仍然保留，因为它同时是"共享 lock 的并集"所需。

---

## 5. RGB bleed：为什么必须做，以及为什么不能直接用 RGBA resize

### 5.1 问题

透明像素的 RGB 默认是 `(0,0,0)`。用 LANCZOS 对**预乘 alpha** 的 RGBA 图降采样时，透明像素会把黑色"漏"进边缘（暗边/黑边）。RTS 的 sprite 边缘本来就是半透明过渡，最严重。

### 5.2 两个修复叠加（缺一不可）

```python
# ① RGB 扩散（_bleed_rgb，12 次迭代，4 邻域）
# 重构后：只处理"未填色且 4 邻域至少有一个已填色"的前沿（frontier），
# 逐前沿像素按 4 邻域累加（运算顺序与原全图实现一致 → 结果逐位相同）
for _ in range(12):
    count = 上/下/左/右 四个方向的已填色邻域计数
    frontier = (~known) & (count > 0)
    if not frontier.any(): break
    ys, xs = np.nonzero(frontier)
    for dy, dx in ((1,0),(-1,0),(0,1),(0,-1)):
        add = known[ys+dy, xs+dx]
        weight += add; acc += rgb[ys+dy, xs+dx] * add
    rgb[ys, xs] = acc / max(weight, 1e-6); known[ys, xs] = True
```

把不透明像素的 RGB 向透明区扩散 12 圈（足够覆盖 3× 超采样的降采样核），**alpha 通道完全不动**。这样半透明边缘插值时取到的是"旁边的真实颜色"，不是黑。

**为什么不是逐次全图扩散**：旧实现每轮对整幅 1536² 图做 4 次 shift + float 累加，单张 512 tile 约 6.5 s（占 97%）；但公式上每轮只有"与已知像素相邻的未填像素"会被写入，即只向外扩一圈。新实现只取这一圈前沿，代价从 O(iter·W·H) 降到 O(iter·周长)，**结果与旧实现逐位一致**（`tests/test_render.py:test_fast_bleed_matches_reference` 用重构前的全图实现做基准逐像素比对；`test_fully_opaque_and_fully_transparent_shortcut` 钉住两个短路分支）。实测 `_bleed_rgb` 本身 **7.5 s → 0.61 s（约 12×）**，整体单 tile 约 6.4 s → 0.7 s。

```python
# ② RGB 与 alpha 分离缩放
rgb_s = img.convert("RGB").resize(...)        # 对已 bleed 的 RGB 直接缩
a_s   = img.getchannel("A").resize(...)       # alpha 单独缩
out.putalpha(a_s)                             # 再合成
```

如果直接 `img.resize()`（RGBA），PIL 走**预乘 alpha** 路径：它会先把 RGB 乘 alpha（透明区变 0），缩放，再反预乘——bleed 上去的颜色在透明区会被乘成 0，**暗边会回来**。分离缩放是唯一可靠的写法。

⚠️ `_bleed_rgb` **依赖 numpy**（函数内延迟 `import numpy as np`）。若环境没有 numpy：`_draw` 会 ImportError，整个渲染失败（GLB 导出不受影响，因为它不渲染）。要么装 numpy，要么把 `_bleed_rgb` 改成纯 PIL 实现（会更慢）。

### 5.3 结果验证（肉眼即可）

- 半透明边缘像素的 RGB 应与内侧相邻色接近（不是黑灰）；
- 把 sprite 放大 400% 看轮廓：应有一条**深色描边**（`edge`），而不是一圈**黑雾**；
- 引擎里用双线性过滤放大时不应出现"蓝/紫边"（那是 RGB 与 alpha 不匹配的典型症状）。

---

## 5.5 P1.5：带贴图的面（z-buffer + 双线性/mipmap + 描边）

`Mesh.texture != None` 的面不再用 PIL 多边形填充，改走 `render._draw_textured`（numpy）：

```
world_parts（含 mesh） → _mesh_faces 计算逐顶点 UV/深度（UV 用模型空间，未旋转）
                      → _draw_textured（SS_TEXTURED=2）
                          ├─ 凸多边形边函数掩码
                          ├─ 仿射 UV + 仿射深度（由 3 个顶点解出）
                          ├─ z-buffer（逐像素，越大越近）
                          ├─ mip 级别按屏幕 texel 密度选 → 双线性采样
                          └─ 面描边（边界像素，过深度测试，颜色 = 贴图均值×光照×0.58）
                      → 与旧路径共用 _bleed_rgb + RGB/alpha 分离缩放
```

要点：

- **UV 用未旋转的模型空间顶点**（`_collect_from_parts` 把旋转前坐标传给 `_mesh_faces`），否则纹理随朝向滑动；
- UV/深度在屏幕空间是仿射的，所以按面用 3 个顶点解 `u=a·x+b·y+c` / `z=a·x+b·y+c`，对包围盒整块向量化求值；
- **z-buffer 只在贴图路径**：顶点色 painter 保持原样（逐字节/逐像素与重构前一致，有测试兜底）；
- **mipmap**：`_tex_mips` 用 2×2 盒式平均生成金字塔（缓存），按 `max(|du/dx|·tw, …)` 选级；放大时 level 0 + 双线性；
- **描边**：`inside & ~erode(inside)`，`TEXTURED_EDGES` 可关；颜色用贴图平均色 × 光照 × 0.58，和旧 painter 的 edge 风格一致；
- 实测：grizzly 512px tile 约 **3.7 s**（P1 最近邻版 2.8–4 s，几乎持平；比 SS=3 的逐像素方案省 ~2×）。

实际效果对照：`python tools/demo_textured.py` → `generated/demo_textured/{compare_yaw0,compare_decal_zoom,compare_4dir}.png`（plain 顶点色 vs 迷彩/编号贴图）。

---

## 5.6 P3：CPU 蒙皮

`_world_parts(unit, pose)` 里，当 `mesh.weights` 非空时：

```python
bind = node_globals(unit.root)            # 绑定姿势（静态 TRS）
cur  = node_globals(unit.root, pose)      # 当前姿势
M[j] = cur[j] × inverse(bind[j])          # 每根骨骼的 skin 矩阵
v'   = Σ w · M[j] · v                     # LBS，顶点已在根空间
```

- 骨骼就是普通 `Node`，`pose` 来自同一个 `sample_anim`，所以 Idle/Walk/Fire、关键帧插值、循环语义与刚性动画完全一致；
- skin 矩阵按 `mesh.joints` 元组缓存（同一 mesh 的顶点复用），每个 mesh 最多算一次；
- 蒙皮后的顶点与刚性 mesh 走同一条下游管线（投影/背面剔除/painter 或贴图 z-buffer 光栅），无需分支；
- 无蒙皮单位多出的成本只是两次 `node_globals` 遍历（节点数 ~100，可忽略）；
- **限制**：LBS 无对偶四元数（极端弯折收缩）；逐顶点 Python 循环，骨骼/顶点极多时需向量化。

实际效果对照：`python tools/demo_skin.py` → `generated/skin_demo/{compare_skin,rest_vs_pose}.png`。

---

## 5.7 P3.5：DQS、向量化、多进程

- **蒙皮模式**：`render_unit(..., skinning_mode="lbs"|"dqs")`、`anim_strip`/`render_dirs` 同参数。DQS 用对偶四元数混合（半球对齐 + 归一化），在大角度弯折时比 LBS 少"糖纸"塌陷；GLB 仍只能导出 LBS（glTF 限制），所以这是 **sprite 端可选质量项**。
- **向量化**：`proc/skinning.py` 把 mesh→numpy 顶点/权重矩阵缓存；LBS 用 `einsum("nj,jab,nb->na")` 一次算完整 mesh，DQS 也用矩阵化四元数运算。原先逐顶点 Python 循环已删除。
- **多进程**：`render_dirs(..., jobs=N)` / `anim_strip(..., jobs=N)` 用 `ProcessPoolExecutor`，每个 worker 通过 initializer 持有一份 unit/pose，按方向/帧分块；结果与 `jobs=1` **逐字节一致**（有测试）。CLI：`python -m proc.main --jobs 4`。
  - 实测（grizzly）：8 方向 × 512px，jobs=1 约 14.5s → jobs=8 约 5.7s（2.5×）；16 方向 × 384px 时 jobs=4 只有约 1.2×——Windows 的 spawn 启动 + PIL 结果回传占比高，**大 tile / 多方向才值得开多进程**，小任务建议 jobs=1。
  - 每个 worker 会重新计算一次世界坐标（避免传大列表），所以方向越多、单帧越重，收益越明显。

---

## 6. 三种输出函数

### 6.1 `render_unit(unit, yaw_deg=0.0, anim_name=None, t=0.0, cell=512, pad=0.06, lock=None)`

单张。`anim_name=None` 时用**基础姿态**（节点 TRS 原值，不做动画采样）——这是 `dir_*.png` 的默认：静态待机姿势。

### 6.2 `render_dirs(unit, dirs=32, anim_name=None, t=0.0, cell=512, pad=0.06) -> list[Image]`

```python
validate_dirs(dirs)                           # 只接受 DIR_CHOICES = (4, 8, 16, 32, 64)
parts = _world_parts(unit, pose)              # 世界坐标一次
collected = [_collect_from_parts(parts, k*360/dirs) for k in range(dirs)]
lock = _lock_of(union(collected), cell, pad)  # 全部方向并集，一次
return [_draw(fs, lock, cell) for fs in collected]
```

- 非法 `dirs`（不是 `DIR_CHOICES` 里的 int）→ `raise RenderError("dirs 须为 (4, 8, 16, 32, 64) 之一，收到 …")`；CLI 的 `--dirs` 复用同一集合，`main._dirs_value` 把 `RenderError` 转成 `SystemExit`。
- `yaw_deg = k*360/dirs`（见 02 篇 §2）：`k=0` 为 `+x` 前方。
- **所有方向共用同一个 lock**（见 §4.2 两阶段）。
- 无可见面 → `RenderError`。

### 6.3 `render_sheet(unit, cell=512, anim_name=None, t=0.0, dirs=8, cols=None, gap=8)`

`cols` 默认：`4 if dirs <= 8 else 8`。4 向 = 4×1，8 向 = 4×2，16 向 = 8×2，32 向 = 8×4，64 向 = 8×8。内部先 `render_dirs` 再 `sheet_of`。

### 6.4 `sheet_of(tiles, cols=4, gap=8)`

通用拼板：`rows = ceil(len/cols)`，间距 `gap`，四周各留 `gap`。输出 RGBA 透明底。**`main._emit` 直接用它复用 `render_dirs` 已渲染的 tile**（`sheet = sheet_of(tiles, cols=4 if dirs <= 8 else 8)`），不再调 `render_sheet` 二次渲染（旧实现是 2× 白给开销）。

### 6.5 `anim_strip(unit, anim_name, frames=6, yaw_deg=45.0, cell=384, pad=0.08, gap=6)`

```python
dur = anim_duration(unit.animations[anim_name])
ts   = [dur*i/(frames-1) for i in range(frames)]        # 含首末帧
collected = [_collect(unit, yaw_deg, sample_anim(...)) for t in ts]
lock = _lock_of(union(collected), cell, pad)            # ← 整段并集
tiles = [_draw(fs, lock, cell) for fs in collected]
# 横向排列
```

- `frames=6` → 采样 0%, 20%, 40%, 60%, 80%, 100%（**含末帧**，所以循环动画首末帧看起来相同）。
- `yaw_deg=45`：斜 45° 观察，最容易看出前后腿/车轮相位。
- `main.py` 只在 `--anim` 时生成，且跳过 `Idle`（`action = [a for a in anims if a != "Idle" and spec] or ["Idle"]`），文件名 `<unit>_<Clip>.png`。
- `anim_strip` 仍走 `_collect`（每帧一次 `_world_parts`）——它本来就是逐帧采样、帧间姿态不同，没有"32 方向复用"的余地；共享的是**整段并集 lock**。

---

## 7. 已知局限（与其绕，不如知道）

| 局限 | 症状 | 应对 |
|---|---|---|
| 顶点色路径无 z-buffer（painter） | 穿插面绘制顺序错误（只影响 59 个顶点色单位；贴图路径已有 z-buffer） | 避免深度交叉；拆小面片（§3）；如需要可把 z-buffer 回灌到 painter（会改变旧 sprite 像素） |
| 贴图无各向异性过滤 | 极端斜视角轻微模糊/闪烁 | mip 是 2×2 盒式平均；需要时换 LANCZOS 生成 mip 或加各向异性 |
| 无透明/半透明材质 | 玻璃、火焰、栅栏只能用不透明近似 | 材质系统扩展（alpha blend/depth sort 策略） |
| 逐面平直着色 | 曲面有可见棱（球、loft） | 提高段数；或接受 RA2 硬朗风格 |
| 只有线性混合蒙皮（LBS） | 极端扭转/180° 弯折时关节处收缩（"糖纸"） | sprite 端可切 `skinning_mode="dqs"`；GLB 消费者仍只能看到 LBS |
| 蒙皮是 Python 逐顶点循环 | 骨骼/顶点很多时出图变慢 | 已改为 numpy 向量化（`proc/skinning.py`）；DQS 同样向量化 |
| 无阴影/无环境光遮蔽 | 底部没有"贴地"感 | `edge` 描边 + 引擎侧画阴影（本项目刻意移除阴影管线） |
| 无透视 | 近大远小不存在 | 设计如此（等轴测） |
| 依赖 numpy | 无 numpy 时渲染直接失败（贴图路径也依赖它） | 装 numpy 或改写 bleed/光栅 |
| 只支持绕 y 旋转的相机 | 不能出俯视图/仰视图 | 改 `CAM`（但 `EY` 推导依赖 up=+y 与 45° 对称，需同步改） |
| `_bleed_rgb` 仍是主要开销 | 单 tile 约 0.6 s；顶点色路径 32 向整单位约 22–25 s，贴图路径单 tile 约 3.7 s（SS=2） | 减 `cell`/减 `SS`、只渲关键方向；P1.6 再做增量/并行 |
| 开壳/偏心多体的朝外校准 | 缺面或整片翻向内侧 | 共享面内核的已知局限（03 篇 §3.2）；拆件/避免 `arc` 壳 |

---

## 8. 调整视觉风格的操作手册

| 想改 | 改哪里 | 副作用 |
|---|---|---|
| 更亮/更暗 | `AMBIENT`（暗面）/ `DIFFUSE`（对比度） | 影响所有单位；暗面过低会丢细节 |
| 光从右边来 | `_L = (-0.35, 0.85, 0.40)` 的 x 取反 | 阴影方向感变化；不需要重导 GLB（光照由引擎算） |
| 更强的金属感 | `SPEC_STRENGTH` ↑ / `SPEC_POWER` ↑（更锐） | 只影响 `shiny=True` 的件 |
| 描边更重 | `edge = ... * 0.58` 调低（更黑） | 太黑会脏；RTS 里描边帮助辨识 |
| 更大的留白 | `pad` ↑ | 单位占比变小、有效分辨率下降 |
| 更平滑的边缘 | `SS` 3 → 4（内存 +78%） | 构建变慢（`_bleed_rgb` 与 `_draw` 的像素量都随 SS² 增长） |
| 俯视角更陡 | `_H` ↑（如 1.8 → 53°） | 更接近俯视，正面细节减少；需重导全部 sprite（GLB 不受影响） |
| 更像"斜 30°" | `_D` ↑ / `_H` ↓ | 同上 |
| 方向密度 | `--dirs 4/8/16/32/64` | 只接受 `DIR_CHOICES` 里的 2 的幂；64→32→16→8→4 取偶数下标同源 |

**凡是改 `CAM/EX/EY` 的都必须重跑全部 sprite**：sprite 是像素资产，GLB 不含相机信息。
