# 03 · 几何原语（`geom.py` 完全参考）

`geom.py` 有 315 行，但它是整个项目的"建模语言"：8 个原语 + 3 个组合算子 + 4 个共享面内核函数（`newell_normal` / `centroid` / `iter_world_faces` / `iter_faces`）。它不提供 CSG、不提供曲线曲面，只提供 **顶点表 + 多边形面表** 的凸多面体。

数据模型：

```python
class Mesh:
    __slots__ = ("verts", "faces", "texture", "uv_mode", "uv_scale", "uv_wrap",
                 "weights", "joints")
    verts: list[tuple[float, float, float]]   # 局部坐标，y-up
    faces: list[list[int]]                    # 每个面是顶点下标序列（多边形，不是三角形）
    # P1 可选贴图：texture = proc.texture.TEXTURES 的键；None = 沿用顶点色
    texture: str | None
    uv_mode: "triplanar" | "decal"
    uv_scale: float
    uv_wrap: "repeat" | "clamp"
    # P3 可选蒙皮：weights[i] = {joint_name: w}，与 verts 等长；joints 是骨骼节点名
    weights: list[dict[str, float]] | None
    joints: tuple[str, ...] | None
```

- 位置一律**局部坐标**，由 `_put()`/`Node.part()` 里调 `transformed()` 摆到节点局部空间。
- 面是**任意多边形**，导出与渲染时才 fan 三角化。因此四边形/五边形的面不会增加建模负担。
- 顶点色/材质不在 `Mesh` 里，在 `Node.parts` 的 `(mesh, rgb, shiny)` 三元组里；P1 贴图挂在 `Mesh` 上（`geom.textured(mesh, "camo")`），P3 蒙皮挂在 `Mesh` 上（`geom.skinned(mesh, joints, weights)`，权重自动归一化）；`transformed/mirrored_z/merge` 会保留这些属性。

---

## 1. 八个原语

### 1.1 `box(size)` — 长方体

```python
box((sx, sy, sz))   # 参数是全長，不是半长
```

顶点（`hx=sx/2` 等）：

| idx | 坐标 | 位置 |
|---|---|---|
| 0 | `(-hx,-hy,-hz)` | 底 -x -z |
| 1 | `( hx,-hy,-hz)` | 底 +x -z |
| 2 | `( hx, hy,-hz)` | 顶 +x -z |
| 3 | `(-hx, hy,-hz)` | 顶 -x -z |
| 4 | `(-hx,-hy, hz)` | 底 -x +z |
| 5 | `( hx,-hy, hz)` | 底 +x +z |
| 6 | `( hx, hy, hz)` | 顶 +x +z |
| 7 | `(-hx, hy, hz)` | 顶 -x +z |

面表（导出与渲染都走 `geom.iter_faces` / `geom.iter_world_faces` 做朝外校准，所以这张表的价值在于**顶点索引语义**，`hexa()` 依赖它）：

```python
[4,5,6,7]  # +z 前
[1,0,3,2]  # -z 后
[3,7,6,2]  # +y 顶
[0,1,5,4]  # -y 底
[7,3,0,4]  # -x 左
[2,6,5,1]  # +x 右
```

### 1.2 `cylinder(radius, height, segments=16, axis="y")` — 圆柱/棱柱

⚠️ **第一个参数是半径**（与 `box`/`frustum` 的全长语义不同，这是本项目最容易记错的一处）。

```python
cylinder(0.2, 0.3, 18, "z")   # 半径 0.2、长 0.3、18 段、轴沿 z（车轮）
```

生成方式：先 `-h/2` 层 n 个顶点，再 `+h/2` 层 n 个顶点（角度 `a = 2πk/segments`）。

| axis | 顶点布局 | 圆所在平面 |
|---|---|---|
| `"y"` | `(u, level, v)` | xz 平面（竖直柱：桅杆、舱盖、塔身） |
| `"z"` | `(u, v, level)` | xy 平面（横置：**车轮**、炮耳轴） |
| `"x"` | `(level, u, v)` | yz 平面（纵置：**炮管**、机身、枪管） |

面：侧面 `[k, k2, n+k2, n+k]`（n 个四边形）+ 底盖 `range(n)` + 顶盖 `range(n, 2n)`（正 n 边形，非三角扇 —— 依赖导出器的 fan 三角化）。

**段数经验值**（决定下限，别随手写 8 做炮管）：

| 用途 | segments | 例子 |
|---|---|---|
| 手指/细杆/天线 | 6 | `cylinder(0.012, 1.0, 6, "y")` |
| 枪管/小管 | 8 | `cylinder(0.014, 0.22, 8, "x")` |
| 炮管/一般圆管 | 10–14 | `_barrel()` 用 8，`build_ra2_allies_artillery` 用 12 |
| 车轮/负重轮 | 10–18 | 负重轮 10（RA2）/ 18（legacy 写实版） |
| 大轮（榴弹炮） | 20 | `build_howitzer` |
| 舱盖/小盘 | 14 | `cylinder(0.15, 0.05, 14, "y")` |

### 1.3 `frustum(bottom, top, height)` — 梯形台（最常用的车体/塔身）

```python
frustum((2.95, 1.5), (2.65, 1.22), 0.44)   # 底 2.95×1.5，顶 2.65×1.22，高 0.44
```

`bottom=(bx,bz)`、`top=(tx,tz)` 都是**全长**，沿 y 从 `-h/2` 收到 `+h/2`。顶点：底环 0–3（`(-bx,-hy,-bz)`, `(bx,-hy,-bz)`, `(bx,-hy,bz)`, `(-bx,-hy,bz)`），顶环 4–7（`(-tx,hy,-tz)`, `(tx,hy,-tz)`, `(tx,hy,tz)`, `(-tx,hy,tz)`），6 个四边形面。

**偏移惯例**：`_turret_node()` 里写成 `_put(t, frustum(...), color, (0, h/2, 0))` —— 因为 `frustum` 以原点为中心，而塔身想"坐在车体上"，就要上移半高。车体同理：`_tracked_hull` 用 `_HULL_CENTER_Y = 0.72` 放 h=0.44 的车体（底部 0.5，落在履带上方）；调用方不再自己记 0.72，而是用返回的 `Hull.deck_y`（= `_HULL_CENTER_Y + h/2`）当基准面。

### 1.4 `wedge(size, axis="x")` — 楔形（首上斜甲/尾斜甲）

⚠️ **`axis` 参数被忽略**（形参保留但函数体没用）。docstring 明确写"其他朝向请用 `transformed()` 旋转"。实际用法：

```python
_put(root, geom.wedge((0.42, 0.44, 1.42)), nato,   (1.56, 0.74, 0))               # 首上斜甲（高在 -x 端）
_put(root, geom.wedge((0.35, 0.44, 1.42)), nato,   (-1.58, 0.74, 0), (0,180,0))   # 尾部斜甲（转 180°）
_put(t,    geom.wedge((0.55, 0.50, 0.90)), nato_t, (0.95, 0.25, 0))               # 炮塔前斜甲
```

形状定义：高度在 **-x 端**为 `sy`，到 **+x 端**线性降到 0。顶点 0–3 为底面，4–5 为 -x 端的顶边。5 个面：底、-x 立面、两个三角侧面、斜面。

### 1.5 `uv_sphere(radius, segments=10, rings=6)` — 低多边球

```
顶点数 = 2 + (rings-1)·segments      # rings=6, segments=10 → 52
三角数 = 2·segments + 2·segments·(rings-2)   # → 100
```

北极 `verts[0]`、南极 `verts[-1]`；中间 `rings-1` 圈，每圈 `segments` 个。用法几乎总是**带非均匀缩放**当椭球：

```python
_put(root, geom.uv_sphere(1.0, 14, 10), top,   (0, 1.08, 0), scale=(0.21, 0.30, 0.155))  # 躯干椭球
_put(root, geom.uv_sphere(0.155, 14, 10), skin, (0, 1.52, 0))                            # 头
_put(head, geom.uv_sphere(0.125, 14, 8), helm, (0, 0.175, 0), scale=(1.0, 0.72, 1.05))    # 盔
```

段数选择：头/躯干 12–14 × 8–10；细节球（眼、铜牌、铆钉）8×5–10×7；`scale` 用 1.0 半径 + 缩放比 0.1 半径更直观（前者是 `_simple_infantry` 风格，后者是 `build_attack_dog` 风格，两种都在用）。

### 1.6 `loft(sections, segments=12, ring=None, arc=None)` — 放样体（有机形体的主力）

```python
sections = [(x, cy, cz, ry, rz), ...]    # x 必须递增；ry/rz 是截面半尺寸（y/z 方向）
```

每个截面是"以 `(x, cy, cz)` 为中心、半轴 `(ry, rz)` 的椭圆（或自定义 ring）"，相邻截面之间连四边形，两端加盖（`arc` 模式除外）。

真实例子（狗身，胸深-腰收-臀阔）：

```python
body = [( 0.44, 0.58, 0, 0.11,  0.09),
        ( 0.33, 0.52, 0, 0.185, 0.12),
        ( 0.17, 0.53, 0, 0.17,  0.12),
        ( 0.02, 0.55, 0, 0.12,  0.095),
        (-0.15, 0.56, 0, 0.14,  0.11),
        (-0.31, 0.57, 0, 0.15,  0.125),
        (-0.42, 0.59, 0, 0.10,  0.09)]
_put(root, geom.loft(body, 12), fur)
```

`ra2_units._loft()` 是薄封装，把 `[(x, half_y, half_z)]` 补成 5 元组（截面中心恒在原点）：

```python
def _loft(sections, segments=12):
    return geom.loft([(x, 0.0, 0.0, hy, hz) for x, hy, hz in sections], segments=segments)
```

**`ring`**：自定义单位环 `[(a, b), ...]`（逆时针），`a→y`、`b→z`。默认是正 n 边形。`ring` 只在需要非圆形截面时用（当前代码库没有用到，属预留能力）。

**`arc`**：`(a0, a1)` 角度范围（**0° = 顶部 +y**），只生成该范围的侧壁，**不封端**。唯一用处是"鞍状贴层"——给狗加黑色鞍背：

```python
_put(root, geom.loft([(x, cy, cz, ry + 0.008, rz + 0.008) for (x, cy, cz, ry, rz) in body[1:6]],
                     12, arc=(-72, 72)), saddle)
```

判定用"环边的角度中点是否落在 arc 内"，所以是**按圈带裁切**，端部是锯齿形的开口壳。这类 mesh 有一个副作用：**它是开壳**，`geom.iter_world_faces` 的"面心 vs 顶点均值中心"朝外判定可能误判（见 §3.3）。

### 1.7 `prism(points, thickness)` — 平面轮廓拉伸（任意形状的薄片）

```python
prism(points=[(x, y), ...], thickness)   # points 从 +z 看是逆时针；沿 z 居中拉伸
```

典型用途：三角耳、垂尾、尾翼、鳍、棱镜晶体、翼面。

```python
geom.prism([(-0.04, 0), (0.04, 0), (0.015, 0.13)], 0.028)   # 三角立耳
geom.prism([(-0.22, 0), (0.22, 0), (0, 0.7)], 0.32)         # 棱镜坦克晶体
geom.prism([(-1.55, 0.98), (-1.05, 0.98), (-1.33, 1.62), (-1.58, 1.62)], 0.05)  # 垂尾
```

🔴 **硬约束：多边形必须凸**。导出器用 `base, base+i, base+i+1` 的**扇形三角化**，凹多边形会生成越界/自交三角形（不崩溃，但渲染出尖刺或空洞）。需要凹形时，请拆成多个凸 prism 再 `merge()`。

### 1.8 `hexa(corners)` — 任意六面体（"扭曲的盒子"）

```python
hexa([c0..c3, c4..c7])   # 8 个角点，顺序与 box() 顶点布局完全一致
```

顺序必须照搬 `box`：`0-3` 是底面环（`-x-z, +x-z, +x+z, -x+z`），`4-7` 是顶面环（同序）。面表直接复用 `box((1,1,1)).faces`。

唯一用途是**后掠梯形翼**（根厚尖薄、带上下反角）：

```python
wing_r = geom.hexa([(-0.7, 0.815, -1.45), (-0.3, 0.815, -1.45), (0.75, 0.78, 0), (-0.3, 0.78, 0),
                    (-0.7, 0.855, -1.45), (-0.3, 0.855, -1.45), (0.75, 0.92, 0), (-0.3, 0.92, 0)])
_put(wing, wing_r, grey)
_put(wing, geom.mirrored_z(wing_r), grey)     # 对称另一侧
```

（前 4 个是翼根/翼尖的底面四点，后 4 个是顶面四点；y 从前缘 0.815 到后缘 0.78，形成薄的翼型。）

---

## 2. 三个组合算子

### 2.1 `transformed(mesh, offset=(0,0,0), rot_deg=(0,0,0), scale=(1,1,1))`

**变换顺序：先缩放 S，再旋转（x→y→z），最后平移 T**，矩阵为 `T·Rz·Ry·Rx·S`（`model.mat_trs`）。

```python
geom.transformed(mesh, (0.3, 0.74, 0), (0, 180, 0))          # 尾甲转向后
geom.transformed(geom.loft(sections, 10), rot_deg=(0, 0, -90))  # 放样体 +x → -y（_hang 的实现）
geom.transformed(geom.uv_sphere(1.0, 12, 9), scale=(0.16, 0.17, 0.155))
```

注意 `rot_deg` 是**度**、欧拉顺序 x→y→z（内旋 Rz·Ry·Rx）。`_put()` 直接把它转给 `transformed`：

```python
def _put(node, mesh, color, offset=(0,0,0), rot=(0,0,0), scale=(1,1,1), shiny=False):
    node.part(geom.transformed(mesh, offset, rot, scale), color, shiny)
    return node
```

### 2.2 `mirrored_z(mesh)` — 关于 z=0 镜像

```python
return Mesh([(x, y, -z) for (x, y, z) in mesh.verts], [f[::-1] for f in mesh.faces])
```

**同时反转面的环绕序**以保持朝外。这是"左右对称件"的标准做法，也是 `check_symmetry` 能通过的关键：

```python
_put(root, w, color); _put(root, geom.mirrored_z(w), color)     # _wing_pair 内部
_put(wing, wing_r, grey); _put(wing, geom.mirrored_z(wing_r), grey)
```

⚠️ 若原 mesh 本身已跨 z=0（自身对称），再 `mirrored_z` 会得到**完全重合的双层几何**（z-fighting / 双倍顶点）。只对单侧件用。

### 2.3 `merge(meshes)` — 合并

```python
body = geom.merge([fus, w, geom.mirrored_z(w), s, geom.mirrored_z(s), 垂尾])
```

顶点直接拼接、面下标整体偏移。合并后**整体共享同一材质与同一变换**，不能再单独动某个子件。用于"一个部件由多个原语组成但只需要一次 `_put`"的场合（如 `_mini_plane` 的整机）。

---

## 3. 法线、环绕序与三角化（导出/渲染共用的共享面内核）

`geom.py` 末尾的四个函数是 **GLB 导出与 sprite 渲染唯一的法线/朝外/三角化入口**（`glb._face_normal` 与 `render._mesh_faces` 里原先各写一份的 Newell/朝外/归一化实现已删除——两份实现曾演化出行为差异：render 有 `|n|=0` 保护、glb 没有）。

### 3.1 `newell_normal(w)` — Newell 法线（任意多边形）

```python
nx += (p[1]-q[1]) * (p[2]+q[2])
ny += (p[2]-q[2]) * (p[0]+q[0])
nz += (p[0]-q[0]) * (p[1]+q[1])
```

对**平面多边形**等价于叉积，对**非平面多边形**给出最陡平面法线，且自动按环绕序定向（左手法则符号）。返回**未归一化**的 `(nx, ny, nz)`，模长 = 2×面积。

### 3.2 `centroid(pts)` / `iter_world_faces(verts, faces, center=None)` / `iter_faces(mesh, xf=None)`

```python
centroid(pts)                    # 顶点均值；开壳/偏心多体会失准（已知局限）
iter_world_faces(verts, faces, center=None)
    # yield (world_verts, unit_normal, face_center, area)；法线已按"相对 center 朝外"校准
iter_faces(mesh, xf=None)        # 导出端入口：有 xf 时先 mat_apply 变换，中心 = 变换后的 mesh 顶点均值
```

朝外校准的判据（唯一一份）：

```python
center = 该 mesh 所有顶点的均值            # 注意：是顶点均值，不是包围盒中心
outward = face_center - center
if dot(face_normal, outward) < 0: 翻转法线
```

- **render 端**（`render._mesh_faces`）：`center` 缺省 = 该 mesh 世界坐标顶点均值（`geom.centroid(verts)`）。
- **导出端**（`glb._build_geom`）：走 `iter_faces(mesh, xf)`，中心 = `mat_apply(xf, centroid(mesh.verts))`——与重构前 glb 的行为逐位一致（05 篇 §2）。
- `len(w) < 3` 的退化面直接跳过；法线模长为 0 时 unit normal 回退 `(0,0,0)`，`area = 0`。

**收益**：手拼时把 `[4,5,6,7]` 写成 `[7,6,5,4]` 不会导致面"消失"。
**代价/陷阱**：

| 情形 | 后果 |
|---|---|
| 开壳 mesh（`loft(arc=...)` 的鞍状贴层） | 均值中心落在壳外/壳内不确定，可能整片翻向内侧 → sprite 里那片直接不可见 |
| 顶点严重不对称（一个尖楔 + 一个大底盘） | 某些面被误判 |
| 双面薄片（`prism` 厚度极小，如 0.015） | 两面都过判定，正常 |
| `merge` 后的多体 | 用合并后的均值中心，距离远的子体可能误判 → **合并前确保各子体围绕同一中心分布**（`tests/test_geom.py:test_primitives_normals_outward` 对 `merged` 跳过检查正是这个原因） |

排查手法：同一 mesh 在 sprite 里缺面 → 先把该 mesh 单独 `_put` 到一个测试单位上看，或用 `python -m proc.main <unit> --dirs 8 --anim` 出图对照（`generated/` 下当前只保留产物，历史 `verify/` 截图已移出仓库）。

### 3.3 fan 三角化

```python
for i in range(1, len(w)-1):
    tris.append((base, base+i, base+i+1))     # glb._build_geom
```

顶点数为 n 的面 → n-2 个三角形，全部以 `w[0]` 为扇心。**因此所有面都必须凸**（`prism` 的多边形、`loft` 的截面环天然满足）。

---

## 4. 选型决策表

| 想要的形体 | 用它 | 备注 |
|---|---|---|
| 车厢、装甲块、弹匣袋、护栏、书形零件 | `box` | 最省顶点 |
| 圆管、轮、舱盖、炮管、桅杆 | `cylinder` | 记住第一个参数是**半径** |
| 车体/塔身的收分（上小下大） | `frustum` | 底/顶都是全長 |
| 首上斜甲、尾斜甲、炮塔前斜面 | `wedge` | `+x` 端高度为 0；反向用 `(0,180,0)` |
| 头、躯干、眼、铆钉、球鼻艏 | `uv_sphere` | 配合非均匀 `scale` |
| 机身、船体、狗身、吻部、炮管热护套的渐变 | `loft` | x 递增；半轴 `ry/rz` |
| 翼面、垂尾、耳、鳍、晶体、手轮辐条 | `prism` | **必须凸** |
| 后掠梯形翼、任意扭曲六面体 | `hexa` | 8 点顺序照搬 box |
| 单侧件的镜像 | `mirrored_z` | 别用在自身对称的件上 |
| 多个原语固化为一个部件 | `merge` | 之后不能单独变换 |

---

## 5. 顶点预算（实测）

GLB 用 **uint16 索引**，单个 primitive 的 `_build_geom` 输出顶点数必须 `< UINT16_MAX`（65535）；检查已改为 `_require` + `GLBError`（不再是 `assert`，`python -O` 下仍拦得住）。实测离上限极远：

| 口径 | 最大值 | 单位 |
|---|---|---|
| 单个 primitive 的顶点数 | **1284** | RA2 `ra2_allies_dog`（legacy 最大 1852：`carrier`） |
| 单文件去重顶点数 | **1558** | RA2 `ra2_allies_paratrooper`（legacy 最大 2924：`grizzly_tank`） |
| 单文件顶点数（按 primitive 累加） | **3396** | `ra2_allies_grizzly` |

> 口径说明：`_build_geom` 的门禁看的是**单个 primitive** 的 weld + auto-smooth 后顶点数；全表（07 篇 §7）里的 `v` 是"同一份几何只算一次"的去重值（primitive 共享会复用 accessor），而 `ra2_allies_grizzly` 若按每个 primitive 累加是 3396。**旧的 6174 是重构前的数值，已作废**。

经验预算（`_build_geom` 实际输出，含 weld/auto-smooth 拆点）：

| 部件 | 输入 mesh 顶点 | GLB 输出顶点 / 三角 |
|---|---|---|
| `box` | 8 | 24 / 12（每个角按 3 个面拆成 3 份） |
| `cylinder(r,h,10)` | 20 | 60 / 36（10 侧四边形 + 2 个 10 边形盖） |
| `uv_sphere(1,12,8)` | 86 | 159 / 168 |
| `loft(n=7 截面, seg=12)` | 84 | 177 / 164 |
| 一个完整 RA2 坦克 | — | 约 3000–3400 顶点、约 1900 三角（`ra2_allies_grizzly`：3396 / 1928） |

如果想压缩体积：降 `segments`/`rings`（视觉影响最大的是 6→8 的圆柱，越圆越贵）、合并同材质小件、利用导出器的 primitive 共享（同形轮子）。

---

## 6. 常见错误清单（按出现频率）

1. **`cylinder` 传了直径**：`cylinder(0.4, ...)` 得到半径 0.4（直径 0.8）的管子，比预期粗一倍。车轮胎 `r=0.2` 是半径。
2. **`wedge` 用了 `axis=`**：参数被忽略，形状不会转。要用 `transformed(..., rot_deg=(0,0,±90))`。
3. **`prism` 点了凹多边形**：渲染出尖刺。拆成两个凸 prism。
4. **`loft` 的 x 不递增/重复**：出现自交面、法线抖动；`sections` 的 x 必须严格递增。
5. **`frustum` 忘了抬半高**：默认中心在原点，塔身会陷进车体一半。
6. **`loft(arc=...)` 当实体用**：它没有端盖，是开壳；且朝外判定不稳。
7. **`mirrored_z` 用在自身对称件上**：双层重合的几何，`check_symmetry` 顶点数虚高、渲染出现暗边（同名位置两片面互相覆盖）。
8. **`merge` 后还想转某个子件**：不可能，合并是顶点级拼接。要么分两次 `_put`，要么用节点。
9. **角度单位混用**：`rot_deg` 是度，`prism` 的轮廓坐标不是角度；`_aim_rot` 返回度；`math.radians` 只在 `model.mat_trs` 内部用。
10. **在 `geom.py` 顶部 `from .model import ...`**：会形成 `model↔geom` 循环导入。必须像 `transformed()` 那样在函数体内延迟 import。

---

## 7. 新增原语的落地步骤

1. 在 `geom.py` 追加函数，签名风格与现有一致：`def xxx(...) -> Mesh`，参数用**全長**（除显式 `radius` 命名者），以原点为中心。
2. 面表用凸多边形；环绕序尽量朝外（即使有校准，也方便阅读）。
3. 若需要新型变换，优先用 `transformed()` 组合，不要加参数。
4. 在 `units.py`/`ra2_units.py` 里至少用一次，产出可验证的资产。
5. 回归：`python -m proc.build_ra2 <改动的单位>`（会跑 `check_rts` + `verify_glb`），再 `python -m proc.check_symmetry <单位>`；最后跑 `python -m unittest discover -s tests -t .`（几何变化会触发 golden 哈希差异，见 09 篇 §9）。
6. 更新本篇的 §1 与 §4（原语清单与选型表），并在 `__init__.py` 的"几何"段落追加一行说明。
