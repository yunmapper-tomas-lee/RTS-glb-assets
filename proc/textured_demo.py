"""P1 演示单位：用同一套 grizzly 几何，换程序化贴图（迷彩/金属/橡胶/编号贴花）。

**不注册进 `RA2_BUILDERS`**：它是一个对照实验，避免改变 59 个正式单位的计数、
golden 与文档快照。用法见 `tools/demo_textured.py`。
"""
from . import geom
from .model import Node
from .ra2_units import (A_BODY, A_DARK, GUN, RUBBER, STEEL, TIRE, WHITE,
                        _barrel, _spin_anim, _tracked_hull, _turret_idle, _turret_node)
from .rts import finalize
from .units import _put

# 按节点名/颜色/材质挑选贴图（demo 用；正式资产可在 builder 里显式指定）
def _texture_for(node_name, color, shiny):
    if node_name.startswith("wheel"):
        return "metal" if shiny else "rubber"
    if node_name in ("barrel", "antenna"):
        return "metal"
    if color in (TIRE, RUBBER):
        return "rubber"
    if color == GUN or color == STEEL or shiny:
        return "metal"
    return "camo"


def _texturize(root):
    """遍历节点树，把每个 part 的 mesh 换成带贴图副本（颜色置白，让贴图显色）。"""
    for node in root.walk():
        parts = []
        for mesh, color, shiny in node.parts:
            if mesh.texture is not None:
                parts.append((mesh, color, shiny))
                continue
            name = _texture_for(node.name, color, shiny)
            parts.append((geom.textured(mesh, name), WHITE, shiny))
        node.parts = parts


def build_demo_grizzly_textured():
    """带贴图的 grizzly 对照版（几何与正式 ra2_allies_grizzly 完全一致）。"""
    hull = _tracked_hull(3.1, 1.5, 0.44, A_BODY, A_DARK)
    t = _turret_node(hull.root, (0.05, hull.deck_y + 0.02, 0), (1.5, 1.3), 0.5, A_BODY)
    _put(t, geom.wedge((0.55, 0.5, 0.9)), A_BODY, (0.95, 0.25, 0))
    _put(t, geom.box((0.45, 0.36, 1.0)), A_BODY, (-0.95, 0.18, 0))
    _put(t, geom.cylinder(0.16, 0.16, 12, "y"), A_DARK, (-0.25, 0.58, 0.25))
    _barrel(t, 1.9, 0.055)
    ant = t.add(Node("antenna", pos=(-0.9, 0.4, 0.42)))
    _put(ant, geom.cylinder(0.012, 1.0, 6, "y"), GUN, (0, 0.5, 0))

    # ---- 贴花板：炮塔两侧 + 车体侧裙（薄盒子，decal 模式按包围盒铺满） ----
    for sgn in (1, -1):
        plate = geom.textured(geom.box((0.52, 0.26, 0.012)), "decal_grizzly")
        _put(t, plate, WHITE, (-0.32, 0.20, sgn * 0.60))
        skirt = geom.textured(geom.box((0.9, 0.2, 0.012)), "decal_star")
        _put(hull.root, skirt, WHITE, (0.28, hull.deck_y - 0.42, sgn * (hull.skirt_z + 0.02)))

    _texturize(hull.root)

    anims = {
        "Idle": _turret_idle("hull", {"barrel": {"rz": [(0, 0), (2, -1.2), (4, 0)]}}),
        "Move": {"hull": {"ty": [(0, 0), (0.18, 0.025), (0.36, 0)]}, **_spin_anim(hull.wheels)},
    }
    return finalize("ra2_demo_grizzly_textured", hull.root, anims)


DEMO_BUILDERS = {"ra2_demo_grizzly_textured": build_demo_grizzly_textured}
