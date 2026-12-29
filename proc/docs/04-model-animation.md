# 04 · 模型树与动画（`model.py` + 姿态助手）

`model.py` 是 GLB 与 sprite **共同的语言**：同一份节点树、同一套 TRS 语义、同一套采样函数。只要这两个后端还共用它，GLB 与 sprite 就不可能"长得不一样"。

`model.py` 只提供**数据与采样**（`Node`/`Unit`、矩阵/四元数、`_lerp_keys`、`sample_anim`、`anim_duration`、`anim_extras`、类型别名与 `UnitMeta`、`LOOP_ANIM_NAMES`）；**RTS 契约**（三轨补全、Walk 归一、Fire 自动生成、meta 推断/覆盖）在 `rts.py`，不在本篇的模型层里。

---

## 1. 数据结构

### 1.1 `Node`

```python
class Node:
    __slots__ = ("name", "pos", "rot", "scale", "parts", "children")

    def __init__(self, name, pos=(0,0,0), rot=(0,0,0), scale=(1,1,1)):
        self.parts = []      # list[(Mesh, (r,g,b), shiny)]
        self.children = []

    def add(self, child) -> Node       # 挂子节点，返回 child（便于链式）
    def part(self, mesh, color, shiny=False) -> Node   # 加零件，返回 self
    def walk(self)                     # 先序遍历生成器（含自身）
```

关键点：

- `parts` 里的 `Mesh` **已经是节点局部坐标**（`_put()` 用 `geom.transformed()` 摆好）。节点自身只提供 TRS，不再有"零件局部偏移"这一层。
- `color` 是 `(r,g,b)` 0–255 整数元组，导出时 `/255` 变 COLOR_0 顶点色；`shiny=True` 走金属材质（GLB）或加 Blinn-Phong 高光（sprite）。
- `add()` 与 `part()` 都返回对象本身，所以可以 `_put(root.add(Node("turret")), mesh, c)` 或链式。

### 1.2 `Unit`

```python
class Unit:
    __slots__ = ("name", "root", "animations", "meta", "loop_anims")
    # name       : GLB / 文件名 / 顶点色无关的唯一名（=照片名）
    # root       : Node 树根
    # animations : {clip: {node: {prop: [(t, v)]}}}   （= AnimationSet）
    # meta       : {"unitType", "speed", "walkCycleDistance"?}（= UnitMeta）
    # loop_anims : 该单位循环播放的 clip 名集合；缺省 = LOOP_ANIM_NAMES

    def __init__(self, name, root, animations=None, meta=None, loop_anims=None)
    def find(self, name) -> Node        # 遍历查找，找不到抛 KeyError("节点不存在: x")
    def nodes(self) -> list[Node]       # list(root.walk())，索引序 = glTF nodes 下标
```

- `meta` 是 `model.UnitMeta`（`TypedDict`，`total=False`）：`unitType` / `speed` / `walkCycleDistance` / 预留 `footprint`。运行时仍是普通 dict；GLB 的 `root.extras` 与 `meta.json` 顶层字段就是它。
- `loop_anims` 是 **GLB extras 与 `meta.json.anims` 的 loop 唯一来源**：`None` → `LOOP_ANIM_NAMES = frozenset({"Idle", "Walk", "Move"})`；legacy 单位经 `units._legacy_unit(...)` 传 `LEGACY_LOOP_ANIMS = frozenset({"Idle", "Walk", "Move", "Run"})`。两条产物都读同一个 `unit.loop_anims`（`model.anim_extras`），所以逐字段一致。
- 动画数据结构的类型别名（仅标注用，运行时是普通 dict/list）：`Keyframe = tuple[float, float]`、`Keys = list[Keyframe]`、`NodeChannels = dict[str, Keys]`、`AnimationSpec = dict[str, NodeChannels]`、`AnimationSet = dict[str, AnimationSpec]`。

**`nodes()` 的顺序即 glTF `nodes[]` 的顺序**，`build_glb` 用 `index_of = {n.name: i}` 反查；`scenes[0].nodes = [0]` 恒为根节点（所以 `root` 必须是最先被 `walk()` 到的——它是）。

---

## 2. 矩阵与四元数

### 2.1 `mat_trs(pos, rot_deg, scale)` → `T·Rz·Ry·Rx·S`

```python
r = [[cz*cy, cz*sy*sx - sz*cx, cz*sy*cx + sz*sx],
     [sz*cy, sz*sy*sx + cz*cx, sz*sy*cx - cz*sx],
     [-sy,   cy*sx,            cy*cx           ]]
m[i][j] = r[i][j] * scale[j]      # 列缩放 = 先缩放
m[i][3] = pos[i]                  # 行主序、点右乘：v' = M·v
```

- **行主序、点右乘**（`mat_apply` 里手写展开，没有用 numpy）。
- 旋转合成顺序 **先 x，后 y，再 z**（即 `R = Rz·Ry·Rx`）。这是内旋（intrinsic）顺序，与 Unity/glTF 常见约定一致。
- 缩放是**沿节点自身轴**（右乘 S），因此"先缩放后旋转"。

### 2.2 `euler_to_quat(rot_deg)` → `[x, y, z, w]`

```python
qx = quat_axis((1,0,0), rx); qy = ...; qz = ...
return quat_mul(qz, quat_mul(qy, qx))     # q = qz ⊗ qy ⊗ qx
```

`quat_mul` 是 Hamilton 积（`[x,y,z,w]` 布局，与 glTF 一致）。**这个顺序必须与 `mat_trs` 的 `Rz·Ry·Rx` 严格同构**，否则 GLB 的静态姿态与 sprite 渲染姿态会差一个旋转——这是排查"模型在引擎里翻倒/旋转 90°"的第一嫌疑点。

`quat_axis(axis, deg)` 返回 `[ax·sin(h), ay·sin(h), az·sin(h), cos(h)]`，`h = deg/2`。

### 2.3 `mat_mul / mat_identity / mat_apply`

- `mat_apply(m, v)` 手写展开 3×3 + 平移，不做齐次 w（平移量直接相加，等价于 w=1）。**不要**传入 w≠1 的矩阵（本仓库没有投影矩阵，不需要）。
- `mat_mul(a, b)` 是 4×4 全乘（`a·b`）。层级累乘写法固定为 `mat_mul(parent_world, mat_trs(node.pos, node.rot, node.scale))`。
- `glb._mat_inv(m)` 用高斯-约当求逆（奇异抛 `GLBError("矩阵奇异：节点 scale 含 0，无法烘焙零件")`），只在静态烘焙里用。

---

## 3. 动画语义与采样

### 3.1 数据形状

```python
animations["Walk"]["thigh_l"]["rz"] = [(0,-15), (0.25,2), (0.5,20), (0.75,4), (1.0,-15)]
#                    节点名      属性               [(秒, 值), ...]
```

支持的属性（`sample_anim` 里的分支）：`tx ty tz`（平移）、`rx ry rz`（欧拉角，度）、`s`（均匀缩放）、`sx sy sz`（单轴缩放）。**没有四元数属性、没有颜色/可见性/材质动画**。

### 3.2 `sample_anim(unit, anim_name, t)` → `{node: (pos, rot, scale)}`

对**每个节点**返回完整的 TRS：先取节点基础值，再用 spec 覆盖（缺省属性保持基础值）。这就是"覆盖式动画"——写一条 `ty` 不会把 `pos[0]` 清零。

```python
pose = sample_anim(unit, "Walk", 0.35)
# {"hull": ([0,0.02,0], [0,0,0], [1,1,1]), "wheel_l0": (..., [0,0,-180], ...), ...}
```

注意：`pose` 的 key 是**全部节点**，因此渲染时未动画节点也有正确基础 TRS（`render._world_parts` 里 `if pose:` 分支即可统一处理）。

### 3.3 `_lerp_keys(keys, t)` — 标量线性插值

```python
if t <= keys[0][0]:  return keys[0][1]      # 前置 clamp
if t >= keys[-1][0]: return keys[-1][1]     # 后置 clamp
# 找到区间 [t0,t1]，f = (t-t0)/(t1-t0)，返回 v0 + (v1-v0)*f
# 若 v 是 tuple/list → 逐分量插值（当前没有用到，预留）
```

三个必须知道的后果：

1. **没有缓动**：所有过渡是直线。想要"弹一下"，靠打 3–4 个关键帧（例如炮管后坐 `[(0,0),(0.07,-0.16),(0.28,0)]`）。
2. **旋转按欧拉角数值插值**，越过 ±180° 会走数值路径而不是最短角。**禁止**写 `[(0,170),(1,-170)]`，要写 `[(0,170),(1,190)]`。车轮滚动 `0 → -360` 是安全的（连续递减）。
3. **前置/后置 clamp**：`t` 超出范围时停在首/末帧。因此非循环 clip（`Fire`）的末帧必须是"回到原位"的值，否则播完卡在异常姿态。

### 3.4 `anim_duration(spec)`

```python
dur = max(所有通道最后一帧的时间)
```

它决定：GLB 的 `animations[i].extras.duration`、`meta.json` 的 `anims[i].duration`、以及 `anim_strip` 的采样时间轴。**没有"整段时长"字段**，一个通道写长了整段就长。写 Walk 时若某个通道末帧是 0.36 而别的通道是 0.7，`rts.normalize_walk` 会按 `WALK_DURATION = 0.7` 统一缩放所有通道时间（相位不变）——归一由 `rts.finalize` 强制调用，不在 `ra2_units` 里。

### 3.5 `anim_extras(unit, name, spec, *, loop_names=None)` — clip extras 唯一来源

```python
if loop_names is None:
    loop_names = getattr(unit, "loop_anims", None) or LOOP_ANIM_NAMES
extras = {"duration": round(anim_duration(spec), 3),
          "loop": name in loop_names}
cycle = (unit.meta or {}).get("walkCycleDistance")
if name == "Walk" and cycle:
    extras["cycleDistance"] = cycle
return extras
```

- `glb.build_glb`（写 `animations[i].extras`）与 `main._meta_of`（写 `meta.json.anims`）**都调用它、都不传 `loop_names`**，走 `unit.loop_anims` 默认值。
- `duration` 统一 `round(..., 3)`，GLB 与 `meta.json` 的数值/字符串一致（整数秒序列化为 `4` 而不是 `4.0`）；这是重构中唯一改变 GLB 字节的契约整理项。
- 旧实现是 `glb.py` 与 `main.py` 各写一份 `loop` 判定，新增第四轨要改两处；现在只改 `Unit.loop_anims` / `LOOP_ANIM_NAMES` 一处（`tests/test_model.py:test_anim_extras_single_source`、`tests/test_pipeline.py` 两条同源断言钉住）。

### 3.6 关键帧书写范式（可直接抄）

```python
# 1) 车轮滚动：1 循环 360°，方向 -z（前进）
spin = [(0, 0), (0.175, -90), (0.35, -180), (0.525, -270), (0.7, -360)]
# 或 ra2_units._spin_anim(names, cycles=1, dur=0.7)

# 2) 车体呼吸（Idle）：正弦近似 3 帧
"hull": {"ty": [(0, 0), (1.8, 0.012), (3.6, 0)]}

# 3) 双足步态：两腿反相，周期 1.0 s（gi_soldier）
thigh_f = [(0,-15), (0.25,2), (0.5,20), (0.75,4), (1.0,-15)]     # 前腿
knee_f  = [(0,-25), (0.25,-45), (0.5,-8), (0.75,-12), (1.0,-25)] # 脚跟着地时膝近伸直
thigh_b = [(0,20), (0.25,4), (0.5,-15), (0.75,2), (1.0,20)]      # 反相
knee_b  = [(0,-8), (0.25,-12), (0.5,-25), (0.75,-45), (1.0,-8)]

# 4) 对角小跑步态（狗）：fl+rr 同相、fr+rl 反相
gait_a = [(0,34), (0.15,0), (0.3,-34), (0.45,0), (0.6,34)]
gait_b = [(0,-34), (0.15,0), (0.3,34), (0.45,0), (0.6,-34)]
fold_a = [(0,-10), (0.15,-15), (0.3,-20), (0.45,-50), (0.6,-10)]  # 后小腿：摆相收腿

# 5) 开火后坐（Fire，0.3 s，末帧归零）
"barrel": {"tx": [(0,0), (0.07,-0.16), (0.28,0)], "rz": [(0,0), (0.07,3.0), (0.28,0)]}

# 6) 缩放显隐特技（榴弹炮弹丸/闪光/机载炸弹）
"flash": {"s": [(0,0.001), (0.1,0.001), (0.16,1.7), (0.45,1.0), (0.65,0.001), (2.2,0.001)]}
```

---

## 4. 姿态助手（在 `units.py`，被 `ra2_units.py` 复用）

这四个函数解决"手算旋转角"的问题。**它们返回的是度，直接塞进 `Node(rot=...)` 或动画键值**。

### 4.1 `_c(hex_str)` / `_put(...)`

```python
def _c(hex_str):  return tuple(int(hex_str[i:i+2], 16) for i in (0, 2, 4))   # "4B5340" → (75,83,64)

def _put(node, mesh, color, offset=(0,0,0), rot=(0,0,0), scale=(1,1,1), shiny=False)
```
`_put` = `node.part(geom.transformed(mesh, offset, rot, scale), color, shiny)`，返回 `node`。

### 4.2 `_hang(sections, segments=10)` — 把"沿 +x 的放样体"变成"向下垂的肢体"

```python
def _hang(sections, segments=10):
    return geom.transformed(geom.loft(sections, segments), rot_deg=(0, 0, -90))
```

数学：`Rz(-90°)·(1,0,0) = (0,-1,0)`，于是"截面 x 递增"变成"沿 -y 向下延伸"，肢体根部在节点原点。所有肢体（上臂、大腿、小腿、狗腿、炮管以外的竖向杆件）都这么写：

```python
_put(arm, _hang([(0,0,0, 0.055,0.055), (l1,0,0, 0.045,0.045)]), uni)   # 上臂长 l1
```

### 4.3 `_aim_rot(dx, dy, dz)` — 让"沿 -y 悬垂的肢体"指向 d

```python
def _aim_rot(dx, dy, dz):
    n = sqrt(dx*dx+dy*dy+dz*dz); dx,dy,dz = dx/n, dy/n, dz/n
    rx = degrees(asin(clamp(-dz)))
    rz = degrees(atan2(dx, -dy))
    return [rx, 0.0, rz]
```

**推导**（可用于验证改动）：`R = Rz·Ry(0)·Rx`，作用于基准方向 `(0,-1,0)`：

```
Rx(rx)·(0,-1,0) = (0, -cos rx, -sin rx)
Rz(rz)·上述     = (cos rx·sin rz, -cos rx·cos rz, -sin rx)
```

令其等于单位向量 `d`：`d.z = -sin rx → rx = asin(-dz)`；`d.x / (-d.y) = tan rz → rz = atan2(dx, -dy)`。**只有两个自由度（ry 恒 0）**，所以这个函数不能让肢体绕自身轴滚转。

### 4.4 `_aim_x_rot(dx, dy, dz)` — 让"前方为 +x 的物体"（枪械/相机/导轨）指向 d

```python
ry = degrees(asin(clamp(-dz)))
rz = degrees(atan2(dy, dx))
return [0.0, ry, rz]
```

推导：`Ry(ry)·(1,0,0) = (cos ry, 0, -sin ry)`，再 `Rz(rz)` 得 `(cos ry·cos rz, cos ry·sin rz, -sin ry)`；故 `ry = asin(-dz)`、`rz = atan2(dy, dx)`。

用途（`build_gi_soldier` 的步枪，枪口朝前下 40°）：

```python
grot = _aim_x_rot(0.766, -0.643, 0.06)     # 单位化后 ≈ 枪口向下前方
g = root.add(Node("gun", pos=(0.17, 1.12, -0.06), rot=grot))
```

### 4.5 `_ik_pose(shoulder, target, l1, l2, pole)` — 双骨 IK（肩→肘→手）

```python
r1, r2 = _ik_pose(sh, hand, l1=0.29, l2=0.28, pole=(-0.3,-0.6,0.8))
arm  = root.add(Node(f"arm_{tag}", pos=sh, rot=r1))
fore = arm.add(Node(f"forearm_{tag}", pos=(0,-l1,0), rot=r2))   # 下段相对上段
```

算法逐步（全部是纯几何，无迭代）：

1. `d = target - shoulder`，`dist = |d|`，`u = d/dist`（超距时把 `dist` 夹到 `(l1+l2)*0.999`，即手臂伸直）。
2. 余弦定理求肩角：`cosA = (l1² + dist² - l2²) / (2·l1·dist)`，`A = acos(clamp(cosA))`。
3. 极向量正交化：`p = pole - (pole·u)u`，归一化。这决定**肘部朝哪边弯**（"肘眼"方向）。
4. 上臂方向 `u1 = u·cosA + p·sinA`；肘点 `e = shoulder + l1·u1`。
5. 下臂方向 `v2 = target - e`；若 `|v2| > l2` 或退化（`< 1e-6`）则用 `u1` 兜底。
6. `r1 = _aim_rot(u1)`（世界/父空间）；`r2 = _aim_rot(R(r1)⁻¹·v2)` —— 把 `v2` 变到上臂局部空间再求角，所以 `r2` 是**相对父节点**的旋转。

`R(r1)⁻¹` 的实现是 4×4 转置（`mat_trs((0,0,0), r1, (1,1,1))` 平移为 0，转置即逆）。

**选 pole 的经验**：
- 左手托护木 → 肘向外向下：`pole=(-0.3,-0.6,0.8)`（+z 侧）
- 右手握把 → 肘向外向下：`pole=(-0.5,-0.3,-0.8)`（-z 侧）
- 想让肘"朝天/朝地"就把 pole 的 y 分量加大；pole 与 `u` 平行时（退化）会得到不确定姿态——**避免 pole 与目标方向共线**。

`build_gi_soldier` 用它把左手精确放到护木上，而不是硬编码角度：

```python
hand_l = mat_apply(mat_trs(grip, grot, (1,1,1)), (0.17, 0.03, 0.0))   # 护木在枪械局部的位置 → 世界
```

---

## 5. 单位构造的完整范例（照这个骨架写新单位）

```python
def build_ra2_soviet_rhino():
    # 1) 根节点 + 车体（通用零件）；Hull 带基准面，调用方不再抄魔法数
    hull = _tracked_hull(3.35, 1.62, 0.5, S_BODY, S_DARK)

    # 2) 炮塔（必须叫 turret，引擎会转它）；pos 用 hull.deck_y 推出来
    t = _turret_node(hull.root, (0.1, hull.deck_y + 0.03, 0), (1.65, 1.4), 0.55, S_BODY)
    _put(t, geom.wedge((0.6, 0.5, 1.0)), S_BODY, (1.05, 0.25, 0))
    _put(t, geom.box((0.5, 0.38, 1.1)),  S_BODY, (-1.0, 0.2, 0))
    _barrel(t, 2.1, 0.065)                       # 炮管节点名 barrel

    # 3) 动画：Idle 不许动 turret；Move 里轮子反相滚动 + 车体颠簸
    anims = {
        "Idle": _turret_idle("hull", {"barrel": {"rz": [(0,0), (2.5,-1.5), (5,0)]}}),
        "Move": {"hull": {"ty": [(0,0), (0.18,0.025), (0.36,0)]}, **_spin_anim(hull.wheels)},
    }

    # 4) 唯一出口：补三轨 / 统一 Walk 0.7s / 推断 meta / 校验通道引用
    return finalize("ra2_soviet_rhino", hull.root, anims)
```

四个动作缺一不可：**根节点名（决定 Idle 的 bob 通道）→ `turret` 命名 → `_turret_idle` 不摇塔 → `finalize` 出口**（`finalize` 从 `rts` 导入：`from .rts import finalize`）。

`_tracked_hull(...)` 返回 `Hull`（frozen dataclass，见 `ra2_units.py:Hull`）：

| 字段 | 含义 |
|---|---|
| `root` | 根节点（`Node("hull")`） |
| `wheels` | 18 个轮节点名（14 负重轮 + 4 惰/主动轮），直接喂 `_spin_anim` |
| `deck_y` | 车体顶面世界 y（= `_HULL_CENTER_Y + h/2`），放炮塔/上层建筑的基准 |
| `half_z` | 履带/负重轮中心的 z 绝对值 |
| `skirt_z` | 侧裙外表面的 z 绝对值（= `half_z + _SKIRT_OUTSET`） |

`_turret_node(root, pos, size=(1.5,1.3), h=0.5, color=A_BODY)` 的 `pos` 是**必填**参数；调用方写 `(x, hull.deck_y + 0.0x, 0)` 这类基准面相对值，不记绝对高度。

---

## 6. 易错点

| 现象 | 原因 |
|---|---|
| GLB 里模型站着，sprite 里躺着（或差 90°） | `euler_to_quat` 与 `mat_trs` 的旋转顺序不一致（改了一处没改另一处） |
| 动画"没生效"但 GLB 有 channel | 通道写在了不存在的节点名上：`sample_anim` 静默忽略；走 `finalize` 的会在出口直接 `ContractError`，`build_glb` 的 `_require` 是第二道 |
| 动画通道打到别的部件 | 节点重名（`index_of` 字典覆盖；`build_glb` 开头 `_check_unique_names` 会拦） |
| 播完卡在异常姿态 | 非循环 clip 末帧没有回到基础值 |
| 旋转"抄近路"或抖动 | 关键帧跨 ±180°，欧拉线性插值走错方向 |
| 手穿过身体 | IK 的 pole 选在错误一侧（肘反向弯） |
| 腿像"拖地" | 膝关节通道只写了 thigh，没写 shin（膝盖不会弯） |
| 轮子倒转 | `rz` 用了 +360 而不是 -360 |
| Walk 有的快有的慢 | 直接返回 `Unit(...)` 绕过 `rts.finalize`（`normalize_walk` 未执行） |
| 引擎里炮塔乱转 | Idle 里驱动了 `turret`（必须用 `_turret_idle`） |
| 引擎把 squid/drone 当建筑 | 类型推断是关键词猜，用 `finalize(..., unit_type="sea"/"air")` 显式覆盖（07 篇 §6） |

---

## 7. P3：骨骼蒙皮

设计原则：**骨骼就是普通 `Node`**，复用现有 TRS、节点名、动画通道与 `sample_anim`，不引入第二套骨架数据结构。

```python
root = Node("hull")                       # 必须是身份 TRS（glTF 蒙皮节点 transform 会被忽略）
b0 = root.add(Node("b0", pos=(0, 0.7, 0)))
b1 = b0.add(Node("b1", pos=(0.5, 0, 0)))  # 骨骼层级 = 节点层级
b2 = b1.add(Node("b2", pos=(0.5, 0, 0)))

mesh = geom.skinned(geom.loft(sections), ("b0", "b1", "b2"), weights)
root.part(mesh, color)                    # 蒙皮 mesh 挂在根节点上

anims = {"Idle": {"b1": {"rz": [...]}, "b2": {"rz": [...]}}}
unit = finalize("...", root, anims)       # 与普通单位同一套流程
```

- **权重**：`weights[i] = {bone_name: w}`，`geom.skinned` 自动归一化；导出取权重最大的 **4 个** 影响（多余截断后重新归一化由权重和门禁保证）；
- **绑定姿势 = 静态 TRS**：`model.node_globals(root)`（pose=None）就是 bind pose，不额外存字段；
- **蒙皮矩阵**：`M_bone = currentWorld(bone) × inverse(bindWorld(bone))`，顶点 `v' = Σ w · M_bone · v`（线性混合蒙皮 LBS）；
- **约束**：蒙皮 mesh 必须挂在一个**身份 TRS 节点**上（通常是单位根），顶点在根空间；导出端 `_require` 会拦；同一节点不能混蒙皮/非蒙皮零件（glTF `node.skin` 是节点级）；
- **GLB**：`skins[{joints, inverseBindMatrices, skeleton}]` + primitive 的 `JOINTS_0`(VEC4 u16)/`WEIGHTS_0`(VEC4 f32)，动画仍然只写骨骼节点的 TRS 通道；
- **sprite**：`render._world_parts` 里做 CPU 蒙皮（每帧算一次骨骼矩阵），之后与普通 mesh 共用投影/光照/贴图/光栅；
- **限制**：只有 LBS（无对偶四元数，极端扭转会"糖纸"）；没有 morph target；骨骼数受 JOINTS_0 的 u16 限制（实际 ≤65 535）。

对照演示：`python tools/demo_skin.py` → `generated/skin_demo/`（连续蒙皮管 vs 刚性分段管，同一套 5 骨骼动画）。

### 7.1 把现有单位改成蒙皮变体（GI / 狗，`proc/skinned_units.py`）

不重写 builder，直接在现成单位上做后处理：

1. 在每条腿的髋节点下补子节点 `leg_*_knee`（髋→膝两段骨骼）；
2. 用连续管替换原来的腿圆柱：顶点权重在髋/膝之间线性混合，膝以下刚性跟随膝；
3. 脚掌从髋节点挪到膝节点（保持世界位置不变：`v_knee = v_hip + (hip - knee)`）；
4. 原 Walk 追加膝关节 `rx` 通道；Idle/Fire 不变；
5. **结构重排（validator 要求）**：蒙皮 mesh 必须是场景根节点、且根节点不能有动画。所以把原根的动画/刚性零件/四肢全部挪到子节点 `rig`，根只留蒙皮 mesh：
   - `root`（身份 TRS、无动画、`node.skin`）→ `rig`（承接原根动画 `ty/tx`）→ `rigid_body` + 髋/臂骨骼；
   - 否则 Khronos 会报 `NODE_SKINNED_MESH_NON_ROOT` / `ANIMATION_CHANNEL_TARGET_NODE_SKIN` 警告；
6. 变体**不注册进 `RA2_BUILDERS`**：59 个正式单位、golden、文档快照完全不变；`tests/test_skinned_units.py` 同时断言 59 注册表与 GI/狗原始 golden 哈希。

实测：GI 变体 4 joints（2 腿 × 髋/膝）、狗 8 joints；两者 Khronos **0 error / 0 warning**；sprite 端与刚性躯干共用同一条管线（Walk 中间帧对比见 `generated/skinned_units/compare_*.png`）。

### 7.2 P3.5 质量项

- **DQS（对偶四元数蒙皮）**：`render_unit(..., skinning_mode="dqs")`。把每根骨骼的 skin 矩阵转成 (q, d)，按权重混合并归一化，再做刚体变换；相对 LBS 可显著减少大角度关节的体积塌陷。GLB 仍只写 LBS 权重（glTF 没有 DQS 表达）。
- **脚部 IK**：`proc/ik.py` 的 `solve_two_bone` 在 y-z 平面解析求解（当前骨架绕 x 旋转）；`bake_foot_ik` 对 Walk/Idle 采样并用“地面 + 抬脚曲线”作目标，重写 hip/knee 的 `rx` 通道。GI/狗变体默认开启，脚底保持在 -0.02m 以上。
- **蒙皮 + 贴图**：`geom.textured(geom.skinned(...), "camo")`；sprite 端 UV 用**绑定姿势**坐标（`_world_parts` 额外返回 `uv_verts`），所以形变时贴图不会滑动。
- **性能**：`proc/skinning.py` 向量化（numpy）；`render_dirs/anim_strip` 支持 `jobs=N` 多进程，输出与单进程逐字节一致；CLI 加 `--jobs`。
- 对照产物：`python tools/demo_p35.py` → `generated/p35/{compare_dqs,compare_dqs_texture,textured_skinned}.png`。

### 7.3 P3.8：武器独立动画、真实脚底双点 IK、多骨触手

- **3D 两骨骼 IK**（`ik.solve_two_bone_3d` / `_solve_3d_len`）：先在“肩—目标—pole”平面内用余弦定理解出肘位，再构造完整肩旋转矩阵（局部 x = 铰链法向、局部 -y = 上臂方向）并反解 `rx/ry/rz`。若只用 `rx/rz`（2 自由度），前臂会因缺少绕上臂的 roll 而到不了目标。
- **武器独立动画 + 手 IK 同步**：`gun` 节点单独做 Fire 后坐（`tx/ty/rz`）和 Reload 换弹（枪上抬 + `mag` 弹匣下坠/插回）；`bake_hand_ik_nodes` 在 `Fire/Reload` 上按 **枪的关键帧时间 ∪ 均匀采样** 逐帧求解双手，目标直接取 `grip_front/grip_rear` 节点世界坐标——后坐峰值不会漏帧，腕部误差 <1e-3（单测覆盖 Fire/Reload 多个时刻）。
- **手指骨**：`hand_*` 下 3 根 `finger_*` 骨；Fire 收拢 `-70°`，Reload 半松/再收。
- **真实脚底双点 IK**：鞋底拆成 heel/toe 两块（`ankle` + `toe` 骨）；由两点局部坐标解脚掌俯仰 `φ = atan2(-(toe_y-heel_y), toe_x-heel_x)`，踝高取 `ground - (heel 点旋转后的 y 偏移)`，支撑相**脚跟/脚尖同时贴地**（单测 <1e-3）；摆动相抬脚并让 `toe` 下压（`rz`）。
- **rig 下沉**：原 Walk 的 root 抬升会使髋到脚距离超过腿长（IK 不可达），变体把 `rig` 的 `ty` 改成小幅下沉（GI 12mm、狗 20mm）。
- **多骨触手**：squid 每条触手 **6 根骨骼**（arm + b1..b5，共 **36 joints**），权重沿长度在相邻骨间混合；Idle 按骨序号给相位/递增幅度，形成沿触手传播的逐段行波。
- 产物：`python tools/demo_skinned_units.py` → `generated/skinned_units/{compare_gi,compare_dog,compare_squid,walk_*,hands_gi_fire,reload_gi}.png` 与三个 GLB（Khronos 0/0）。
