# 05 · GLB 导出（`glb.py` 完全参考）

`glb.py`（792 行）是项目里最"硬"的一段：没有任何 glTF 库，直接 `struct.pack` 拼二进制。大致分布：**几何处理（weld + auto-smooth + UV）约一半，打包/节点/材质/贴图约三分之一，动画合成约五分之一**。

输出契约：**glTF 2.0 二进制（.glb）**，无扩展、无贴图、无蒙皮；顶点色 + 两个固定 PBR 材质 + 每节点 TRS + 三条以内动画。

---

## 1. 容器布局

```
偏移   长度        内容
0      12          header: magic="glTF" | version=2 | total_length
12     8           chunk0 header: length | type=0x4E4F534A ("JSON")
20     jlen        JSON（UTF-8，紧凑分隔符，右侧补空格 0x20 到 4 字节对齐）
20+jlen 8          chunk1 header: length | type=0x004E4942 ("BIN\0")
28+jlen blen       BIN（右侧补 0x00 到 4 字节对齐）
```

代码（`glb.build_glb` 尾部）：

```python
json_bytes = json.dumps(root, separators=(",", ":")).encode()
json_bytes += b" " * (-len(json_bytes) % 4)
bin_bytes   = bytes(bin_data) + b"\0" * (-len(bin_data) % 4)
total = 12 + 8 + len(json_bytes) + 8 + len(bin_bytes)
return (b"glTF" + struct.pack("<II", 2, total)
        + struct.pack("<II", len(json_bytes), CHUNK_JSON) + json_bytes
        + struct.pack("<II", len(bin_bytes), CHUNK_BIN) + bin_bytes)
```

注意 `JSON` chunk 用**空格**补齐（规范要求），`BIN` chunk 用 **0** 补齐。`buffers[0].byteLength` 写的是**未补齐**的 `len(bin_data)`，所以 `verify_glb` 用的是 `<=` 而不是 `==`。

JSON 用默认 `ensure_ascii=True`：非 ASCII 节点名会被转义（`\uXXXX`），合法但不可读；当前所有节点名都是 ASCII。规范里的魔法数在模块顶部命名（`TARGET_ARRAY_BUFFER`、`TARGET_ELEMENT_ARRAY_BUFFER`、`COMPONENT_FLOAT`、`COMPONENT_UNSIGNED_SHORT`、`MODE_TRIANGLES`、`UINT16_MAX`、`COMPONENT_SIZE`、`TYPE_COMPONENTS`），不要直接写数字。

**bufferView 4 字节对齐**：`add_view` 在写入前先补：

```python
def add_view(data, target=None):
    pad = -len(bin_data) % 4
    if pad:
        bin_data.extend(b"\0" * pad)
    views.append({"buffer": 0, "byteOffset": len(bin_data), "byteLength": len(data), ...})
```

这是重构后的**保证**（旧实现靠"索引数恒为偶"碰巧成立），`verify_glb` 会逐个校验 `byteOffset % 4 == 0`。

---

## 2. 顶点处理流水线（`_build_geom`）

```python
_build_geom(items, smooth_deg=30.0) -> (pos, nrm, uv, col, idx)
# items = [(Mesh, (r,g,b), xf 或 None)]
```

`smooth_deg=30` 是写死默认值，`build_glb` 调用时不传参（即全局 30°）。

### 步骤 1：tri soup（逐面 flat 法线）

朝外校准与 Newell 法线**只有一份实现**：`geom.iter_faces(mesh, xf)`（导出端）→ `geom.iter_world_faces(verts, faces, center)`（共享内核），yield `(w, unit_normal, face_center, area)`。`glb._face_normal` 与 `render._mesh_faces` 里各写一份的旧代码已删除（两份实现曾演化出行为差异）。

对 `iter_faces` 的每个面：

1. 顶点属性写入 soup：`pos = v`，`uv = _tri_uv(v, nrm)`，`col = color/255`；
2. fan 三角化 `(base, base+i, base+i+1)`。

导出端的朝外中心是**变换后的 mesh 顶点均值**（`iter_faces` 里 `mat_apply(xf, centroid(mesh.verts))`），与重构前的 glb 行为逐位一致；`render` 端用世界坐标顶点均值（`geom.centroid(verts)`）。

### 步骤 2：三平面 UV（`_tri_uv`，`UV_SCALE = 0.5`）

```python
ax, ay, az = abs(n[0]), abs(n[1]), abs(n[2])
if ax >= ay and ax >= az:   u, v = p.z, p.y      # 法线主导 x → 投到 zy 平面
elif ay >= az:              u, v = p.x, p.z      # 主导 y → xz 平面
else:                        u, v = p.x, p.y      # 主导 z → xy 平面
return (u * 0.5, v * 0.5)                        # 每 2 米一个 UV 单位
```

用途：顶点色不需要 UV，但引擎/后处理要求 `TEXCOORD_0` 存在；三平面投影给出**无 seam、连续**的兜底 UV。代价：45° 斜面两侧的纹理方向会突变（真贴图时会在这些棱上出现方向突变，属于三平面映射的固有取舍）。

### 步骤 2.1：贴图 UV（P1，`proc/texture.py`）

有贴图时不再用上面的 `_tri_uv`，改由 `texture.face_uvs(w, n, bbox, mode, scale, wrap)` 产出：

- **`triplanar`**：同样的三平面投影，但乘 `uv_scale`（迷彩每 2.5 米左右一个循环），wrap=REPEAT；
- **`decal`**：把**整个部件的世界包围盒**投到 0..1（编号/星标这类一次性贴花），wrap=CLAMP；
- UV 用**未旋转**的模型空间顶点计算（`_collect_from_parts` 把旋转前的世界坐标一并传下去），否则纹理随朝向滑动；
- GLB 与 sprite 渲染共用 `texture.face_uvs` 这一份实现，避免两边漂移。

贴图本身是**运行时程序化生成**的（`proc/texture.py`：迷彩/金属/橡胶/玻璃/编号贴花，固定种子 + PIL/numpy），不依赖外部图片文件；`png_bytes()` 在固定 Pillow 版本下确定，可直接内嵌进 GLB 并做 golden。

### 步骤 3：weld（量化键 + 邻格容差）

```python
key = q(pos, 1000) + q(uv, 100) + q(col, 255)   # 3 个 int + 2 个 int + 3 个 int
# q(v, s) = tuple(floor(x*s + 0.5) for x in v)
```

- pos 量化到 **1 mm**（`s=1000`），uv 到 **0.01**，颜色到 **1/255**。
- 查找时除了精确命中，还会检查 pos 三个维度上的 **±1 邻格**（27 次查表）：

```python
for dx in (-1, 0, 1):
  for dy in (-1, 0, 1):
    for dz in (-1, 0, 1):
      wi = weld_id.get((x+dx, y+dy, z+dz) + key[3:])
```

  目的：两个几何上完全重合、但因浮点误差落到相邻网格的顶点（例如 `0.04999` 与 `0.05001`）仍能并成一个。**只有位置有容差，uv/颜色必须完全量化相等**——这保证了不同颜色的零件不会被误焊（颜色是 key 的一部分）。

- 焊接只发生在**同一个 primitive 的 entries 内**（同一节点、同一 shiny 分组）。不同节点之间不焊（否则共享顶点会被不同节点的 TRS 撕开）。

### 步骤 4：逐面法线（weld 后）+ 面积

```python
n = cross(pb-pa, pc-pa); area = |n|/2; fnorm.append((n/|n|, area))
```

用焊后的真实三角形重算法线，避免量化前的偏差。

### 步骤 5：auto-smooth（30° 聚簇）

```python
cos_lim = cos(radians(30)) = 0.866
for each vertex:
    for each incident face (按出现顺序):
        for each existing cluster rep:
            if dot(rep, fn) >= cos_lim: 归入该簇; break
        else: 新建簇(rep = 该面法线)
```

- 结果：**box 的 6 个面法线两两夹角 > 60° → 各成簇 → 棱锐利；球/loft 的相邻面 < 30° → 同簇 → 平滑**。
- 聚类只与**代表法线**比较（`clusters` 里存的是每个簇的第一个面法线），不是与簇均值迭代比较。所以一个顶点周围的面超过 30° 分布时，可能出现"按面出现顺序"决定的簇划分（结果确定但非最优）。对面数 < 10 的顶点影响可忽略。
- 输出顶点 = `(原顶点, 簇)` 对，法线为**簇内面积加权平均**再归一化：

```python
acc += fn * area;  nrm = acc / |acc|
```

### 步骤 6：索引重映射 + 顶点上限（`GLBError`，不是 assert）

```python
out_idx.extend((key_to_out[(a, vf_cluster[(a, fi))]], ...))
_require(len(out_p) < UINT16_MAX,
         f"weld 后顶点 {len(out_p)} 超 uint16 上限（{UINT16_MAX}）")
```

⚠️ 报错信息里的数字是 **weld 后**顶点数，不是"面数"；如果超限，最有效的降法是减少 `segments`/`rings` 或拆节点（拆节点会拆 primitive，各自独立计数）。用 `_require` 而不是 `assert` 是为了 `python -O` 下仍然拦得住。

---

## 3. 静态烘焙（`_bake_parts`）

目的：**减少节点数与 drawcall**，同时保留节点层级（挂点、引擎按名查找）。GLB 的 22 节点/40 primitive 就是这么来的（若不烘焙，轮子的每个零件都会成为独立 mesh）。

```python
anim_nodes = union(所有 clip 的 key)        # 注意是并集：任一 clip 动画过就算"可动"

world[name] = 父世界矩阵 · 本节点 TRS       # 先序递归一遍
parent[child] = node.name

def anim_anc(name):                          # 最近的"可动"祖先（含自身）
    while name is not None:
        if name in anim_nodes: return name
        name = parent.get(name)
    return unit.root.name

target = anim_anc(node.name)
xf = None if target == node.name else inv(world[target]) · world[node.name]
assigned[target].append((mesh, color, shiny, xf))
```

要点：

1. **可动性按"任一 clip 出现"认定**：某节点只在 `Fire` 里动，它在 `Walk` 里也不会被烘焙掉（因为 GLB 的 mesh 绑定是静态的，不能按 clip 改变父子关系）。
2. `xf` 把子节点的几何变换到**目标祖先的局部空间**；同一目标下的所有零件随后被合进同一个 primitive（按材质分组）。
3. 根节点总在 `anim_nodes` 里（最差情况 `Fire` 的整体震动也会驱动它），所以任何静态子件最终都会落到某个可动祖先下。
4. `_mat_inv` 用高斯-约当求逆；矩阵奇异（节点基础 `scale` 含 0）会 `raise GLBError("矩阵奇异：节点 scale 含 0，无法烘焙零件")`（重构前是 `ValueError`）。**动画里用 `s: 0` 做"消失"是安全的**（scale 是动画值，不影响静态矩阵），但**节点基础 `scale` 不要写 0**。

---

## 4. primitive 分组与共享

```python
for n in nodes:
    entries = baked.get(n.name, [])
    # P1：有贴图时按 (shiny, texture, wrap) 再分组；无贴图仍是最多 2 个 primitive/节点
    for shiny, tex_name, wrap in groups_of(entries):
        prims.append(emit_primitive(grp))
```

`emit_primitive` 先把**同节点同材质的全部零件**合成一个三角汤，pack 出 5 个属性字节串（POSITION/NORMAL/TEXCOORD_0/COLOR_0/索引），再用**字节摘要 + 材质**查缓存：

```python
def _primitive_key(blobs, shiny, material):
    h = hashlib.blake2b(digest_size=16)      # 128 bit，碰撞概率可忽略
    for blob in blobs:
        h.update(blob)
    return h.digest() + bytes([1 if shiny else 0]) + struct.pack("<H", material)
```

- 命中 → 直接复用同一个 `primitive` dict（即共用 accessor/bufferView，零额外字节）；
- 未命中 → 新建 5 个 bufferView + 5 个 accessor。属性字节只 pack 一次，miss 分支直接复用（旧实现 miss 时又 pack 一遍）。

**旧实现把几十 KB 的字节串直接当 dict key**（内存占用与哈希代价都高），现在只留 16 字节摘要。

**这是"18 个轮子只存一份几何"的机制**：`_wheel_row` 里每个轮子的 mesh 完全一致（辐条相位差通过节点 `rot=(0,0,i*28)` 实现，不写进几何），所以 18 个轮节点 → 1 份几何、18 个 node 各自 `meshes[]` 条目但 primitive 内容相同 → accessor 级别共享。实测 `ra2_allies_grizzly`：40 primitive / 90 accessor（若完全不共享，18 个轮 × 2 primitive × 5 accessor = 180+）。

⚠️ 缓存 key 含 `shiny` 与**材质（贴图+wrap）**，但不含节点名：**同形同色/同贴图的两个不同部件会共享几何**，这是期望行为；**同形不同色/不同贴图不会**（颜色在 COLOR_0 字节里，贴图在材质索引里）。

---

## 5. 动画导出

```python
for anim_name, spec in unit.animations.items():
    if not spec: continue           # 空 spec 不导出（避免空 channels/samplers 告警）
    for node_name, props in spec.items():
        _require(node_name in index_of, f"{unit.name}: 动画 {anim_name} 引用了不存在的节点 …")
        node = nodes[index_of[node_name]]
        rot_props = {rx,ry,rz}; loc_props = {tx,ty,tz}; scl_props = {s,sx,sy,sz}
```

节点不存在不再靠 `unit.find()` 抛 `KeyError`，而是显式 `_require` → `GLBError`（`rts.finalize` 已经先拦过一遍，这里是第二道）。

### 5.1 rotation：三轴并集 → 单条 quaternion channel

```python
times = sorted({t for keys in rot_props.values() for t, _ in keys})   # 并集去重排序
for t in times:
    e = (_axis_val("rx", t, node.rot[0]),
         _axis_val("ry", t, node.rot[1]),
         _axis_val("rz", t, node.rot[2]))
    quats.extend(euler_to_quat(e))
```

- 缺失的轴用**节点基础旋转**补（`node.rot[i]`），所以只写 `rz` 的轮子不会把 `rx/ry` 归零。
- 采样是"欧拉角线性插值 → 转四元数"，**不是 slerp**。输出 `interpolation: "LINEAR"`，由播放器在四元数间做 slerp/lerp——两次插值叠加，对小幅、单调的关键帧无可见误差；对跨越 ±180° 的通道会绕远路（见 04 篇）。
- glTF 规范要求同节点同 path 只能一条 channel，所以必须这样合并。

### 5.2 translation / scale

```python
loc: times = 三轴并集；每时刻用未出现的轴填 node.pos[i]
scl: 若 "s" 存在 → (v,v,v)；否则逐轴填 node.scale[i]
```

### 5.3 accessor 细节

```python
def _pack_times(times):
    return add_accessor(view, len(times), COMPONENT_FLOAT, "SCALAR", [times[0]], [times[-1]])
```

- 时间 accessor 带 `min/max`（部分 loader 依赖它算动画长度；`verify_glb` 不强制检查时间 accessor，但导出器写了）。
- 输出 accessor **不带 min/max**（规范只强制 POSITION）。

### 5.4 clip extras（单一来源）

```python
# P1：有贴图时按 (shiny, texture, wrap) 派生材质；无贴图仍走 0/1 两个固定材质
material = material_for(shiny, tex_name, wrap)   # 贴图材质 = matte/shiny 参数 + baseColorTexture
"extras": anim_extras(unit, anim_name, spec)     # 不传 loop_names，默认读 unit.loop_anims

# model.anim_extras —— GLB 与 sprite meta.json 共用的唯一实现
if loop_names is None:
    loop_names = getattr(unit, "loop_anims", None) or LOOP_ANIM_NAMES
extras = {"duration": round(anim_duration(spec), 3), "loop": name in loop_names}
cycle = (unit.meta or {}).get("walkCycleDistance")
if name == "Walk" and cycle: extras["cycleDistance"] = cycle
```

- `duration` 保留 **3 位小数**，与 `meta.json` 完全同源（重构前 GLB 写原始浮点、meta.json 写 round 值，"数值一致但字符可能不同"；现在同一函数产出）。
- 整数秒会序列化成 `4` 而不是 `4.0`（`round(4, 3) == 4`，JSON 里就是整数）。
- **loop 集合挂在 `Unit.loop_anims` 上**：`model.Unit.__init__(..., loop_anims=None)` 默认 `LOOP_ANIM_NAMES`（`{Idle, Walk, Move}`），legacy 单位经 `units._legacy_unit(...)` 传 `LEGACY_LOOP_ANIMS`（`{Idle, Walk, Move, Run}`）。`glb.build_glb` 与 `main._meta_of` **都不传 `loop_names`**，两边都从 `unit.loop_anims` 取，因此 **GLB extras 与 `meta.json.anims` 对 RA2 与 legacy 都逐字段一致**（`tests/test_pipeline.py` 两条断言）。
- **不要再在 `glb.py` 里另写一份 loop/cycleDistance 逻辑**——那正是重构前的坑（新增第四轨要改两处）。

---

## 6. 节点与材质

```python
gn = {"name": n.name, "translation": n.pos,
      "rotation": euler_to_quat(n.rot), "scale": n.scale}
if kids: gn["children"] = kids
if prims: gl_meshes.append({"name": n.name, "primitives": prims}); gn["mesh"] = len(gl_meshes)-1
```

- **每个节点都写 `translation/rotation/scale`**（即使为单位值）——显式优于省略，避免 loader 默认值差异。
- `scenes[0] = {"name": "Scene", "nodes": [0]}`：根节点必须是 `unit.nodes()[0]`（`walk()` 先序，所以是 `unit.root`）。
- 空节点（挂点）保留，只有 `mesh` 属性缺失。
- `build_glb` 的**第一步**是 `_check_unique_names([n.name for n in nodes], unit.name)`：节点重名会让 `index_of` 覆盖、动画 channel 绑错节点。

材质固定两条基础档，索引即 primitive 的 `material`：

```python
0 "matte": metallic 0.0, roughness 0.92, baseColorFactor [1,1,1,1]   # 涂装/橡胶/织物/皮肤
1 "shiny": metallic 0.55, roughness 0.28, baseColorFactor [1,1,1,1]  # 金属/玻璃/晶体
```

`baseColorFactor` 全白，**顶点色颜色由 `COLOR_0` 提供**（顶点色 × 材质基色）。

P1 起，带贴图的零件会追加材质（索引从 2 开始）：同名 `matte/shiny` 参数 + `baseColorTexture`（引用 `textures[]` → `images[]`，PNG 内嵌在 BIN chunk 的 bufferView 里），并按 `(shiny, texture, wrap)` 分组 primitive。**无贴图单位仍然只有上面两条材质、且不写 `images/samplers/textures` 数组，JSON 与重构前逐字节一致**。实测 `ra2_demo_grizzly_textured`：6 张 256² PNG、6 个 texture、8 个材质（2 基础 + 6 贴图档）。

### 6.1 蒙皮（P3）

带 `mesh.weights` 的 primitive 会额外写：

```python
attrs["JOINTS_0"]  = accessor(COMPONENT_UNSIGNED_SHORT, "VEC4", count=顶点数)
attrs["WEIGHTS_0"] = accessor(COMPONENT_FLOAT, "VEC4", count=顶点数)
gn["skin"] = skin_index
```

`skins[]`：

```python
{"joints": [node indices], "skeleton": joints[0],
 "inverseBindMatrices": accessor(MAT4, count=len(joints))}
```

- **IBM 视图不能标 `ARRAY_BUFFER`**（Khronos validator 的 `BUFFER_VIEW_TARGET_OVERRIDE`）：用 `add_view(data)` 不传 target；
- IBM = `inverse(骨骼绑定姿势世界矩阵)`，MAT4 按 **列主序** 打包（`m[row][col]` 取 `[col][row]` 写入）；
- 蒙皮 mesh 必须挂在**身份 TRS 节点**（glTF 会忽略该节点 transform），同一节点不能混蒙皮/非蒙皮 primitive；
- 每个顶点最多 4 个影响，导出前按权重降序截断并校验权重和 = 1；
- 权重与 joint 索引都计入 primitive 缓存键（`skin_key`），避免不同权重/骨骼集合错误共享 accessor。

实测 `ra2_demo_tentacle_skinned`：1 个 skin / 5 joints；`JOINTS_0+WEIGHTS_0` 与普通属性并存，Khronos validator **0 error / 0 warning**。

> P3.5 的 DQS 只用于 sprite 渲染端（`skinning_mode="dqs"`）；glTF 只能表达 LBS，所以 GLB 里始终是 `WEIGHTS_0` 的线性混合语义。要导出 DQS 质量需要在引擎侧自行实现（或把 DQS 结果预烘焙成顶点动画，代价很大）。

---

## 7. `verify_glb` 的校验清单（改导出器后必须全绿）

所有检查都走 `GLBError` + `_require`，**不是 assert**——`python -O` 不会把门禁阉割成分空函数（`tests/test_glb.py:test_verification_survives_python_optimized_mode` 用 `-O` 子进程钉住这条）。

| # | 检查 | 实现位置 | 失败含义 |
|---|---|---|---|
| 1 | GLB 头：总长 ≥ 20、`magic == b"glTF"`、`version == 2`、`total == len(glb)` | `_read_glb` | 头部损坏 / 长度没算对 |
| 2 | 两个 chunk：chunk0 必须是 JSON 且不越界、JSON 可解析；chunk1 必须存在、是 BIN 且不越界 | `_read_glb` | chunk 顺序/长度错 |
| 3 | `buffers[0].byteLength <= len(BIN)`（BIN 有补齐，所以是 `<=`） | `verify_glb` | 声明比实际大（漏数据） |
| 4 | 每个 `bufferView.byteOffset % 4 == 0` 且 `offset + byteLength <= len(BIN)` | `verify_glb` | 4 字节对齐被破坏 / 视图越界 |
| 5 | 每个 accessor：`bufferView` 索引合法、`componentType`/`type` 已知、`byteOffset` 按 componentType 对齐、`count*comp*ncomp` 不越界 | `verify_glb` | accessor 越界（count/type 写错） |
| 6 | 节点名唯一；`children` 索引与 `scenes[*].nodes` 索引合法 | `verify_glb`（`_check_unique_names`） | 动画绑错节点 / 场景引用坏 |
| 7 | 每个 POSITION accessor 存在且带 `min`/`max` | `verify_glb` | 部分 loader 直接拒绝该 mesh |
| 8 | 每个 primitive 含 `NORMAL` 与 `TEXCOORD_0` | `verify_glb` | 引擎着色/贴图管线崩（历史 P0-1） |
| 9 | 动画：`channels` 非空；channel 的 `node` 越界检查；`path ∈ {translation,rotation,scale}`；同节点同 path 不重复；`sampler` 索引合法；`len(animations) == expect_anims` | `verify_glb` | 违反 glTF 规范 / 动画丢失（历史 P0-3） |
| 10 | 贴图链路（仅带贴图时）：`images[*].bufferView` 合法且数据在 BIN 内、`mimeType` 合法；`textures[*].source/sampler` 合法；`materials[*].baseColorTexture.index` 合法；每个 primitive 的 `material` 索引合法 | `verify_glb` | 贴图引用坏 → 引擎贴图丢失/报错 |
| 11 | 蒙皮链路（仅带蒙皮时）：`skins[*].joints` 索引合法、IBM 为 MAT4 且数量匹配；`node.skin` 合法且节点有 mesh + 身份 TRS；`JOINTS_0/WEIGHTS_0` 成对、VEC4、与 POSITION 同数；权重 ∈ [0,1] 且每个顶点和为 1 | `verify_glb` | 蒙皮绑定错 → 模型炸开/权重漂移 |

调用点（两处，`expect_anims` 必须是**非空 clip 数**）：

```python
n_anims = sum(1 for a in unit.animations.values() if a)     # main.py / build_ra2.py
verify_glb(glb, expect_anims=n_anims)
```

可选的外部复核（**不是运行依赖**，需要 node/npm）：`tools/validate_glb.mjs` 调 Khronos glTF-Validator 校验 `generated/glb` 与 `generated/legacy/glb`，实测 59 RA2 + 6 legacy = 65 个文件 errors=0 / warnings=0；带贴图的 `generated/demo_textured/ra2_demo_grizzly_textured.glb` 也是 errors=0（含 6 张内嵌 PNG 贴图）。它覆盖 `verify_glb` 不做的数值级校验，适合进 CI 之前跑一次。

### 仍未校验、需要人工留意

| 项 | 现状 | 建议 |
|---|---|---|
| `min/max` 数值正确性 | 只检查存在，不重算 | 用实际数据重算比对（+ 可选外部 validator） |
| 索引值是否 < 顶点数 | 只查字节范围，不逐值检查 | 可选：`max(idx) < len(pos)` |
| sampler `input.count` 与 `output.count` 是否匹配 | 未检查 | 导出逻辑本身保证（同一 `times` 列表），但门禁没兜底 |
| NaN/Inf | 未检查 | 建模时避免 `scale=0`；`iter_world_faces` 对零模长法线已回退 `(0,0,0)` |
| `accessor.byteOffset` 非 0 的取值 | 导出器恒写 0 | 若将来做顶点复用需补检查 |

---

## 8. 已知风险与改法

### 8.1 4 字节对齐（已修复，且是"保证"不再是"巧合"）

旧 `add_view` 不做对齐：若某 primitive 的索引数为奇数，`len(idx)*2 ≡ 2 (mod 4)`，下一个 float bufferView 的 offset 就不是 4 的倍数，违反"accessor offset 必须是 component size 的倍数"。现在 `add_view` 无条件补齐，`verify_glb` 也逐个校验。

当前 59 个 RA2 GLB 的索引数都是偶数，**补齐分支实际没有触发**，所以 **RA2 的 BIN chunk 与重构前基线逐字节一致（实测 59/59）**。JSON 有 10 个文件不同，逐类核对过，均不是几何/对齐问题：

- 5 个是 `Walk.duration` 由 `0.7000000000000001` 收敛为 `0.7`（`anim_extras` 的 `round(...,3)`）；
- 其中 2 个（`ra2_soviet_squid` / `ra2_soviet_terror_drone`）同时有 `root.extras` 的 `unitType` 修正（`building` → `sea` / `air`）；
- 另 5 个（`ra2_allies_mcv` / `mirage` / `prism_tank`、`ra2_soviet_tesla_tank` / `war_miner`）是 `Hull.deck_y` 基准面重算带来的节点 `translation` 浮点末位差（如 `0.94` vs `0.9400000000000001`）。

legacy 6 个 GLB 是重构后重新导出的（BIN 与重构前基线不同，基线里的 legacy 产物已过期），落在 `generated/legacy/glb/`。若某天 RA2 的索引数变奇数，产物字节会变（一次性重导出全量 + 重算 golden）。

### 8.2 顶点上限（`GLBError`）

`_require(len(out_p) < UINT16_MAX)`：触发时 `build_ra2` 用 `logging.exception` 打印 `[FAIL] <unit>` 与完整 traceback，该单位不会写出文件（`p.write_bytes` 在其后）。当前最大值：RA2 1,558（`ra2_soviet_paratrooper`）、legacy 2,924（`grizzly_tank`），离 65,535 很远。

若将来要突破：把索引改成 uint32（`struct.pack("<{n}I")` + `componentType 5125`），`verify_glb` 的 `COMPONENT_SIZE` 表已支持 5125。代价：索引体积翻倍。

### 8.3 跨零件误焊

weld key 含 uv 与颜色，所以"不同颜色"不会焊；但**同色、位置重合、法线接近**的两个零件顶点会被焊成一个，随后 auto-smooth 会把它们当成连续曲面平均法线。典型场景：把同一颜色的两个 box 面贴在一起（缝隙为 0）。**修法**：留 0.002–0.005 的缝，或换一个近似色（配色常量里常备 `A_BODY/A_DARK/A_ACC` 三档就是为这个）。

### 8.4 开壳/偏心多体的"朝外校准"误判

见 03 篇。判据中心是**顶点均值**（`geom.centroid`），对开壳 mesh（`loft(arc=...)`）或质心偏离几何中心的组合体会失准。GLB 侧的后果是**法线反向 → 引擎里该面全黑或反光错**（双面材质看不出来，单面材质直接消失）。排查：`render` 出图对照（渲染器走同一个 `iter_world_faces`，若 sprite 也缺面就说明是几何问题而非导出问题）。

### 8.5 贴图渲染路径（P1.5：z-buffer + 双线性/mipmap + 描边）

P1.5 起，带贴图的 sprite 路径不再依赖画家顺序：`_draw_textured` 用**逐像素 z-buffer**（屏幕空间仿射深度，越大越近）、**双线性采样 + mipmap**（2×2 块平均金字塔，按屏幕 texel 密度选级）、以及**过深度测试的面描边**。超采样为 `SS_TEXTURED = 2`（逐像素成本比顶点色 painter 高），单 tile 约 3.7 s。

仍成立的边界：

- **只在贴图路径启用**：59 个顶点色单位仍走 PIL painter（为了保持逐字节/逐像素与重构前一致，z-buffer 没有回灌到 painter）；
- **没有透明/半透明混合**：贴图仍是不透明 RGBA（alpha 只用于 sprite 边缘），玻璃/火焰这类需要 alpha blend 的材质要等材质系统扩展；
- **没有各向异性过滤**：mip 是简单 2×2 盒式平均，极端斜视角仍可能有轻微模糊/闪烁；
- **mipmap 金字塔按需生成**（`_tex_mips` 缓存），贴图数量多时内存会上升（每张约 +1/3）。

### 8.6 蒙皮（P3）的边界

- `JOINTS_0` 用 UNSIGNED_SHORT，骨骼数理论上限 65 535（实际远低于此）；超过 4 影响/顶点会被截断（取权重最大的 4 个）。
- 只有 **线性混合蒙皮（LBS）**：极端扭转/180° 弯折会出现"糖纸"收缩；需要更高质量得换对偶四元数（导出端和 sprite 端都要改）。
- 蒙皮节点必须身份 TRS：如果将来要把蒙皮 mesh 挂在有位移的节点上，需要在导出时把顶点烘到根空间并给节点 identity。
- 无 morph target / 无 blend shape；面部表情这类需求不在当前范围。
- sprite 端 CPU 蒙皮是逐顶点 Python 循环：骨骼多、顶点多时会变慢（demo 的 5 骨骼/240 顶点可忽略）；需要时可向量化或缓存骨骼矩阵。

### 8.7 跨平台确定性（CI 必须过）

同一份代码在 Windows(UCRT) 与 Linux(glibc) 上，`sin/cos` 可能差 1 ulp；这些值经矩阵/几何放大后会让 GLB 字节不同，CI 的 golden 与 `git diff generated/glb` 就会全红（本仓库真实踩过）。

修法两层：

1. **不用 libm**：`proc/dmath.py` 用“规约到 [-π/4, π/4] + 泰勒多项式”实现纯 IEEE 四则运算的 `sin/cos`；`model.mat_trs`、`quat_axis`、`geom` 的圆柱/球/放样都改用它。
2. **量化**：`model.quantize()` 把 libm 结果/矩阵/顶点量化到 **1e-6**（几何精度 1 微米），并把 `-0.0` 归一成 `0.0`；GLB 的节点 TRS、动画关键帧、IBM 也走同一量化。

回归：`tests/test_determinism.py` 给 `math.sin/cos` 注入 1 ulp 扰动后重建，断言 GLB 哈希不变；CI 里的 `git diff --exit-code -- generated/glb/` 是第二道。

---

## 9. 一份实测产物的解剖（`ra2_allies_grizzly.glb`，67,956 B）

```
nodes=22  meshes=22  primitives=40  accessors=90  bufferViews=90  animations=3
root.extras = {"unitType":"tracked","speed":3.2,"walkCycleDistance":1.26}
Idle: channels=3   duration=4    loop=true
Walk: channels=19  duration=0.7  loop=true  cycleDistance=1.26
Fire: channels=3   duration=0.3  loop=false
materials: matte(0.0/0.92) | shiny(0.55/0.28)
nodes: hull, wheel_l0..l6, wheel_r0..r6, wheel_idler_l, wheel_sprocket_l,
       wheel_idler_r, wheel_sprocket_r, turret, barrel, antenna
```

- 22 个节点 = `_bake_parts` 后仍保留的全部节点（几乎都可动：轮子/炮塔/炮管/天线都参与动画）。
- 40 个 primitive ≈ 每节点最多 2 个（matte + shiny）；轮子只有 2 个 primitive 且 accessor 共享。
- Walk 的 19 条 channel = 18 个轮子（`rz`）+ `hull`（`ty`）。Idle 的 3 条 = `hull`(ty) + `barrel`(rz) + `antenna`(rz)。

对照 legacy 的 `grizzly_tank.glb`（同一造型的写实版，**173,648 B**）：节点 22、primitive 43、顶点 2,924、三角面 1,988；`Idle` 3 条 channel（duration 4），`Move` **20 条** = 19 条 rotation（18 个轮子 + `turret`）+ 1 条 translation（`hull`），duration 0.7。其中的 `turret` 通道值是恒 0（`[(0,0),(0.7,0)]`）—— 属遗留噪声，删掉能省 1 条 channel 与一小组 sampler。
