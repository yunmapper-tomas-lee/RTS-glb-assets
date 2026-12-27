"""z 镜像对称审计：检查各单位静态几何在 z=0 两侧是否成对出现。

用法：
  python -m proc.check_symmetry            # 全部
  python -m proc.check_symmetry ra2_soviet_squid
"""
import logging
import sys

from .model import mat_apply, mat_identity, mat_mul, mat_trs
from .ra2_units import RA2_BUILDERS

log = logging.getLogger("proc.check_symmetry")

GRID = 50.0  # 0.02 格量化

# 合理的单侧部件（真实装备本身就偏置，不算 bug）
ALLOWED = {
    "ra2_allies_carrier": "舰岛/天线（真实航母舰岛就在右舷）",
    "ra2_allies_grizzly": "天线+车长舱盖（实车单侧）",
    "ra2_allies_tanya": "马尾（单束发型）",
    "ra2_allies_gi": "手持步枪",
    "ra2_allies_seal": "手持步枪",
    "ra2_allies_paratrooper": "手持步枪",
    "ra2_soviet_paratrooper": "手持步枪",
    "ra2_soviet_conscript": "手持步枪",
    "ra2_soviet_desolator": "手持步枪",
    "ra2_allies_sniper": "手持狙击枪",
    "ra2_soviet_boris": "手持步枪",
    "ra2_soviet_flak_trooper": "手持防空炮",
    "ra2_soviet_tesla_trooper": "手持磁暴枪",
    "ra2_soviet_ivan": "手持炸药包",
}


def _world_verts(unit):
    verts = []

    def walk(node, parent_m):
        m = mat_mul(parent_m, mat_trs(node.pos, node.rot, node.scale))
        for mesh, _color, _shiny in node.parts:
            for v in mesh.verts:
                verts.append(mat_apply(m, v))
        for c in node.children:
            walk(c, m)

    walk(unit.root, mat_identity())
    return verts


def check(unit):
    """返回 (顶点总数, 无镜像孪生的顶点数, 样例位置列表)。

    量化到 0.02 网格后允许邻格匹配，消除浮点边界误报。
    """
    keys = set()
    raw = []
    for v in _world_verts(unit):
        k = (round(v[0] * GRID), round(v[1] * GRID), round(v[2] * GRID))
        keys.add(k)
        raw.append((k, v))

    def has_mirror(k):
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for dz in (-1, 0, 1):
                    if (k[0] + dx, k[1] + dy, -k[2] + dz) in keys:
                        return True
        return False

    bad = []
    seen = set()
    for k, v in raw:
        # 两侧都查：+z 与 -z 的单侧件都要报
        if k[2] != 0 and k not in seen and not has_mirror(k):
            seen.add(k)
            bad.append(v)
    return len(keys), len(bad), bad[:6]


def main(argv=None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    names = (argv if argv is not None else sys.argv[1:]) or sorted(RA2_BUILDERS)
    total = asym = 0
    for name in names:
        unit = RA2_BUILDERS[name]()
        n, bad, sample = check(unit)
        total += 1
        if not bad:
            flag, note = " ok ", ""
        elif name in ALLOWED:
            flag, note = "OK* ", f"  [已知单侧: {ALLOWED[name]}]"
        else:
            flag, note = "ASYM", ""
            asym += 1
        locs = "; ".join(f"({x:.2f},{y:.2f},{z:.2f})" for x, y, z in sample)
        log.info("[%s] %-36s verts=%5d unmirrored=%4d  %s%s", flag, name, n, bad, locs, note)
    log.info("--- %d/%d 个单位存在非预期 z 不对称（白名单单侧件除外）", asym, total)
    return 1 if asym else 0


if __name__ == "__main__":
    raise SystemExit(main())