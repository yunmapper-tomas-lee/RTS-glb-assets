"""P3.5：蒙皮算法（向量化 LBS + 对偶四元数 DQS）。

矩阵约定与 `model` 一致：行主序 list-of-rows，点按列向量变换 `p' = M @ [p,1]`。
GLB 只能表达 LBS；DQS 用于 sprite 渲染端（可选模式），导出端仍写 LBS 权重。
"""
import math

import numpy as np

# mesh → (verts_np, weight_matrix) 缓存；value 持有 mesh 强引用，避免 id 复用
_PREP = {}


def _quat_from_matrix(r):
    """3x3 旋转矩阵 → 单位四元数 [w, x, y, z]（Shepperd 分支，数值稳定）。"""
    m = r
    tr = m[0][0] + m[1][1] + m[2][2]
    if tr > 0:
        s = math.sqrt(tr + 1.0) * 2
        w = 0.25 * s
        x = (m[2][1] - m[1][2]) / s
        y = (m[0][2] - m[2][0]) / s
        z = (m[1][0] - m[0][1]) / s
    elif m[0][0] > m[1][1] and m[0][0] > m[2][2]:
        s = math.sqrt(1.0 + m[0][0] - m[1][1] - m[2][2]) * 2
        w = (m[2][1] - m[1][2]) / s
        x = 0.25 * s
        y = (m[0][1] + m[1][0]) / s
        z = (m[0][2] + m[2][0]) / s
    elif m[1][1] > m[2][2]:
        s = math.sqrt(1.0 + m[1][1] - m[0][0] - m[2][2]) * 2
        w = (m[0][2] - m[2][0]) / s
        x = (m[0][1] + m[1][0]) / s
        y = 0.25 * s
        z = (m[1][2] + m[2][1]) / s
    else:
        s = math.sqrt(1.0 + m[2][2] - m[0][0] - m[1][1]) * 2
        w = (m[1][0] - m[0][1]) / s
        x = (m[0][2] + m[2][0]) / s
        y = (m[1][2] + m[2][1]) / s
        z = 0.25 * s
    n = math.sqrt(w * w + x * x + y * y + z * z) or 1.0
    return np.array([w / n, x / n, y / n, z / n], np.float64)


def _quat_mul(a, b):
    aw, ax, ay, az = a
    bw, bx, by, bz = b
    return np.array([
        aw * bw - ax * bx - ay * by - az * bz,
        aw * bx + ax * bw + ay * bz - az * by,
        aw * by - ax * bz + ay * bw + az * bx,
        aw * bz + ax * by - ay * bx + az * bw,
    ], np.float64)


def matrix_to_dq(m):
    """4x4 刚体矩阵 → 单位对偶四元数 (q=旋转, d=0.5·t·q)。"""
    r = [[m[i][j] for j in range(3)] for i in range(3)]
    q = _quat_from_matrix(r)
    t = np.array([m[0][3], m[1][3], m[2][3]], np.float64)
    tq = np.array([0.0, t[0], t[1], t[2]], np.float64)
    d = 0.5 * _quat_mul(tq, q)
    return q, d


def _prep(mesh):
    key = id(mesh)
    hit = _PREP.get(key)
    if hit is not None and hit[0] is mesh:
        return hit[1], hit[2], hit[3]
    verts = np.asarray(mesh.verts, np.float32)
    joints = tuple(mesh.joints)
    j_index = {name: i for i, name in enumerate(joints)}
    W = np.zeros((len(mesh.verts), len(joints)), np.float32)
    for i, w in enumerate(mesh.weights):
        for name, val in w.items():
            W[i, j_index[name]] = val
    _PREP[key] = (mesh, verts, W, joints)
    return verts, W, joints


def skin_matrices(bind_globals, cur_globals, joints):
    """每根骨骼的 skin 矩阵 = current × inverse(bind)。"""
    from .model import mat_inv, mat_mul
    return [mat_mul(cur_globals[j], mat_inv(bind_globals[j])) for j in joints]


def lbs(mesh, mats):
    """线性混合蒙皮（向量化）：返回 list[(x,y,z)]。mats 顺序与 mesh.joints 一致。"""
    verts, W, _joints = _prep(mesh)
    M = np.asarray(mats, np.float32)                    # (J,4,4)
    Vh = np.concatenate([verts, np.ones((len(verts), 1), np.float32)], axis=1)
    out = np.einsum("nj,jab,nb->na", W, M, Vh)
    return [tuple(map(float, p)) for p in out[:, :3]]


def dqs(mesh, mats):
    """对偶四元数蒙皮（向量化）：比 LBS 更能避免大角度弯折时的体积塌陷。"""
    verts, W, _joints = _prep(mesh)
    dqs_j = [matrix_to_dq(m) for m in mats]
    q = np.asarray([dq[0] for dq in dqs_j], np.float64)      # (J,4)
    d = np.asarray([dq[1] for dq in dqs_j], np.float64)      # (J,4)
    # 半球对齐：相对第一根骨骼翻转，避免 q 与 -q 相互抵消
    ref = q[0]
    dots = q @ ref
    neg = dots < 0
    q[neg] *= -1.0
    d[neg] *= -1.0
    qv = (W @ q).astype(np.float64)                          # (N,4)
    dv = (W @ d).astype(np.float64)
    norm = np.linalg.norm(qv, axis=1, keepdims=True)
    norm[norm < 1e-8] = 1.0
    qv /= norm
    dv /= norm
    # 旋转：v' = v + 2w(qv×v) + 2 qv×(qv×v)
    qw = qv[:, 0:1]
    qx = qv[:, 1:4]
    t = 2.0 * np.cross(qx, verts)
    rotated = verts + qw * t + np.cross(qx, t)
    # 平移：t = 2 * (d ⊗ conj(q)) 的向量部分
    qc = np.concatenate([qv[:, 0:1], -qv[:, 1:4]], axis=1)
    dw, dx, dy, dz = dv[:, 0], dv[:, 1], dv[:, 2], dv[:, 3]
    cw, cx, cy, cz = qc[:, 0], qc[:, 1], qc[:, 2], qc[:, 3]
    tx = 2.0 * (dw * cx + dx * cw + dy * cz - dz * cy)
    ty = 2.0 * (dw * cy - dx * cz + dy * cw + dz * cx)
    tz = 2.0 * (dw * cz + dx * cy - dy * cx + dz * cw)
    out = rotated + np.stack([tx, ty, tz], axis=1)
    return [tuple(map(float, p)) for p in out]


def skin_mesh(mesh, mats, mode="lbs"):
    if mode == "dqs":
        return dqs(mesh, mats)
    return lbs(mesh, mats)
