"""从 Unit 节点树构建顶点色 GLB（通用 mesh、多节点层级、多动画）。

材质：COLOR_0 顶点固有色（albedo，光照由引擎按 NORMAL 计算）+ 白色 baseColorFactor。
属性：POSITION / NORMAL（面法线）/ TEXCOORD_0（三平面投影）/ COLOR_0。
动画：每节点的 rx/ry/rz 合并为单条 quaternion rotation channel（glTF 同 path 不允许多 channel）。

校验统一走 GLBError + _require（不用 assert）：`python -O` 不会把门禁阉割成空函数。
"""
import hashlib
import json
import math
import struct

from . import geom, texture
from .model import _lerp_keys, anim_extras, euler_to_quat, mat_inv, node_globals, quantize

CHUNK_JSON = 0x4E4F534A
CHUNK_BIN = 0x004E4942

# glTF 规范魔法数（写名字比写数字可读）
TARGET_ARRAY_BUFFER = 34962
TARGET_ELEMENT_ARRAY_BUFFER = 34963
COMPONENT_FLOAT = 5126
COMPONENT_UNSIGNED_SHORT = 5123
MODE_TRIANGLES = 4
UINT16_MAX = 65535
COMPONENT_SIZE = {5120: 1, 5121: 1, 5122: 2, 5123: 2, 5125: 4, 5126: 4}
TYPE_COMPONENTS = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}

# 三平面 UV：1 单位（米）对应的 UV 平铺数
UV_SCALE = 0.5


class GLBError(ValueError):
    """GLB 构建/校验失败。"""


def _require(cond, msg):
    if not cond:
        raise GLBError(msg)


def _tri_uv(v, n):
    """三平面投影：按法线主导轴把顶点投到对应平面。"""
    ax, ay, az = abs(n[0]), abs(n[1]), abs(n[2])
    if ax >= ay and ax >= az:
        u, vv = v[2], v[1]
    elif ay >= az:
        u, vv = v[0], v[2]
    else:
        u, vv = v[0], v[1]
    return (u * UV_SCALE, vv * UV_SCALE)


def _build_geom(items, smooth_deg=30.0):
    """items=[(mesh, color, xf)] → weld + auto-smooth 后的 (pos, nrm, uv, col, idx)。

    - tri soup：逐面 fan 三角化、逐面 flat 法线（共享内核 geom.iter_faces 已做朝外校准）
    - UV：无贴图走原三平面 `_tri_uv`（字节与重构前一致）；有贴图走 texture.face_uvs
    - weld：(量化 pos, 量化 uv, 量化 color) 合并同顶点
    - auto-smooth：同顶点面法线按 smooth_deg 聚簇，簇内平均 → box 角锐利、球面平滑
    """
    soup_p, soup_uv, soup_c = [], [], []   # soup 顶点属性
    soup_w = []                            # 蒙皮权重（无蒙皮时全 None）
    tris = []                              # (i0, i1, i2) 指向 soup

    for mesh, color, xf in items:
        r, g, b = color
        cc = (r / 255.0, g / 255.0, b / 255.0)
        # P1：贴花模式需要该部件（世界坐标）的包围盒；三平面模式不需要
        bbox = None
        if mesh.texture is not None:
            if xf is not None:
                from .model import mat_apply
                bbox = texture.bbox_of([mat_apply(xf, v) for v in mesh.verts])
            else:
                bbox = texture.bbox_of(mesh.verts)
        valid_faces = [f for f in mesh.faces if len(f) >= 3]
        for face, (w, nrm, _fc, _area) in zip(valid_faces, geom.iter_faces(mesh, xf)):
            base = len(soup_p)
            if mesh.texture is None:
                uvs = None
            else:
                uvs = texture.face_uvs(w, nrm, bbox, mode=mesh.uv_mode,
                                       scale=mesh.uv_scale, wrap=mesh.uv_wrap)
            for i, v in enumerate(w):
                soup_p.append(v)
                soup_uv.append(_tri_uv(v, nrm) if uvs is None else uvs[i])
                soup_c.append(cc)
                soup_w.append(mesh.weights[face[i]] if mesh.weights is not None else None)
            for i in range(1, len(w) - 1):
                tris.append((base, base + i, base + i + 1))

    # ---- weld（量化键 + 邻格容差，消除浮点边界裂缝）----
    def q(v, s=1000.0):
        return tuple(math.floor(x * s + 0.5) for x in v)

    weld_id = {}
    wpos, wuv, wcol, wweights, wtris = [], [], [], [], []

    def _wkey(weights):
        if weights is None:
            return ()
        return tuple(sorted((k, round(v, 3)) for k, v in weights.items() if v > 0))

    def lookup(key):
        """精确命中或 ±1 邻格命中（键边界两侧的同点归并）。"""
        wi = weld_id.get(key)
        if wi is not None:
            return wi
        x, y, z = key[0], key[1], key[2]
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for dz in (-1, 0, 1):
                    wi = weld_id.get((x + dx, y + dy, z + dz) + key[3:])
                    if wi is not None:
                        weld_id[key] = wi
                        return wi
        return None

    for (i0, i1, i2) in tris:
        tri = []
        for i in (i0, i1, i2):
            key = (q(soup_p[i]) + q(soup_uv[i], 100.0) + q(soup_c[i], 255.0)
                   + (_wkey(soup_w[i]),))
            wi = lookup(key)
            if wi is None:
                wi = len(wpos)
                weld_id[key] = wi
                wpos.append(soup_p[i])
                wuv.append(soup_uv[i])
                wcol.append(soup_c[i])
                wweights.append(soup_w[i])
            tri.append(wi)
        wtris.append(tuple(tri))

    # ---- 逐面法线（weld 后）：存 (单位法线, 面积) 供面积加权平均 ----
    fnorm = []
    for (a, b, c) in wtris:
        pa, pb, pc = wpos[a], wpos[b], wpos[c]
        nx = (pb[1] - pa[1]) * (pc[2] - pa[2]) - (pb[2] - pa[2]) * (pc[1] - pa[1])
        ny = (pb[2] - pa[2]) * (pc[0] - pa[0]) - (pb[0] - pa[0]) * (pc[2] - pa[2])
        nz = (pb[0] - pa[0]) * (pc[1] - pa[1]) - (pb[1] - pa[1]) * (pc[0] - pa[0])
        ln = math.sqrt(nx * nx + ny * ny + nz * nz) or 1.0
        fnorm.append(((nx / ln, ny / ln, nz / ln), ln / 2))

    # ---- auto-smooth：每顶点按角度阈值聚簇法线 ----
    vfaces = [[] for _ in wpos]
    for fi, (a, b, c) in enumerate(wtris):
        for v in (a, b, c):
            vfaces[v].append(fi)
    cos_lim = math.cos(math.radians(smooth_deg))
    # (vert, face) -> cluster_id
    vf_cluster = {}
    for vi, flist in enumerate(vfaces):
        clusters = []          # [代表法线]
        for fi in flist:
            fn = fnorm[fi][0]
            for ci, rep in enumerate(clusters):
                if rep[0] * fn[0] + rep[1] * fn[1] + rep[2] * fn[2] >= cos_lim:
                    vf_cluster[(vi, fi)] = ci
                    break
            else:
                clusters.append(fn)
                vf_cluster[(vi, fi)] = len(clusters) - 1
    # 输出顶点：(vi, cluster) → 顶点 + 面积加权平均法线
    key_to_out = {}
    out_p, out_n, out_uv, out_c, out_w = [], [], [], [], []
    for vi, flist in enumerate(vfaces):
        ncl = 1 + max(vf_cluster[(vi, fi)] for fi in flist)
        for ci in range(ncl):
            faces = [fi for fi in flist if vf_cluster[(vi, fi)] == ci]
            if not faces:
                continue
            acc = [0.0, 0.0, 0.0]
            for fi in faces:
                fn, area = fnorm[fi]
                acc[0] += fn[0] * area
                acc[1] += fn[1] * area
                acc[2] += fn[2] * area
            ln = math.sqrt(acc[0] ** 2 + acc[1] ** 2 + acc[2] ** 2) or 1.0
            key_to_out[(vi, ci)] = len(out_p)
            out_p.append(wpos[vi])
            out_n.append((acc[0] / ln, acc[1] / ln, acc[2] / ln))
            out_uv.append(wuv[vi])
            out_c.append(wcol[vi])
            out_w.append(wweights[vi])
    out_idx = []
    for fi, (a, b, c) in enumerate(wtris):
        out_idx.extend((key_to_out[(a, vf_cluster[(a, fi)])],
                        key_to_out[(b, vf_cluster[(b, fi)])],
                        key_to_out[(c, vf_cluster[(c, fi)])]))
    _require(len(out_p) < UINT16_MAX,
             f"weld 后顶点 {len(out_p)} 超 uint16 上限（{UINT16_MAX}）")
    return out_p, out_n, out_uv, out_c, out_idx, out_w


def _bake_parts(unit):
    """静态零件烘焙：无动画节点的 parts 变换到最近可动祖先局部空间。

    返回 {target_node_name: [(mesh, color, shiny, xf)]}，xf=None 表示无需变换。
    节点层级保留（挂点用途），只是 mesh 归并，减少 drawcall。
    """
    from .model import mat_apply, mat_identity, mat_mul, mat_trs

    anim_nodes = set()
    for spec in unit.animations.values():
        anim_nodes.update(spec.keys())
    skinned_nodes = {n.name for n in unit.nodes()
                     if any(m.weights is not None for m, _c, _s in n.parts)}

    world = {}
    parent = {}

    def rec(node, pm):
        m = mat_mul(pm, mat_trs(node.pos, node.rot, node.scale))
        world[node.name] = m
        for c in node.children:
            parent[c.name] = node.name
            rec(c, m)

    rec(unit.root, mat_identity())

    def anim_anc(name):
        while name is not None:
            if name in anim_nodes:
                return name
            name = parent.get(name)
        return unit.root.name

    assigned = {}

    def rec2(node):
        for mesh, color, shiny in node.parts:
            if mesh.weights is not None:
                # P3：蒙皮网格必须留在自己的节点（身份变换），不能烘焙到祖先空间
                assigned.setdefault(node.name, []).append((mesh, color, shiny, None))
                continue
            target = anim_anc(node.name)
            if target in skinned_nodes:
                target = node.name        # 蒙皮节点不能被塞入非蒙皮零件（node.skin 是节点级）
            xf = None if target == node.name else mat_mul(mat_inv(world[target]), world[node.name])
            assigned.setdefault(target, []).append((mesh, color, shiny, xf))
        for c in node.children:
            rec2(c)

    rec2(unit.root)
    return assigned


def _check_unique_names(names, unit_name="?"):
    """节点名唯一性硬校验：重名会让动画 channel / find() / parent 映射静默错绑。"""
    seen = {}
    for name in names:
        seen[name] = seen.get(name, 0) + 1
    dupes = sorted(name for name, cnt in seen.items() if cnt > 1)
    _require(not dupes, f"{unit_name}: 节点名重复 {dupes[:5]}（动画会绑错节点）")


def _primitive_key(blobs, shiny, material, skin_key=None):
    """几何字节的摘要键：碰撞概率 2^-128，比把几十 KB 字节串直接当 dict key 省内存。"""
    h = hashlib.blake2b(digest_size=16)
    for blob in blobs:
        h.update(blob)
    if skin_key is not None:
        h.update(b"skin:" + skin_key.encode())
    return h.digest() + bytes([1 if shiny else 0]) + struct.pack("<H", material)


def build_glb(unit) -> bytes:
    nodes = unit.nodes()
    _check_unique_names([n.name for n in nodes], unit.name)
    index_of = {n.name: i for i, n in enumerate(nodes)}

    bin_data = bytearray()
    views, accessors, gl_nodes, gl_meshes = [], [], [], []

    def add_view(data, target=None):
        # glTF 要求 accessor 的 byteOffset（含 bufferView 偏移）按 componentType 对齐；
        # 这里统一 4 字节对齐，索引视图 (uint16 × 奇数) 也不会把后续 float 视图顶歪。
        pad = -len(bin_data) % 4
        if pad:
            bin_data.extend(b"\0" * pad)
        views.append({"buffer": 0, "byteOffset": len(bin_data), "byteLength": len(data),
                      **({"target": target} if target else {})})
        bin_data.extend(data)
        return len(views) - 1

    def add_accessor(view_i, count, ctype, atype, mn=None, mx=None):
        a = {"bufferView": view_i, "byteOffset": 0, "count": count,
             "componentType": ctype, "type": atype}
        if mn is not None:
            a["min"] = mn
        if mx is not None:
            a["max"] = mx
        accessors.append(a)
        return len(accessors) - 1

    # ---- P1：贴图与按 (shiny, texture, wrap) 派生的材质 ----
    # 无贴图单位完全不产生 images/samplers/textures/额外材质 → 旧产物字节不变。
    base_materials = [
        {   # 0：哑光（橡胶、涂装、织物）
            "name": "matte",
            "pbrMetallicRoughness": {
                "baseColorFactor": [1, 1, 1, 1],
                "metallicFactor": 0.0, "roughnessFactor": 0.92,
            },
        },
        {   # 1：金属/玻璃（高光部件）
            "name": "shiny",
            "pbrMetallicRoughness": {
                "baseColorFactor": [1, 1, 1, 1],
                "metallicFactor": 0.55, "roughnessFactor": 0.28,
            },
        },
    ]
    extra_materials = []
    gl_images, gl_samplers, gl_textures = [], [], []
    material_index = {}     # (texture, wrap, shiny) -> material index

    def material_for(shiny, tex_name, wrap):
        if tex_name is None:
            return 1 if shiny else 0
        key = (tex_name, wrap, shiny)
        if key in material_index:
            return material_index[key]
        t = texture.get(tex_name)
        img_view = add_view(t.png_bytes())
        gl_images.append({"bufferView": img_view, "mimeType": "image/png"})
        wrap_mode = 33071 if wrap == "clamp" else 10497     # CLAMP_TO_EDGE / REPEAT
        gl_samplers.append({"magFilter": 9729, "minFilter": 9987,
                            "wrapS": wrap_mode, "wrapT": wrap_mode})
        gl_textures.append({"sampler": len(gl_samplers) - 1,
                            "source": len(gl_images) - 1})
        extra_materials.append({
            "name": f"{tex_name}{'_shiny' if shiny else ''}",
            "pbrMetallicRoughness": {
                "baseColorFactor": [1, 1, 1, 1],
                "baseColorTexture": {"index": len(gl_textures) - 1},
                "metallicFactor": 0.55 if shiny else 0.0,
                "roughnessFactor": 0.28 if shiny else 0.92,
            },
        })
        idx = len(base_materials) + len(extra_materials) - 1
        material_index[key] = idx
        return idx

    # ---- P3：蒙皮（skins）----
    # 约定：蒙皮网格必须挂在单位根节点（身份 TRS），顶点在根局部空间；
    # inverseBindMatrices = inverse(骨骼绑定姿势世界矩阵)（列主序打包）。
    gl_skins = []
    skin_cache = {}
    node_skin = {}
    rest_globals = node_globals(unit.root)

    def _skin_for(joints):
        key = tuple(joints)
        if key in skin_cache:
            return skin_cache[key]
        for j in key:
            _require(j in index_of, f"{unit.name}: 蒙皮引用了不存在的骨骼节点 {j!r}")
        vals = []
        for j in key:
            m = mat_inv(rest_globals[j])
            for col in range(4):
                for row in range(4):
                    vals.append(quantize(m[row][col]))       # glTF MAT4 列主序
        view = add_view(struct.pack(f"<{len(vals)}f", *vals))   # IBM 视图不能标 ARRAY_BUFFER
        acc = add_accessor(view, len(key), COMPONENT_FLOAT, "MAT4")
        gl_skins.append({"joints": [index_of[j] for j in key],
                         "inverseBindMatrices": acc})
        skin_cache[key] = len(gl_skins) - 1
        return skin_cache[key]

    # ---- mesh：静态零件已烘焙到最近可动祖先；每 (节点, 材质) 一个 primitive；
    #      同几何（如轮子）primitive 共享 accessors ----
    baked = _bake_parts(unit)
    prim_cache = {}   # geometry hash -> primitive dict

    def emit_primitive(entries, node_name):
        """entries: [(mesh, color, shiny, xf)] → glTF primitive（accessor 级共享）。

        缓存键是全部属性字节的 blake2b 摘要 + 材质：同形不同色/UV/法线/贴图的几何不会错误共享。
        属性字节只 pack 一次，miss 时直接复用（旧实现 miss 分支又 pack 一遍）。
        """
        shiny = entries[0][2]
        tex_name = entries[0][0].texture
        wrap = entries[0][0].uv_wrap
        material = material_for(shiny, tex_name, wrap)
        skinned = [m for m, _c, _s, _xf in entries if m.weights is not None]
        _require(len(skinned) in (0, len(entries)),
                 f"{unit.name}/{node_name}: 同一 primitive 不能混合蒙皮/非蒙皮零件")
        joints = entries[0][0].joints
        if skinned:
            _require(all(m.joints == joints for m in skinned),
                     f"{unit.name}/{node_name}: 同一 primitive 的骨骼集合不一致")
            _require(joints, f"{unit.name}/{node_name}: 蒙皮网格缺少 joints")
        pos, nrm, uv, col, idx, out_w = _build_geom(
            [(m, c, xf) for m, c, _s, xf in entries])
        blobs = [
            struct.pack(f"<{len(pos) * 3}f", *[c for p in pos for c in p]),
            struct.pack(f"<{len(nrm) * 3}f", *[c for p in nrm for c in p]),
            struct.pack(f"<{len(uv) * 2}f", *[c for p in uv for c in p]),
            struct.pack(f"<{len(col) * 3}f", *[c for rgb in col for c in rgb]),
            struct.pack(f"<{len(idx)}H", *idx),
        ]
        j_rows = w_rows = None
        if skinned:
            j_index = {name: i for i, name in enumerate(joints)}
            j_rows, w_rows = [], []
            for weights in out_w:
                items = sorted(((j_index[k], w) for k, w in weights.items() if w > 0),
                               key=lambda t: (-t[1], t[0]))[:4]
                js, ws = [0, 0, 0, 0], [0.0, 0.0, 0.0, 0.0]
                for k, (ji, w) in enumerate(items):
                    js[k], ws[k] = ji, w
                _require(abs(sum(ws) - 1.0) < 1e-3,
                         f"{unit.name}/{node_name}: 顶点权重和 {sum(ws):.4f} != 1")
                j_rows.extend(js)
                w_rows.extend(ws)
            blobs.append(struct.pack(f"<{len(j_rows)}H", *j_rows))
            blobs.append(struct.pack(f"<{len(w_rows)}f", *w_rows))
        key = _primitive_key(blobs, shiny, material,
                             skin_key=repr(tuple(joints)) if skinned else None)
        if key in prim_cache:
            return prim_cache[key]
        pmin = [min(p[i] for p in pos) for i in range(3)]
        pmax = [max(p[i] for p in pos) for i in range(3)]
        v_pos = add_view(blobs[0], TARGET_ARRAY_BUFFER)
        v_nrm = add_view(blobs[1], TARGET_ARRAY_BUFFER)
        v_uv = add_view(blobs[2], TARGET_ARRAY_BUFFER)
        v_col = add_view(blobs[3], TARGET_ARRAY_BUFFER)
        v_idx = add_view(blobs[4], TARGET_ELEMENT_ARRAY_BUFFER)
        a_pos = add_accessor(v_pos, len(pos), COMPONENT_FLOAT, "VEC3", pmin, pmax)
        a_nrm = add_accessor(v_nrm, len(nrm), COMPONENT_FLOAT, "VEC3")
        a_uv = add_accessor(v_uv, len(uv), COMPONENT_FLOAT, "VEC2")
        a_col = add_accessor(v_col, len(col), COMPONENT_FLOAT, "VEC3")
        a_idx = add_accessor(v_idx, len(idx), COMPONENT_UNSIGNED_SHORT, "SCALAR")
        attrs = {"POSITION": a_pos, "NORMAL": a_nrm,
                 "TEXCOORD_0": a_uv, "COLOR_0": a_col}
        if skinned:
            v_j = add_view(blobs[5], TARGET_ARRAY_BUFFER)
            v_w = add_view(blobs[6], TARGET_ARRAY_BUFFER)
            attrs["JOINTS_0"] = add_accessor(v_j, len(pos), COMPONENT_UNSIGNED_SHORT, "VEC4")
            attrs["WEIGHTS_0"] = add_accessor(v_w, len(pos), COMPONENT_FLOAT, "VEC4")
            node_skin[node_name] = _skin_for(joints)
        prim = {
            "attributes": attrs,
            "indices": a_idx, "material": material, "mode": MODE_TRIANGLES,
        }
        prim_cache[key] = prim
        return prim

    node_prims = {}    # node name -> [primitive, ...]（每材质一个）
    for n in nodes:
        entries = baked.get(n.name, [])
        if not entries:
            continue
        prims = []
        groups = []     # [(shiny, texture, wrap)] 决定 primitive 顺序与材质
        for shiny in (False, True):
            keys = []
            for e in entries:
                if e[2] != shiny:
                    continue
                k = (e[0].texture, e[0].uv_wrap)
                if k not in keys:
                    keys.append(k)
            for k in keys:
                groups.append((shiny, k[0], k[1]))
        for shiny, tex_name, wrap in groups:
            grp = [e for e in entries
                   if e[2] == shiny and e[0].texture == tex_name and e[0].uv_wrap == wrap]
            if grp:
                prims.append(emit_primitive(grp, n.name))
        if prims:
            node_prims[n.name] = prims
        if n.name in node_skin:
            # glTF 规定蒙皮网格节点的 transform 被忽略；这里强制身份 TRS，避免语义歧义
            _require(list(n.pos) == [0.0, 0.0, 0.0] and list(n.rot) == [0.0, 0.0, 0.0]
                     and list(n.scale) == [1.0, 1.0, 1.0],
                     f"{unit.name}/{n.name}: 蒙皮网格必须挂在身份 TRS 节点（pos/rot/scale 全默认）")

    # 节点：mesh 只挂到有几何的节点；空节点（挂点）保留层级
    for n in nodes:
        gn = {
            "name": n.name,
            "translation": [quantize(v) for v in n.pos],
            "rotation": euler_to_quat(n.rot),
            "scale": [quantize(v) for v in n.scale],
        }
        kids = [index_of[c.name] for c in n.children]
        if kids:
            gn["children"] = kids
        prims = node_prims.get(n.name)
        if prims:
            gl_meshes.append({"name": n.name, "primitives": prims})
            gn["mesh"] = len(gl_meshes) - 1
        if n.name in node_skin:
            gn["skin"] = node_skin[n.name]
        gl_nodes.append(gn)

    # 动画：同节点同 path 只允许一条 channel；rx/ry/rz 合并为单条 quaternion rotation；
    # 空 spec（如建筑 Walk={}）不导出 clip——空 channels/samplers 会触发部分 loader 告警
    gl_anims = []
    for anim_name, spec in unit.animations.items():
        if not spec:
            continue
        channels, samplers = [], []
        for node_name, props in spec.items():
            _require(node_name in index_of,
                     f"{unit.name}: 动画 {anim_name} 引用了不存在的节点 {node_name!r}")
            node = nodes[index_of[node_name]]
            rot_props = {p: keys for p, keys in props.items() if p in ("rx", "ry", "rz")}
            loc_props = {p: keys for p, keys in props.items() if p in ("tx", "ty", "tz")}
            scl_props = {p: keys for p, keys in props.items()
                         if p in ("s", "sx", "sy", "sz")}

            def _pack(vals, ctype, atype, count):
                vals = [quantize(v) for v in vals]
                v_out = add_view(struct.pack(f"<{len(vals)}f", *vals))
                return add_accessor(v_out, count, ctype, atype)

            def _pack_times(times):
                times = [quantize(t) for t in times]
                v_time = add_view(struct.pack(f"<{len(times)}f", *times))
                return add_accessor(v_time, len(times), COMPONENT_FLOAT, "SCALAR",
                                    [times[0]], [times[-1]])

            # --- rotation：合成 euler → 单条 quat channel ---
            if rot_props:
                times = sorted({t for keys in rot_props.values() for t, _ in keys})

                def _axis_val(axis, t, base):
                    keys = rot_props.get(axis)
                    return _lerp_keys(keys, t) if keys else base
                quats = []
                for t in times:
                    e = (_axis_val("rx", t, node.rot[0]),
                         _axis_val("ry", t, node.rot[1]),
                         _axis_val("rz", t, node.rot[2]))
                    quats.extend(euler_to_quat(e))
                a_out = _pack(quats, COMPONENT_FLOAT, "VEC4", len(times))
                samplers.append({"input": _pack_times(times), "output": a_out,
                                 "interpolation": "LINEAR"})
                channels.append({"sampler": len(samplers) - 1,
                                 "target": {"node": index_of[node_name], "path": "rotation"}})

            # --- translation：三轴并集 → 单条 channel ---
            if loc_props:
                times = sorted({t for keys in loc_props.values() for t, _ in keys})

                def _axis_val(axis, t, base):
                    keys = loc_props.get(axis)
                    return _lerp_keys(keys, t) if keys else base
                flat = []
                for t in times:
                    flat.extend((_axis_val("tx", t, node.pos[0]),
                                 _axis_val("ty", t, node.pos[1]),
                                 _axis_val("tz", t, node.pos[2])))
                a_out = _pack(flat, COMPONENT_FLOAT, "VEC3", len(times))
                samplers.append({"input": _pack_times(times), "output": a_out,
                                 "interpolation": "LINEAR"})
                channels.append({"sampler": len(samplers) - 1,
                                 "target": {"node": index_of[node_name], "path": "translation"}})

            # --- scale：s/sx/sy/sz 合并 → 单条 channel ---
            if scl_props:
                times = sorted({t for keys in scl_props.values() for t, _ in keys})

                def _axis_val(axis, t, base):
                    keys = scl_props.get(axis)
                    return _lerp_keys(keys, t) if keys else base
                flat = []
                for t in times:
                    if "s" in scl_props:
                        v = _lerp_keys(scl_props["s"], t)
                        flat.extend((v, v, v))
                    else:
                        flat.extend((_axis_val("sx", t, node.scale[0]),
                                     _axis_val("sy", t, node.scale[1]),
                                     _axis_val("sz", t, node.scale[2])))
                a_out = _pack(flat, COMPONENT_FLOAT, "VEC3", len(times))
                samplers.append({"input": _pack_times(times), "output": a_out,
                                 "interpolation": "LINEAR"})
                channels.append({"sampler": len(samplers) - 1,
                                 "target": {"node": index_of[node_name], "path": "scale"}})

        gl_anims.append({
            "name": anim_name,
            "channels": channels,
            "samplers": samplers,
            # loop 集合由 unit.loop_anims 决定（RA2 默认 LOOP_ANIM_NAMES，legacy 自带）；
            # 与 main._meta_of 走同一个 anim_extras，两条产物逐字段一致。
            "extras": anim_extras(unit, anim_name, spec),
        })

    root = {
        "asset": {"version": "2.0", "generator": f"proc-units v2 ({unit.name})"},
        "extras": unit.meta or {},
        "scene": 0,
        "scenes": [{"name": "Scene", "nodes": [0]}],
        "nodes": gl_nodes,
        "meshes": gl_meshes,
        "materials": base_materials + extra_materials,
        "buffers": [{"name": "data", "byteLength": len(bin_data)}],
        "bufferViews": views,
        "accessors": accessors,
        "animations": gl_anims,
    }
    # 只有真正用到贴图的单位才写这三组数组：无贴图产物的 JSON 与重构前完全一致
    if gl_images:
        root["images"] = gl_images
        root["samplers"] = gl_samplers
        root["textures"] = gl_textures
    if gl_skins:
        root["skins"] = gl_skins

    json_bytes = json.dumps(root, separators=(",", ":")).encode()
    json_bytes += b" " * (-len(json_bytes) % 4)
    bin_bytes = bytes(bin_data) + b"\0" * (-len(bin_data) % 4)
    total = 12 + 8 + len(json_bytes) + 8 + len(bin_bytes)
    return (b"glTF" + struct.pack("<II", 2, total)
            + struct.pack("<II", len(json_bytes), CHUNK_JSON) + json_bytes
            + struct.pack("<II", len(bin_bytes), CHUNK_BIN) + bin_bytes)


def _read_glb(glb: bytes):
    """拆 GLB 容器并做结构校验，返回 (root_json, bin_chunk)。"""
    _require(len(glb) >= 20, f"GLB 太短（{len(glb)} 字节）")
    magic, version, total = struct.unpack("<4sII", glb[:12])
    _require(magic == b"glTF", f"GLB 头非法：magic={magic!r}")
    _require(version == 2, f"GLB 版本 {version} != 2")
    _require(total == len(glb), f"GLB 头长度 {total} != 实际 {len(glb)}")
    jlen, jtype = struct.unpack("<II", glb[12:20])
    _require(jtype == CHUNK_JSON, f"首个 chunk 不是 JSON（{jtype:#x}）")
    _require(20 + jlen <= len(glb), "JSON chunk 越界")
    try:
        root = json.loads(glb[20:20 + jlen])
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        raise GLBError(f"JSON chunk 解析失败：{e}") from e
    off = 20 + jlen
    _require(off + 8 <= len(glb), "缺 BIN chunk 头")
    blen, btype = struct.unpack("<II", glb[off:off + 8])
    _require(btype == CHUNK_BIN, f"第二个 chunk 不是 BIN（{btype:#x}）")
    _require(off + 8 + blen <= len(glb), "BIN chunk 越界")
    return root, glb[off + 8:off + 8 + blen]


def verify_glb(glb: bytes, expect_anims: int = 1) -> None:
    """GLB 门禁：结构、访问器边界、对齐、命名唯一、动画 channel 合法性。

    失败一律 raise GLBError（不是 assert）——`python -O` 不能把门禁阉割掉。
    """
    root, bin_chunk = _read_glb(glb)

    _require(root.get("buffers"), "缺 buffers")
    _require(root["buffers"][0]["byteLength"] <= len(bin_chunk),
             "buffer byteLength 超出 BIN chunk")

    for i, bv in enumerate(root.get("bufferViews", [])):
        _require(bv["byteOffset"] % 4 == 0, f"bufferView[{i}] 未 4 字节对齐")
        _require(bv["byteOffset"] + bv["byteLength"] <= len(bin_chunk),
                 f"bufferView[{i}] 越界")

    for i, a in enumerate(root.get("accessors", [])):
        _require(a["bufferView"] < len(root["bufferViews"]), f"accessor[{i}] bufferView 越界")
        bv = root["bufferViews"][a["bufferView"]]
        _require(a["componentType"] in COMPONENT_SIZE, f"accessor[{i}] 未知 componentType")
        _require(a["type"] in TYPE_COMPONENTS, f"accessor[{i}] 未知 type")
        comp = COMPONENT_SIZE[a["componentType"]]
        ncomp = TYPE_COMPONENTS[a["type"]]
        _require((bv["byteOffset"] + a.get("byteOffset", 0)) % comp == 0,
                 f"accessor[{i}] 未按 componentType 对齐")
        _require(a.get("byteOffset", 0) + a["count"] * comp * ncomp <= bv["byteLength"],
                 f"accessor[{i}] 越界")

    nodes = root.get("nodes", [])
    _check_unique_names([n.get("name", "") for n in nodes], "GLB")
    for i, n in enumerate(nodes):
        for c in n.get("children", []):
            _require(0 <= c < len(nodes), f"node[{i}] 的 child {c} 越界")
    for si, scene in enumerate(root.get("scenes", [])):
        for ni in scene.get("nodes", []):
            _require(0 <= ni < len(nodes), f"scene[{si}] 引用越界节点 {ni}")

    pos_acc = {p["attributes"]["POSITION"] for m in root.get("meshes", [])
               for p in m["primitives"]}
    for i in pos_acc:
        _require(i < len(root["accessors"]), f"POSITION accessor {i} 越界")
        a = root["accessors"][i]
        _require("min" in a and "max" in a, f"POSITION accessor {i} 缺少 min/max")
    # NORMAL / TEXCOORD_0 必须导出（引擎着色与贴图依赖）
    for m in root.get("meshes", []):
        for p in m["primitives"]:
            attrs = p["attributes"]
            _require("NORMAL" in attrs, f"primitive 缺 NORMAL（{m.get('name')}）")
            _require("TEXCOORD_0" in attrs, f"primitive 缺 TEXCOORD_0（{m.get('name')}）")

    # P1：贴图链路校验（images → samplers/textures → material.baseColorTexture → primitive）
    images = root.get("images", [])
    for i, img in enumerate(images):
        _require("bufferView" in img and img["bufferView"] < len(root["bufferViews"]),
                 f"image[{i}] bufferView 越界")
        bv = root["bufferViews"][img["bufferView"]]
        _require(bv["byteOffset"] + bv["byteLength"] <= len(bin_chunk),
                 f"image[{i}] 数据越界")
        _require(img.get("mimeType") in (None, "image/png", "image/jpeg"),
                 f"image[{i}] mimeType 非法：{img.get('mimeType')}")
    textures = root.get("textures", [])
    for i, tex in enumerate(textures):
        _require(0 <= tex.get("source", -1) < len(images), f"texture[{i}] source 越界")
        if "sampler" in tex:
            _require(0 <= tex["sampler"] < len(root.get("samplers", [])),
                     f"texture[{i}] sampler 越界")
    for i, mat in enumerate(root.get("materials", [])):
        bct = mat.get("pbrMetallicRoughness", {}).get("baseColorTexture")
        if bct is not None:
            _require(0 <= bct.get("index", -1) < len(textures),
                     f"material[{i}] baseColorTexture 越界")
    meshes = root.get("meshes", [])
    for m in meshes:
        for p in m["primitives"]:
            _require(0 <= p.get("material", 0) < len(root.get("materials", [])),
                     f"primitive 材质越界（{m.get('name')}）")

    # P3：蒙皮链路校验（skin.joints/IBM → node.skin → JOINTS_0/WEIGHTS_0 → 权重和）
    skins = root.get("skins", [])
    for si, sk in enumerate(skins):
        joints = sk.get("joints") or []
        _require(bool(joints), f"skin[{si}] joints 为空")
        for j in joints:
            _require(0 <= j < len(nodes), f"skin[{si}] joint {j} 越界")
        _require("inverseBindMatrices" in sk, f"skin[{si}] 缺 inverseBindMatrices")
        ibm = root["accessors"][sk["inverseBindMatrices"]]
        _require(ibm["type"] == "MAT4" and ibm["count"] == len(joints),
                 f"skin[{si}] inverseBindMatrices 数量/类型不对")
        if "skeleton" in sk:
            _require(sk["skeleton"] in joints, f"skin[{si}] skeleton 必须是 joint 之一")
    for ni, n in enumerate(nodes):
        if "skin" not in n:
            continue
        _require(0 <= n["skin"] < len(skins), f"node[{ni}] skin 索引越界")
        _require("mesh" in n, f"node[{ni}] 有 skin 但没有 mesh")
        _require(n.get("translation", [0, 0, 0]) == [0, 0, 0]
                 and n.get("rotation", [0, 0, 0, 1]) == [0, 0, 0, 1]
                 and n.get("scale", [1, 1, 1]) == [1, 1, 1],
                 f"node[{ni}] 蒙皮网格必须是身份 TRS（glTF 会忽略其 transform）")

    def _acc_floats(ai):
        a = root["accessors"][ai]
        bv = root["bufferViews"][a["bufferView"]]
        start = bv["byteOffset"] + a.get("byteOffset", 0)
        count = a["count"] * TYPE_COMPONENTS[a["type"]]
        return struct.unpack_from(f"<{count}f", bin_chunk, start)

    for m in meshes:
        for p in m["primitives"]:
            attrs = p["attributes"]
            has_j, has_w = "JOINTS_0" in attrs, "WEIGHTS_0" in attrs
            _require(has_j == has_w, f"primitive 的 JOINTS_0/WEIGHTS_0 必须成对（{m.get('name')}）")
            if not has_j:
                continue
            n_pos = root["accessors"][attrs["POSITION"]]["count"]
            for name in ("JOINTS_0", "WEIGHTS_0"):
                acc = root["accessors"][attrs[name]]
                _require(acc["type"] == "VEC4" and acc["count"] == n_pos,
                         f"primitive {name} 必须 VEC4 且与 POSITION 同数（{m.get('name')}）")
            w = _acc_floats(attrs["WEIGHTS_0"])
            _require(all(0.0 <= v <= 1.0001 for v in w),
                     f"primitive 权重超出 [0,1]（{m.get('name')}）")
            for i in range(0, len(w), 4):
                _require(abs(sum(w[i:i + 4]) - 1.0) < 2e-3,
                         f"primitive 顶点权重和 != 1（{m.get('name')}）")

    anims = root.get("animations", [])
    for a in anims:
        _require(a.get("channels"), f"动画 {a.get('name')} 空 channels")
        seen = set()
        for c in a["channels"]:
            tgt = c["target"]
            _require(0 <= tgt["node"] < len(nodes),
                     f"动画 {a.get('name')} 的 channel 指向越界节点 {tgt['node']}")
            _require(tgt["path"] in ("translation", "rotation", "scale"),
                     f"动画 {a.get('name')} 的 path 非法：{tgt['path']}")
            key = (tgt["node"], tgt["path"])
            _require(key not in seen,
                     f"动画 {a.get('name')} 同节点同 path 重复 channel：{key}")
            seen.add(key)
            _require(0 <= c["sampler"] < len(a["samplers"]),
                     f"动画 {a.get('name')} 的 channel sampler 越界")
    _require(len(anims) == expect_anims,
             f"动画数 {len(anims)} != 期望 {expect_anims}")

