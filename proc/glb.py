"""从 Unit 节点树构建顶点色 GLB（通用 mesh、多节点层级、多动画）。

材质：COLOR_0 顶点固有色（albedo，光照由引擎按 NORMAL 计算）+ 白色 baseColorFactor。
属性：POSITION / NORMAL（面法线）/ TEXCOORD_0（三平面投影）/ COLOR_0。
动画：每节点的 rx/ry/rz 合并为单条 quaternion rotation channel（glTF 同 path 不允许多 channel）。
"""
import json
import math
import struct

from .model import _lerp_keys, anim_duration, euler_to_quat

CHUNK_JSON = 0x4E4F534A
CHUNK_BIN = 0x004E4942

# 三平面 UV：1 单位（米）对应的 UV 平铺数
UV_SCALE = 0.5


def _face_normal(w):
    """Newell 法求面法线（未归一化），w 为面顶点列表。"""
    nx = ny = nz = 0.0
    for i in range(len(w)):
        p, q = w[i], w[(i + 1) % len(w)]
        nx += (p[1] - q[1]) * (p[2] + q[2])
        ny += (p[2] - q[2]) * (p[0] + q[0])
        nz += (p[0] - q[0]) * (p[1] + q[1])
    return nx, ny, nz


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


def _mat_inv(m):
    """4x4 逆（高斯-约当）。用于把零件从节点局部变换到祖先局部。"""
    n = 4
    a = [row[:] + [1.0 if i == j else 0.0 for j in range(n)] for i, row in enumerate(m)]
    for col in range(n):
        piv = max(range(col, n), key=lambda r: abs(a[r][col]))
        if abs(a[piv][col]) < 1e-12:
            raise ValueError("矩阵奇异")
        a[col], a[piv] = a[piv], a[col]
        d = a[col][col]
        a[col] = [v / d for v in a[col]]
        for r in range(n):
            if r != col and a[r][col]:
                f = a[r][col]
                a[r] = [rv - f * cv for rv, cv in zip(a[r], a[col])]
    return [row[n:] for row in a]


def _build_geom(items, smooth_deg=30.0):
    """items=[(mesh, color, xf)] → weld + auto-smooth 后的 (pos, nrm, uv, col, idx)。

    - tri soup：逐面 fan 三角化、逐面 flat 法线（Newell + 朝外校准）
    - weld：(量化 pos, 量化 uv, 量化 color) 合并同顶点
    - auto-smooth：同顶点面法线按 smooth_deg 聚簇，簇内平均 → box 角锐利、球面平滑
    """
    from .model import mat_apply

    soup_p, soup_uv, soup_c = [], [], []   # soup 顶点属性
    tris = []                              # (i0, i1, i2) 指向 soup

    for mesh, color, xf in items:
        center = tuple(sum(v[k] for v in mesh.verts) / len(mesh.verts) for k in range(3))
        if xf is not None:
            verts = [mat_apply(xf, v) for v in mesh.verts]
            center = mat_apply(xf, center)
        else:
            verts = mesh.verts
        r, g, b = color
        cc = (r / 255.0, g / 255.0, b / 255.0)
        for face in mesh.faces:
            w = [verts[i] for i in face]
            if len(w) < 3:
                continue
            nx, ny, nz = _face_normal(w)
            fc = tuple(sum(v[k] for v in w) / len(w) for k in range(3))
            outward = tuple(fc[k] - center[k] for k in range(3))
            if nx * outward[0] + ny * outward[1] + nz * outward[2] < 0:
                nx, ny, nz = -nx, -ny, -nz
            ln = math.sqrt(nx * nx + ny * ny + nz * nz) or 1.0
            nrm = (nx / ln, ny / ln, nz / ln)
            base = len(soup_p)
            for v in w:
                soup_p.append(v)
                soup_uv.append(_tri_uv(v, nrm))
                soup_c.append(cc)
            for i in range(1, len(w) - 1):
                tris.append((base, base + i, base + i + 1))

    # ---- weld（量化键 + 邻格容差，消除浮点边界裂缝）----
    def q(v, s=1000.0):
        return tuple(math.floor(x * s + 0.5) for x in v)

    weld_id = {}
    wpos, wuv, wcol, wtris = [], [], [], []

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
            key = q(soup_p[i]) + q(soup_uv[i], 100.0) + q(soup_c[i], 255.0)
            wi = lookup(key)
            if wi is None:
                wi = len(wpos)
                weld_id[key] = wi
                wpos.append(soup_p[i])
                wuv.append(soup_uv[i])
                wcol.append(soup_c[i])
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
    out_p, out_n, out_uv, out_c = [], [], [], []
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
    out_idx = []
    for fi, (a, b, c) in enumerate(wtris):
        out_idx.extend((key_to_out[(a, vf_cluster[(a, fi)])],
                        key_to_out[(b, vf_cluster[(b, fi)])],
                        key_to_out[(c, vf_cluster[(c, fi)])]))
    assert len(out_p) < 65535, f"weld 后顶点 {len(out_p)} 超 uint16 上限"
    return out_p, out_n, out_uv, out_c, out_idx


def _bake_parts(unit):
    """静态零件烘焙：无动画节点的 parts 变换到最近可动祖先局部空间。

    返回 {target_node_name: [(mesh, color, shiny, xf)]}，xf=None 表示无需变换。
    节点层级保留（挂点用途），只是 mesh 归并，减少 drawcall。
    """
    from .model import mat_apply, mat_identity, mat_mul, mat_trs

    anim_nodes = set()
    for spec in unit.animations.values():
        anim_nodes.update(spec.keys())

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
        target = anim_anc(node.name)
        if target == node.name:
            xf = None
        else:
            xf = mat_mul(_mat_inv(world[target]), world[node.name])
        for mesh, color, shiny in node.parts:
            assigned.setdefault(target, []).append((mesh, color, shiny, xf))
        for c in node.children:
            rec2(c)

    rec2(unit.root)
    return assigned


def build_glb(unit) -> bytes:
    nodes = unit.nodes()
    index_of = {n.name: i for i, n in enumerate(nodes)}

    bin_data = bytearray()
    views, accessors, gl_nodes, gl_meshes = [], [], [], []

    def add_view(data, target=None):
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

    # ---- mesh：静态零件已烘焙到最近可动祖先；每 (节点, 材质) 一个 primitive；
    #      同几何（如轮子）primitive 共享 accessors ----
    baked = _bake_parts(unit)
    prim_cache = {}   # geometry hash -> primitive dict

    def emit_primitive(entries):
        """entries: [(mesh, color, shiny, xf)] → glTF primitive（accessor 级共享）。

        缓存键含全部属性字节：同形不同色/UV/法线的几何不会错误共享。
        """
        pos, nrm, uv, col, idx = _build_geom([(m, c, xf) for m, c, _s, xf in entries])
        pmin = [min(p[i] for p in pos) for i in range(3)]
        pmax = [max(p[i] for p in pos) for i in range(3)]
        key = (struct.pack(f"<{len(pos) * 3}f", *[c for p in pos for c in p]),
               struct.pack(f"<{len(nrm) * 3}f", *[c for p in nrm for c in p]),
               struct.pack(f"<{len(uv) * 2}f", *[c for p in uv for c in p]),
               struct.pack(f"<{len(col) * 3}f", *[c for rgb in col for c in rgb]),
               struct.pack(f"<{len(idx)}H", *idx),
               entries[0][2])
        if key in prim_cache:
            return prim_cache[key]
        v_pos = add_view(struct.pack(f"<{len(pos) * 3}f", *[c for p in pos for c in p]), 34962)
        v_nrm = add_view(struct.pack(f"<{len(nrm) * 3}f", *[c for p in nrm for c in p]), 34962)
        v_uv = add_view(struct.pack(f"<{len(uv) * 2}f", *[c for p in uv for c in p]), 34962)
        v_col = add_view(struct.pack(f"<{len(col) * 3}f", *[c for rgb in col for c in rgb]), 34962)
        v_idx = add_view(struct.pack(f"<{len(idx)}H", *idx), 34963)
        a_pos = add_accessor(v_pos, len(pos), 5126, "VEC3", pmin, pmax)
        a_nrm = add_accessor(v_nrm, len(nrm), 5126, "VEC3")
        a_uv = add_accessor(v_uv, len(uv), 5126, "VEC2")
        a_col = add_accessor(v_col, len(col), 5126, "VEC3")
        a_idx = add_accessor(v_idx, len(idx), 5123, "SCALAR")
        prim = {
            "attributes": {"POSITION": a_pos, "NORMAL": a_nrm,
                           "TEXCOORD_0": a_uv, "COLOR_0": a_col},
            "indices": a_idx, "material": 1 if entries[0][2] else 0, "mode": 4,
        }
        prim_cache[key] = prim
        return prim

    node_prims = {}    # node name -> [primitive, ...]（每材质一个）
    for n in nodes:
        entries = baked.get(n.name, [])
        if not entries:
            continue
        prims = []
        for shiny in (False, True):
            grp = [e for e in entries if e[2] == shiny]
            if grp:
                prims.append(emit_primitive(grp))
        if prims:
            node_prims[n.name] = prims

    # 节点：mesh 只挂到有几何的节点；空节点（挂点）保留层级
    for n in nodes:
        gn = {
            "name": n.name,
            "translation": n.pos,
            "rotation": euler_to_quat(n.rot),
            "scale": n.scale,
        }
        kids = [index_of[c.name] for c in n.children]
        if kids:
            gn["children"] = kids
        prims = node_prims.get(n.name)
        if prims:
            gl_meshes.append({"name": n.name, "primitives": prims})
            gn["mesh"] = len(gl_meshes) - 1
        gl_nodes.append(gn)

    # 动画：同节点同 path 只允许一条 channel；rx/ry/rz 合并为单条 quaternion rotation；
    # 空 spec（如建筑 Walk={}）不导出 clip——空 channels/samplers 会触发部分 loader 告警
    gl_anims = []
    for anim_name, spec in unit.animations.items():
        if not spec:
            continue
        channels, samplers = [], []
        for node_name, props in spec.items():
            node = unit.find(node_name)
            rot_props = {p: keys for p, keys in props.items() if p in ("rx", "ry", "rz")}
            loc_props = {p: keys for p, keys in props.items() if p in ("tx", "ty", "tz")}
            scl_props = {p: keys for p, keys in props.items()
                         if p in ("s", "sx", "sy", "sz")}

            def _pack(vals, ctype, atype, count):
                v_out = add_view(struct.pack(f"<{len(vals)}f", *vals))
                return add_accessor(v_out, count, ctype, atype)

            def _pack_times(times):
                v_time = add_view(struct.pack(f"<{len(times)}f", *times))
                return add_accessor(v_time, len(times), 5126, "SCALAR",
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
                a_out = _pack(quats, 5126, "VEC4", len(times))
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
                a_out = _pack(flat, 5126, "VEC3", len(times))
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
                a_out = _pack(flat, 5126, "VEC3", len(times))
                samplers.append({"input": _pack_times(times), "output": a_out,
                                 "interpolation": "LINEAR"})
                channels.append({"sampler": len(samplers) - 1,
                                 "target": {"node": index_of[node_name], "path": "scale"}})

        extras = {"duration": anim_duration(spec),
                  "loop": anim_name in ("Idle", "Walk", "Move")}
        cd = (unit.meta or {}).get("walkCycleDistance")
        if anim_name == "Walk" and cd:
            extras["cycleDistance"] = cd
        gl_anims.append({
            "name": anim_name,
            "channels": channels,
            "samplers": samplers,
            "extras": extras,
        })

    root = {
        "asset": {"version": "2.0", "generator": f"proc-units v2 ({unit.name})"},
        "extras": unit.meta or {},
        "scene": 0,
        "scenes": [{"name": "Scene", "nodes": [0]}],
        "nodes": gl_nodes,
        "meshes": gl_meshes,
        "materials": [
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
        ],
        "buffers": [{"name": "data", "byteLength": len(bin_data)}],
        "bufferViews": views,
        "accessors": accessors,
        "animations": gl_anims,
    }

    json_bytes = json.dumps(root, separators=(",", ":")).encode()
    json_bytes += b" " * (-len(json_bytes) % 4)
    bin_bytes = bytes(bin_data) + b"\0" * (-len(bin_data) % 4)
    total = 12 + 8 + len(json_bytes) + 8 + len(bin_bytes)
    return (b"glTF" + struct.pack("<II", 2, total)
            + struct.pack("<II", len(json_bytes), CHUNK_JSON) + json_bytes
            + struct.pack("<II", len(bin_bytes), CHUNK_BIN) + bin_bytes)


def verify_glb(glb: bytes, expect_anims=1) -> None:
    magic, version, total = struct.unpack("<4sII", glb[:12])
    assert magic == b"glTF" and version == 2 and total == len(glb), "GLB 头非法"
    jlen, jtype = struct.unpack("<II", glb[12:20])
    assert jtype == CHUNK_JSON
    root = json.loads(glb[20:20 + jlen])
    off = 20 + jlen
    blen, btype = struct.unpack("<II", glb[off:off + 8])
    assert btype == CHUNK_BIN
    bin_chunk = glb[off + 8:off + 8 + blen]
    assert root["buffers"][0]["byteLength"] <= len(bin_chunk)
    for bv in root["bufferViews"]:
        assert bv["byteOffset"] + bv["byteLength"] <= len(bin_chunk), "bufferView 越界"
    for a in root["accessors"]:
        bv = root["bufferViews"][a["bufferView"]]
        comp = {5120: 1, 5121: 1, 5122: 2, 5123: 2, 5125: 4, 5126: 4}[a["componentType"]]
        ncomp = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}[a["type"]]
        assert a["byteOffset"] + a["count"] * comp * ncomp <= bv["byteLength"], "accessor 越界"
    pos_acc = {p["attributes"]["POSITION"] for m in root["meshes"] for p in m["primitives"]}
    for i in pos_acc:
        a = root["accessors"][i]
        assert "min" in a and "max" in a, "POSITION accessor 缺少 min/max"
    # P0-1：必须导出 NORMAL / TEXCOORD_0（引擎着色与贴图依赖）
    for m in root["meshes"]:
        for p in m["primitives"]:
            attrs = p["attributes"]
            assert "NORMAL" in attrs, f"primitive 缺 NORMAL（{m.get('name')}）"
            assert "TEXCOORD_0" in attrs, f"primitive 缺 TEXCOORD_0（{m.get('name')}）"
    # P0-3：同节点同 path 不允许多条 channel（glTF 规范）
    for a in root["animations"]:
        seen = set()
        for c in a["channels"]:
            key = (c["target"]["node"], c["target"]["path"])
            assert key not in seen, f"动画 {a['name']} 同节点同 path 重复 channel: {key}"
            seen.add(key)
    assert len(root["animations"]) == expect_anims, f"动画数 {len(root['animations'])} != {expect_anims}"
