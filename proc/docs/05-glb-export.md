# 05 · GLB 导出（gglb.pyg 完全参考）

gglb.pyg（579 行）是项目里最"硬"的一段：没有任何 glTF 库，直接 gstruct.packg 拼二进制。大致分布：**几何处理（weld + auto-smooth）约一半，打包/节点/材质约三分之一，动画合成约五分之一**。

输出契约：**glTF 2.0 二进制（.glb）**，无扩展、无贴图、无蒙皮；顶点色 + 两个固定 PBR 材质 + 每节点 TRS + 三条以内动画。

---

## 1. 容器布局

ggg
偏移   长度        内容
0      12          header: magic="glTF" | version=2 | total_length
12     8           chunk0 header: length | type=0x4E4F534A ("JSON")
20     jlen        JSON（UTF-8，紧凑分隔符，右侧补空格 0x20 到 4 字节对齐）
20+jlen 8          chunk1 header: length | type=0x004E4942 ("BIN\0")
28+jlen blen       BIN（右侧补 0x00 到 4 字节对齐）
ggg

代码（gglb.build_glbg 尾部）：

gggpython
json_bytes = json.dumps(root, separators=(",", ":")).encode()
json_bytes += b" " * (-len(json_bytes) % 4)
bin_bytes   = bytes(bin_data) + b"\0" * (-len(bin_data) % 4)
total = 12 + 8 + len(json_bytes) + 8 + len(bin_bytes)
return (b"glTF" + struct.pack("<II", 2, total)
        + struct.pack("<II", len(json_bytes), CHUNK_JSON) + json_bytes
        + struct.pack("<II", len(bin_bytes), CHUNK_BIN) + bin_bytes)
ggg

注意 gJSONg chunk 用**空格**补齐（规范要求），gBINg chunk 用 **0** 补齐。gbuffers[0].byteLengthg 写的是**未补齐**的 glen(bin_data)g，所以 gverify_glbg 用的是 g<=g 而不是 g==g。

JSON 用默认 gensure_ascii=Trueg：非 ASCII 节点名会被转义（g\uXXXXg），合法但不可读；当前所有节点名都是 ASCII。规范里的魔法数在模块顶部命名（gTARGET_ARRAY_BUFFERg、gTARGET_ELEMENT_ARRAY_BUFFERg、gCOMPONENT_FLOATg、gCOMPONENT_UNSIGNED_SHORTg、gMODE_TRIANGLESg、gUINT16_MAXg、gCOMPONENT_SIZEg、gTYPE_COMPONENTSg），不要直接写数字。

**bufferView 4 字节对齐**：gadd_viewg 在写入前先补：

gggpython
def add_view(data, target=None):
    pad = -len(bin_data) % 4
    if pad:
        bin_data.extend(b"\0" * pad)
    views.append({"buffer": 0, "byteOffset": len(bin_data), "byteLength": len(data), ...})
ggg

这是重构后的**保证**（旧实现靠"索引数恒为偶"碰巧成立），gverify_glbg 会逐个校验 gbyteOffset % 4 == 0g。

---

## 2. 顶点处理流水线（g_build_geomg）

gggpython
_build_geom(items, smooth_deg=30.0) -> (pos, nrm, uv, col, idx)
# items = [(Mesh, (r,g,b), xf 或 None)]
ggg

gsmooth_deg=30g 是写死默认值，gbuild_glbg 调用时不传参（即全局 30°）。

### 步骤 1：tri soup（逐面 flat 法线）

朝外校准与 Newell 法线**只有一份实现**：ggeom.iter_faces(mesh, xf)g（导出端）→ ggeom.iter_world_faces(verts, faces, center)g（共享内核），yield g(w, unit_normal, face_center, area)g。gglb._face_normalg 与 grender._mesh_facesg 里各写一份的旧代码已删除（两份实现曾演化出行为差异）。

对 giter_facesg 的每个面：

1. 顶点属性写入 soup：gpos = vg，guv = _tri_uv(v, nrm)g，gcol = color/255g；
2. fan 三角化 g(base, base+i, base+i+1)g。

导出端的朝外中心是**变换后的 mesh 顶点均值**（giter_facesg 里 gmat_apply(xf, centroid(mesh.verts))g），与重构前的 glb 行为逐位一致；grenderg 端用世界坐标顶点均值（ggeom.centroid(verts)g）。

### 步骤 2：三平面 UV（g_tri_uvg，gUV_SCALE = 0.5g）

gggpython
ax, ay, az = abs(n[0]), abs(n[1]), abs(n[2])
if ax >= ay and ax >= az:   u, v = p.z, p.y      # 法线主导 x → 投到 zy 平面
elif ay >= az:              u, v = p.x, p.z      # 主导 y → xz 平面
else:                        u, v = p.x, p.y      # 主导 z → xy 平面
return (u * 0.5, v * 0.5)                        # 每 2 米一个 UV 单位
ggg

用途：顶点色不需要 UV，但引擎/后处理要求 gTEXCOORD_0g 存在；三平面投影给出**无 seam、连续**的兜底 UV。代价：45° 斜面两侧的纹理方向会突变（若将来真贴图，会在这些棱上出现接缝，这也是没人贴图的原因之一）。

### 步骤 3：weld（量化键 + 邻格容差）

gggpython
key = q(pos, 1000) + q(uv, 100) + q(col, 255)   # 3 个 int + 2 个 int + 3 个 int
# q(v, s) = tuple(floor(x*s + 0.5) for x in v)
ggg

- pos 量化到 **1 mm**（gs=1000g），uv 到 **0.01**，颜色到 **1/255**。
- 查找时除了精确命中，还会检查 pos 三个维度上的 **±1 邻格**（27 次查表）：

gggpython
for dx in (-1, 0, 1):
  for dy in (-1, 0, 1):
    for dz in (-1, 0, 1):
      wi = weld_id.get((x+dx, y+dy, z+dz) + key[3:])
ggg

  目的：两个几何上完全重合、但因浮点误差落到相邻网格的顶点（例如 g0.04999g 与 g0.05001g）仍能并成一个。**只有位置有容差，uv/颜色必须完全量化相等**——这保证了不同颜色的零件不会被误焊（颜色是 key 的一部分）。

- 焊接只发生在**同一个 primitive 的 entries 内**（同一节点、同一 shiny 分组）。不同节点之间不焊（否则共享顶点会被不同节点的 TRS 撕开）。

### 步骤 4：逐面法线（weld 后）+ 面积

gggpython
n = cross(pb-pa, pc-pa); area = |n|/2; fnorm.append((n/|n|, area))
ggg

用焊后的真实三角形重算法线，避免量化前的偏差。

### 步骤 5：auto-smooth（30° 聚簇）

gggpython
cos_lim = cos(radians(30)) = 0.866
for each vertex:
    for each incident face (按出现顺序):
        for each existing cluster rep:
            if dot(rep, fn) >= cos_lim: 归入该簇; break
        else: 新建簇(rep = 该面法线)
ggg

- 结果：**box 的 6 个面法线两两夹角 > 60° → 各成簇 → 棱锐利；球/loft 的相邻面 < 30° → 同簇 → 平滑**。
- 聚类只与**代表法线**比较（gclustersg 里存的是每个簇的第一个面法线），不是与簇均值迭代比较。所以一个顶点周围的面超过 30° 分布时，可能出现"按面出现顺序"决定的簇划分（结果确定但非最优）。对面数 < 10 的顶点影响可忽略。
- 输出顶点 = g(原顶点, 簇)g 对，法线为**簇内面积加权平均**再归一化：

gggpython
acc += fn * area;  nrm = acc / |acc|
ggg

### 步骤 6：索引重映射 + 顶点上限（gGLBErrorg，不是 assert）

gggpython
out_idx.extend((key_to_out[(a, vf_cluster[(a, fi))]], ...))
_require(len(out_p) < UINT16_MAX,
         f"weld 后顶点 {len(out_p)} 超 uint16 上限（{UINT16_MAX}）")
ggg

⚠️ 报错信息里的数字是 **weld 后**顶点数，不是"面数"；如果超限，最有效的降法是减少 gsegmentsg/gringsg 或拆节点（拆节点会拆 primitive，各自独立计数）。用 g_requireg 而不是 gassertg 是为了 gpython -Og 下仍然拦得住。

---

## 3. 静态烘焙（g_bake_partsg）

目的：**减少节点数与 drawcall**，同时保留节点层级（挂点、引擎按名查找）。GLB 的 22 节点/40 primitive 就是这么来的（若不烘焙，轮子的每个零件都会成为独立 mesh）。

gggpython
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
ggg

要点：

1. **可动性按"任一 clip 出现"认定**：某节点只在 gFireg 里动，它在 gWalkg 里也不会被烘焙掉（因为 GLB 的 mesh 绑定是静态的，不能按 clip 改变父子关系）。
2. gxfg 把子节点的几何变换到**目标祖先的局部空间**；同一目标下的所有零件随后被合进同一个 primitive（按材质分组）。
3. 根节点总在 ganim_nodesg 里（最差情况 gFireg 的整体震动也会驱动它），所以任何静态子件最终都会落到某个可动祖先下。
4. g_mat_invg 用高斯-约当求逆；矩阵奇异（节点基础 gscaleg 含 0）会 graise GLBError("矩阵奇异：节点 scale 含 0，无法烘焙零件")g（重构前是 gValueErrorg）。**动画里用 gs: 0g 做"消失"是安全的**（scale 是动画值，不影响静态矩阵），但**节点基础 gscaleg 不要写 0**。

---

## 4. primitive 分组与共享

gggpython
for n in nodes:
    entries = baked.get(n.name, [])
    for shiny in (False, True):                    # 每节点最多 2 个 primitive
        grp = [e for e in entries if e[2] == shiny]
        if grp: prims.append(emit_primitive(grp))
ggg

gemit_primitiveg 先把**同节点同材质的全部零件**合成一个三角汤，pack 出 5 个属性字节串（POSITION/NORMAL/TEXCOORD_0/COLOR_0/索引），再用**字节摘要**查缓存：

gggpython
def _primitive_key(blobs, shiny):
    h = hashlib.blake2b(digest_size=16)      # 128 bit，碰撞概率可忽略
    for blob in blobs:
        h.update(blob)
    return h.digest() + bytes([1 if shiny else 0])
ggg

- 命中 → 直接复用同一个 gprimitiveg dict（即共用 accessor/bufferView，零额外字节）；
- 未命中 → 新建 5 个 bufferView + 5 个 accessor。属性字节只 pack 一次，miss 分支直接复用（旧实现 miss 时又 pack 一遍）。

**旧实现把几十 KB 的字节串直接当 dict key**（内存占用与哈希代价都高），现在只留 16 字节摘要。

**这是"18 个轮子只存一份几何"的机制**：g_wheel_rowg 里每个轮子的 mesh 完全一致（辐条相位差通过节点 grot=(0,0,i*28)g 实现，不写进几何），所以 18 个轮节点 → 1 份几何、18 个 node 各自 gmeshes[]g 条目但 primitive 内容相同 → accessor 级别共享。实测 gra2_allies_grizzlyg：40 primitive / 90 accessor（若完全不共享，18 个轮 × 2 primitive × 5 accessor = 180+）。

⚠️ 缓存 key 含 gshinyg，但不含节点名：**同形同色的两个不同部件会共享几何**，这是期望行为；**同形不同色不会**（颜色在 COLOR_0 字节里）。

---

## 5. 动画导出

gggpython
for anim_name, spec in unit.animations.items():
    if not spec: continue           # 空 spec 不导出（避免空 channels/samplers 告警）
    for node_name, props in spec.items():
        _require(node_name in index_of, f"{unit.name}: 动画 {anim_name} 引用了不存在的节点 …")
        node = nodes[index_of[node_name]]
        rot_props = {rx,ry,rz}; loc_props = {tx,ty,tz}; scl_props = {s,sx,sy,sz}
ggg

节点不存在不再靠 gunit.find()g 抛 gKeyErrorg，而是显式 g_requireg → gGLBErrorg（grts.finalizeg 已经先拦过一遍，这里是第二道）。

### 5.1 rotation：三轴并集 → 单条 quaternion channel

gggpython
times = sorted({t for keys in rot_props.values() for t, _ in keys})   # 并集去重排序
for t in times:
    e = (_axis_val("rx", t, node.rot[0]),
         _axis_val("ry", t, node.rot[1]),
         _axis_val("rz", t, node.rot[2]))
    quats.extend(euler_to_quat(e))
ggg

- 缺失的轴用**节点基础旋转**补（gnode.rot[i]g），所以只写 grzg 的轮子不会把 grx/ryg 归零。
- 采样是"欧拉角线性插值 → 转四元数"，**不是 slerp**。输出 ginterpolation: "LINEAR"g，由播放器在四元数间做 slerp/lerp——两次插值叠加，对小幅、单调的关键帧无可见误差；对跨越 ±180° 的通道会绕远路（见 04 篇）。
- glTF 规范要求同节点同 path 只能一条 channel，所以必须这样合并。

### 5.2 translation / scale

gggpython
loc: times = 三轴并集；每时刻用未出现的轴填 node.pos[i]
scl: 若 "s" 存在 → (v,v,v)；否则逐轴填 node.scale[i]
ggg

### 5.3 accessor 细节

gggpython
def _pack_times(times):
    return add_accessor(view, len(times), COMPONENT_FLOAT, "SCALAR", [times[0]], [times[-1]])
ggg

- 时间 accessor 带 gmin/maxg（部分 loader 依赖它算动画长度；gverify_glbg 不强制检查时间 accessor，但导出器写了）。
- 输出 accessor **不带 min/max**（规范只强制 POSITION）。

### 5.4 clip extras（单一来源）

gggpython
# glb.build_glb 里：不传 loop_names，由 anim_extras 自己取 unit.loop_anims
"extras": anim_extras(unit, anim_name, spec)

# model.anim_extras —— GLB 与 sprite meta.json 共用的唯一实现
if loop_names is None:
    loop_names = getattr(unit, "loop_anims", None) or LOOP_ANIM_NAMES
extras = {"duration": round(anim_duration(spec), 3), "loop": name in loop_names}
cycle = (unit.meta or {}).get("walkCycleDistance")
if name == "Walk" and cycle: extras["cycleDistance"] = cycle
ggg

- gdurationg 保留 **3 位小数**，与 gmeta.jsong 完全同源（重构前 GLB 写原始浮点、meta.json 写 round 值，"数值一致但字符可能不同"；现在同一函数产出）。
- 整数秒会序列化成 g4g 而不是 g4.0g（ground(4, 3) == 4g，JSON 里就是整数）。
- **loop 集合挂在 gUnit.loop_animsg 上**：gmodel.Unit.__init__(..., loop_anims=None)g 默认 gLOOP_ANIM_NAMESg（g{Idle, Walk, Move}g），legacy 单位经 gunits._legacy_unit(...)g 传 gLEGACY_LOOP_ANIMSg（g{Idle, Walk, Move, Run}g）。gglb.build_glbg 与 gmain._meta_ofg **都不传 gloop_namesg**，两边都从 gunit.loop_animsg 取，因此 **GLB extras 与 gmeta.json.animsg 对 RA2 与 legacy 都逐字段一致**（gtests/test_pipeline.pyg 两条断言）。
- **不要再在 gglb.pyg 里另写一份 loop/cycleDistance 逻辑**——那正是重构前的坑（新增第四轨要改两处）。

---

## 6. 节点与材质

gggpython
gn = {"name": n.name, "translation": n.pos,
      "rotation": euler_to_quat(n.rot), "scale": n.scale}
if kids: gn["children"] = kids
if prims: gl_meshes.append({"name": n.name, "primitives": prims}); gn["mesh"] = len(gl_meshes)-1
ggg

- **每个节点都写 gtranslation/rotation/scaleg**（即使为单位值）——显式优于省略，避免 loader 默认值差异。
- gscenes[0] = {"name": "Scene", "nodes": [0]}g：根节点必须是 gunit.nodes()[0]g（gwalk()g 先序，所以是 gunit.rootg）。
- 空节点（挂点）保留，只有 gmeshg 属性缺失。
- gbuild_glbg 的**第一步**是 g_check_unique_names([n.name for n in nodes], unit.name)g：节点重名会让 gindex_ofg 覆盖、动画 channel 绑错节点。

材质固定两条，索引即 primitive 的 gmaterialg：

gggpython
0 "matte": metallic 0.0, roughness 0.92, baseColorFactor [1,1,1,1]   # 涂装/橡胶/织物/皮肤
1 "shiny": metallic 0.55, roughness 0.28, baseColorFactor [1,1,1,1]  # 金属/玻璃/晶体
ggg

gbaseColorFactorg 全白，**颜色完全由 gCOLOR_0g 提供**（顶点色 × 材质基色）。想要更多材质档位：扩展 gmaterials[]g 并把 gshiny: boolg 换成整数材质 id，同时改 g_bake_partsg 的分组键与 gemit_primitiveg 缓存 key 里的 gshinyg 字节。

---

## 7. gverify_glbg 的校验清单（改导出器后必须全绿）

所有检查都走 gGLBErrorg + g_requireg，**不是 assert**——gpython -Og 不会把门禁阉割成分空函数（gtests/test_glb.py:test_verification_survives_python_optimized_modeg 用 g-Og 子进程钉住这条）。

| # | 检查 | 实现位置 | 失败含义 |
|---|---|---|---|
| 1 | GLB 头：总长 ≥ 20、gmagic == b"glTF"g、gversion == 2g、gtotal == len(glb)g | g_read_glbg | 头部损坏 / 长度没算对 |
| 2 | 两个 chunk：chunk0 必须是 JSON 且不越界、JSON 可解析；chunk1 必须存在、是 BIN 且不越界 | g_read_glbg | chunk 顺序/长度错 |
| 3 | gbuffers[0].byteLength <= len(BIN)g（BIN 有补齐，所以是 g<=g） | gverify_glbg | 声明比实际大（漏数据） |
| 4 | 每个 gbufferView.byteOffset % 4 == 0g 且 goffset + byteLength <= len(BIN)g | gverify_glbg | 4 字节对齐被破坏 / 视图越界 |
| 5 | 每个 accessor：gbufferViewg 索引合法、gcomponentTypeg/gtypeg 已知、gbyteOffsetg 按 componentType 对齐、gcount*comp*ncompg 不越界 | gverify_glbg | accessor 越界（count/type 写错） |
| 6 | 节点名唯一；gchildreng 索引与 gscenes[*].nodesg 索引合法 | gverify_glbg（g_check_unique_namesg） | 动画绑错节点 / 场景引用坏 |
| 7 | 每个 POSITION accessor 存在且带 gming/gmaxg | gverify_glbg | 部分 loader 直接拒绝该 mesh |
| 8 | 每个 primitive 含 gNORMALg 与 gTEXCOORD_0g | gverify_glbg | 引擎着色/贴图管线崩（历史 P0-1） |
| 9 | 动画：gchannelsg 非空；channel 的 gnodeg 越界检查；gpath ∈ {translation,rotation,scale}g；同节点同 path 不重复；gsamplerg 索引合法；glen(animations) == expect_animsg | gverify_glbg | 违反 glTF 规范 / 动画丢失（历史 P0-3） |

调用点（两处，gexpect_animsg 必须是**非空 clip 数**）：

gggpython
n_anims = sum(1 for a in unit.animations.values() if a)     # main.py / build_ra2.py
verify_glb(glb, expect_anims=n_anims)
ggg

可选的外部复核（**不是运行依赖**，需要 node/npm）：gtools/validate_glb.mjsg 调 Khronos glTF-Validator 校验 ggenerated/glbg 与 ggenerated/legacy/glbg，实测 59 RA2 + 6 legacy = 65 个文件 errors=0 / warnings=0。它覆盖 gverify_glbg 不做的数值级校验，适合进 CI 之前跑一次。

### 仍未校验、需要人工留意

| 项 | 现状 | 建议 |
|---|---|---|
| gmin/maxg 数值正确性 | 只检查存在，不重算 | 用实际数据重算比对（+ 可选外部 validator） |
| 索引值是否 < 顶点数 | 只查字节范围，不逐值检查 | 可选：gmax(idx) < len(pos)g |
| sampler ginput.countg 与 goutput.countg 是否匹配 | 未检查 | 导出逻辑本身保证（同一 gtimesg 列表），但门禁没兜底 |
| NaN/Inf | 未检查 | 建模时避免 gscale=0g；giter_world_facesg 对零模长法线已回退 g(0,0,0)g |
| gaccessor.byteOffsetg 非 0 的取值 | 导出器恒写 0 | 若将来做顶点复用需补检查 |

---

## 8. 已知风险与改法

### 8.1 4 字节对齐（已修复，且是"保证"不再是"巧合"）

旧 gadd_viewg 不做对齐：若某 primitive 的索引数为奇数，glen(idx)*2 ≡ 2 (mod 4)g，下一个 float bufferView 的 offset 就不是 4 的倍数，违反"accessor offset 必须是 component size 的倍数"。现在 gadd_viewg 无条件补齐，gverify_glbg 也逐个校验。

当前 59 个 RA2 GLB 的索引数都是偶数，**补齐分支实际没有触发**，所以 **RA2 的 BIN chunk 与重构前基线逐字节一致（实测 59/59）**。JSON 有 10 个文件不同，逐类核对过，均不是几何/对齐问题：

- 5 个是 gWalk.durationg 由 g0.7000000000000001g 收敛为 g0.7g（ganim_extrasg 的 ground(...,3)g）；
- 其中 2 个（gra2_soviet_squidg / gra2_soviet_terror_droneg）同时有 groot.extrasg 的 gunitTypeg 修正（gbuildingg → gseag / gairg）；
- 另 5 个（gra2_allies_mcvg / gmirageg / gprism_tankg、gra2_soviet_tesla_tankg / gwar_minerg）是 gHull.deck_yg 基准面重算带来的节点 gtranslationg 浮点末位差（如 g0.94g vs g0.9400000000000001g）。

legacy 6 个 GLB 是重构后重新导出的（BIN 与重构前基线不同，基线里的 legacy 产物已过期），落在 ggenerated/legacy/glb/g。若某天 RA2 的索引数变奇数，产物字节会变（一次性重导出全量 + 重算 golden）。

### 8.2 顶点上限（gGLBErrorg）

g_require(len(out_p) < UINT16_MAX)g：触发时 gbuild_ra2g 用 glogging.exceptiong 打印 g[FAIL] <unit>g 与完整 traceback，该单位不会写出文件（gp.write_bytesg 在其后）。当前最大值：RA2 1,558（gra2_soviet_paratrooperg）、legacy 2,924（ggrizzly_tankg），离 65,535 很远。

若将来要突破：把索引改成 uint32（gstruct.pack("<{n}I")g + gcomponentType 5125g），gverify_glbg 的 gCOMPONENT_SIZEg 表已支持 5125。代价：索引体积翻倍。

### 8.3 跨零件误焊

weld key 含 uv 与颜色，所以"不同颜色"不会焊；但**同色、位置重合、法线接近**的两个零件顶点会被焊成一个，随后 auto-smooth 会把它们当成连续曲面平均法线。典型场景：把同一颜色的两个 box 面贴在一起（缝隙为 0）。**修法**：留 0.002–0.005 的缝，或换一个近似色（配色常量里常备 gA_BODY/A_DARK/A_ACCg 三档就是为这个）。

### 8.4 开壳/偏心多体的"朝外校准"误判

见 03 篇。判据中心是**顶点均值**（ggeom.centroidg），对开壳 mesh（gloft(arc=...)g）或质心偏离几何中心的组合体会失准。GLB 侧的后果是**法线反向 → 引擎里该面全黑或反光错**（双面材质看不出来，单面材质直接消失）。排查：grenderg 出图对照（渲染器走同一个 giter_world_facesg，若 sprite 也缺面就说明是几何问题而非导出问题）。

---

## 9. 一份实测产物的解剖（gra2_allies_grizzly.glbg，67,956 B）

ggg
nodes=22  meshes=22  primitives=40  accessors=90  bufferViews=90  animations=3
root.extras = {"unitType":"tracked","speed":3.2,"walkCycleDistance":1.26}
Idle: channels=3   duration=4    loop=true
Walk: channels=19  duration=0.7  loop=true  cycleDistance=1.26
Fire: channels=3   duration=0.3  loop=false
materials: matte(0.0/0.92) | shiny(0.55/0.28)
nodes: hull, wheel_l0..l6, wheel_r0..r6, wheel_idler_l, wheel_sprocket_l,
       wheel_idler_r, wheel_sprocket_r, turret, barrel, antenna
ggg

- 22 个节点 = g_bake_partsg 后仍保留的全部节点（几乎都可动：轮子/炮塔/炮管/天线都参与动画）。
- 40 个 primitive ≈ 每节点最多 2 个（matte + shiny）；轮子只有 2 个 primitive 且 accessor 共享。
- Walk 的 19 条 channel = 18 个轮子（grzg）+ ghullg（gtyg）。Idle 的 3 条 = ghullg(ty) + gbarrelg(rz) + gantennag(rz)。

对照 legacy 的 ggrizzly_tank.glbg（同一造型的写实版，**173,648 B**）：节点 22、primitive 43、顶点 2,924、三角面 1,988；gIdleg 3 条 channel（duration 4），gMoveg **20 条** = 19 条 rotation（18 个轮子 + gturretg）+ 1 条 translation（ghullg），duration 0.7。其中的 gturretg 通道值是恒 0（g[(0,0),(0.7,0)]g）—— 属遗留噪声，删掉能省 1 条 channel 与一小组 sampler。
