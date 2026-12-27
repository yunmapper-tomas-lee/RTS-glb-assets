"""59 个 RA2 单位：按 units/ 照片用 proc 几何原语手拼，输出 generated/glb/<照片名>.glb。

技术路线与 proc/units.py 同源：box/cylinder/frustum/wedge/uv_sphere/loft/prism 拼装 +
节点树 + Idle/Walk/Fire 动画。照片只作造型参照（轮廓、部件、配色），不做像素贴图。
坐标：+x 前方，y 高度，z 左右；单位格≈1米。

RTS 接入规范（rts.finalize 统一保证，见 proc/rts.py）：
  - 动画片固定三轨：Idle / Walk / Fire
  - 车轮节点名 wheel_*（wheel_l0…/wheel_r0…/wheel_idler_l/…）
  - 炮塔节点名 turret，炮管 barrel / barrel1 / barrel-1
  - 步兵分部件 leg_l/leg_r/arm_l/arm_r，狗 leg_fl/fr/bl/br
  - 类型推断不准时在出口显式传 unit_type=（不要再往关键词表塞字符串）
"""
import math
from dataclasses import dataclass

from . import geom
from .model import Node
from .rts import finalize
from .units import _c, _put


# ========================= 配色 =========================
A_BODY = _c("5B6B52")      # 盟军车体橄榄
A_DARK = _c("3A4234")
A_ACC = _c("6E7B8C")       # 蓝灰装甲
A_BLUE = _c("3A6E8C")
S_BODY = _c("6B5344")      # 苏军车体棕褐
S_DARK = _c("4A3A30")
S_RED = _c("8C3A3A")
S_ACC = _c("7A6A5A")
STEEL = _c("8E97A1")
GUN = _c("3A4048")
TIRE = _c("2A2A30")
RUBBER = _c("1F1F23")
GLASS = _c("1E2630")
YELLOW = _c("C8A020")
ORANGE = _c("B86A20")
SKIN = _c("D0A080")
WHITE = _c("E8E8E0")
CRYSTAL = _c("6AC0E8")
GREEN = _c("4A7A3A")
OLIVE = _c("4B5340")


def _linspace(a, b, n):
    if n <= 1:
        return [(a + b) / 2]
    return [a + (b - a) * i / (n - 1) for i in range(n)]


def _loft(sections, segments=12):
    """sections: [(x, half_y, half_z)]，截面中心在原点 → geom.loft 5 元组。"""
    return geom.loft([(x, 0.0, 0.0, hy, hz) for x, hy, hz in sections], segments=segments)


def _spin_anim(names, cycles=1, dur=0.7):
    """绕 z 轴旋转关键帧（车轮滚动）。"""
    end = -360.0 * cycles
    return {n: {"rz": [(0, 0), (dur, end)]} for n in names}


def _turret_idle(bob_node="hull", extra=None):
    """Idle 装饰动画：车体呼吸 + 炮管/天线微动，**不驱动 turret**。

    炮塔朝向必须由 RTS 引擎索敌逻辑全权控制，Idle 摇塔会与玩家操作打架。
    """
    d = {bob_node: {"ty": [(0, 0), (1.8, 0.012), (3.6, 0)]}}
    if extra:
        d.update(extra)
    return d


# 履带底盘的基准面（集中在这里，调用方不再抄 0.72 / 0.18 / 0.52 这些数字）
_HULL_CENTER_Y = 0.72
_TRACK_TOP_Y = 0.62
_TRACK_BOTTOM_Y = 0.02
_TRACK_END_Y = 0.26
_SKIRT_Y = 0.52
_SKIRT_OUTSET = 0.18
_SKIRT_THICKNESS = 0.035
_WHEEL_RADIUS = 0.2
_IDLER_Y = 0.42


# ========================= 通用零件 =========================
def _wheel_row(root, side, xs, z, r=_WHEEL_RADIUS, thick=0.3, tire=TIRE, hub=A_DARK, spoke=True):
    """side='l'|'r'，生成 wheel_l0… / wheel_r0…（RTS 规范 wheel_* 前缀）。

    所有轮 mesh 完全一致（辐条相位移到节点 rot），GLB 侧 primitive 共享省显存。
    """
    names = []
    for i, x in enumerate(xs):
        nm = f"wheel_{side}{i}"
        w = root.add(Node(nm, pos=(x, r, z), rot=(0, 0, i * 28)))
        _put(w, geom.cylinder(r, thick, 10, "z"), tire)
        _put(w, geom.cylinder(r * 0.55, thick + 0.02, 8, "z"), hub)
        if spoke:
            _put(w, geom.box((r * 1.7, 0.035, thick * 0.9)), STEEL)
        _put(w, geom.cylinder(r * 0.22, thick + 0.06, 6, "z"), STEEL, shiny=True)
        names.append(nm)
    return names


def _tracks(root, half_z, length, color=RUBBER):
    """上下履带段 + 前后竖直包边（y 取履带底盘基准）。"""
    for sgn in (1, -1):
        _put(root, geom.box((length, 0.07, 0.38)), color, (0, _TRACK_TOP_Y, sgn * half_z))
        _put(root, geom.box((length + 0.12, 0.07, 0.38)), color, (0, _TRACK_BOTTOM_Y, sgn * half_z))
        _put(root, geom.box((0.07, 0.46, 0.38)), color,
             (length / 2 + 0.06, _TRACK_END_Y, sgn * half_z))
        _put(root, geom.box((0.07, 0.46, 0.38)), color,
             (-length / 2 - 0.06, _TRACK_END_Y, sgn * half_z))


def _wing_pair(root, points, t, color, offset=(0, 0, 0)):
    """水平翼面成对：prism 形状画在 xy 平面，rot x=90° 后伸向 +z，再 mirrored_z 补 -z 侧。"""
    w = geom.transformed(geom.prism(points, t), offset=offset, rot_deg=(90, 0, 0))
    _put(root, w, color)
    _put(root, geom.mirrored_z(w), color)


def _turret_node(root, pos, size=(1.5, 1.3), h=0.5, color=A_BODY):
    """炮塔节点：pos 由调用方用 hull.deck_y 推出来，不再记绝对高度。"""
    t = root.add(Node("turret", pos=pos))
    _put(t, geom.frustum(size, (size[0] * 0.82, size[1] * 0.8), h), color, (0, h / 2, 0))
    return t


def _barrel(parent, length=1.9, r=0.055, color=GUN, pos=(1.3, 0.22, 0)):
    b = parent.add(Node("barrel", pos=pos))
    _put(b, geom.cylinder(r, length, 8, "x"), color, (length * 0.48, 0, 0), shiny=True)
    _put(b, geom.cylinder(r * 1.35, length * 0.42, 8, "x"), color, (length * 0.36, 0, 0), shiny=True)
    _put(b, geom.cylinder(r * 1.5, 0.2, 8, "x"), color, (length * 0.12, 0, 0), shiny=True)
    return b


@dataclass(frozen=True)
class Hull:
    """履带底盘返回值：带着"基准面"而不是让 59 个调用方各记一套魔法数。"""

    root: Node
    wheels: list[str]
    deck_y: float      # 车体顶面世界 y（放炮塔/上层建筑的基准）
    half_z: float      # 履带 / 负重轮中心 |z|
    skirt_z: float     # 侧裙外表面 |z|


def _tracked_hull(length=3.1, width=1.5, h=0.44, body=A_BODY, dark=A_DARK, tread=RUBBER) -> Hull:
    """车体 + 履带 + 负重轮。轮节点名 wheel_*。"""
    root = Node("hull")
    _put(root, geom.frustum((length, width), (length * 0.88, width * 0.82), h), body,
         (0, _HULL_CENTER_Y, 0))
    _put(root, geom.wedge((0.42, h, width * 0.95)), body, (length * 0.52, _HULL_CENTER_Y, 0))
    _put(root, geom.wedge((0.35, h, width * 0.95)), body, (-length * 0.54, _HULL_CENTER_Y, 0),
         (0, 180, 0))
    half_z = width * 0.53
    _tracks(root, half_z, length)
    xs = _linspace(-length * 0.38, length * 0.38, 7)
    wl = _wheel_row(root, "l", xs, half_z)
    wr = _wheel_row(root, "r", xs, -half_z)
    extra_names = []
    for sgn, side in ((1, "l"), (-1, "r")):
        for nm, x in (("idler", length * 0.52), ("sprocket", -length * 0.52)):
            full = f"wheel_{nm}_{side}"
            w = root.add(Node(full, pos=(x, _IDLER_Y, sgn * half_z)))
            _put(w, geom.cylinder(0.17, 0.34, 10, "z"), tread)
            _put(w, geom.cylinder(0.09, 0.38, 8, "z"), STEEL, shiny=True)
            extra_names.append(full)
    # 侧裙
    skirt_z = half_z + _SKIRT_OUTSET
    for sgn in (1, -1):
        _put(root, geom.box((length * 0.98, 0.24, _SKIRT_THICKNESS)), body,
             (0, _SKIRT_Y, sgn * skirt_z))
    return Hull(root=root, wheels=wl + wr + extra_names,
                deck_y=round(_HULL_CENTER_Y + h / 2, 6), half_z=half_z, skirt_z=skirt_z)


def _simple_infantry(name, colors, hat=None, gun=True, backpack=False, extra=None):
    """简化步兵（圆润版）：椭球躯干/圆柱四肢 + 分部件 leg_l/leg_r/arm_l/arm_r。colors=(皮肤, 上衣, 裤子)。"""
    skin, top, pants = colors
    root = Node(name)
    # 躯干：椭球
    _put(root, geom.uv_sphere(1.0, 14, 10), top, (0, 1.08, 0), scale=(0.21, 0.30, 0.155))
    # 骨盆：椭球
    _put(root, geom.uv_sphere(1.0, 12, 8), pants, (0, 0.78, 0), scale=(0.185, 0.115, 0.145))
    # 颈
    _put(root, geom.cylinder(0.062, 0.12, 10), skin, (0, 1.38, 0))
    # 头：圆球
    _put(root, geom.uv_sphere(0.155, 14, 10), skin, (0, 1.52, 0))
    if hat == "helmet":
        _put(root, geom.uv_sphere(0.17, 14, 9), A_DARK, (0, 1.57, 0), scale=(1, 0.72, 1))
    elif hat == "beret":
        _put(root, geom.uv_sphere(0.155, 12, 7), S_RED, (0, 1.63, 0), scale=(1, 0.38, 1))
    elif hat == "hardhat":
        _put(root, geom.uv_sphere(0.175, 14, 8), YELLOW, (0, 1.59, 0), scale=(1, 0.68, 1))
    elif hat == "ushanka":
        _put(root, geom.uv_sphere(0.18, 14, 9), S_DARK, (0, 1.59, 0), scale=(1, 0.78, 1))
    # 腿：圆柱分部件（髋关节 y=0.78）
    for sgn, side in ((1, "l"), (-1, "r")):
        leg = root.add(Node(f"leg_{side}", pos=(0, 0.78, sgn * 0.095)))
        _put(leg, geom.cylinder(0.072, 0.72, 12), pants, (0, -0.38, 0))
        _put(leg, geom.uv_sphere(1.0, 10, 7), RUBBER, (0.045, -0.73, 0), scale=(0.095, 0.055, 0.12))
    # 手臂：圆柱分部件（肩关节 y=1.32）
    for sgn, side in ((1, "l"), (-1, "r")):
        arm = root.add(Node(f"arm_{side}", pos=(0, 1.32, sgn * 0.235)))
        _put(arm, geom.cylinder(0.058, 0.5, 10), top, (0, -0.22, 0))
        _put(arm, geom.uv_sphere(0.062, 10, 7), skin, (0, -0.50, 0))
    if gun:
        _put(root, geom.box((0.7, 0.07, 0.08)), GUN, (0.28, 1.08, 0.12), shiny=True)
        _put(root, geom.box((0.16, 0.12, 0.07)), GUN, (0.05, 1.02, 0.12))
    if backpack:
        _put(root, geom.uv_sphere(1.0, 10, 8), A_DARK, (-0.2, 1.12, 0), scale=(0.10, 0.17, 0.15))
    if extra:
        extra(root)
    anims = {
        "Idle": {name: {"ty": [(0, 0), (1.6, 0.02), (3.2, 0)]}},
        "Walk": {
            name: {"ty": [(0, 0), (0.18, 0.03), (0.36, 0)]},
            "leg_l": {"rx": [(0, 22), (0.18, -22), (0.36, 22)]},
            "leg_r": {"rx": [(0, -22), (0.18, 22), (0.36, -22)]},
            "arm_l": {"rx": [(0, -16), (0.18, 16), (0.36, -16)]},
            "arm_r": {"rx": [(0, 16), (0.18, -16), (0.36, 16)]},
        },
        "Fire": {
            "arm_r": {"rx": [(0, 0), (0.08, -14), (0.3, 0)]},
            name: {"ty": [(0, 0), (0.08, -0.015), (0.28, 0)]},
        },
    }
    return finalize(name, root, anims)


# ========================= 各单位 =========================
def build_ra2_allies_grizzly():
    hull = _tracked_hull(3.1, 1.5, 0.44, A_BODY, A_DARK)
    t = _turret_node(hull.root, (0.05, hull.deck_y + 0.02, 0), (1.5, 1.3), 0.5, A_BODY)
    _put(t, geom.wedge((0.55, 0.5, 0.9)), A_BODY, (0.95, 0.25, 0))
    _put(t, geom.box((0.45, 0.36, 1.0)), A_BODY, (-0.95, 0.18, 0))
    _put(t, geom.cylinder(0.16, 0.16, 12, "y"), A_DARK, (-0.25, 0.58, 0.25))
    _barrel(t, 1.9, 0.055)
    ant = t.add(Node("antenna", pos=(-0.9, 0.4, 0.42)))
    _put(ant, geom.cylinder(0.012, 1.0, 6, "y"), GUN, (0, 0.5, 0))
    anims = {
        "Idle": _turret_idle("hull", {"barrel": {"rz": [(0, 0), (2, -1.2), (4, 0)]},
                                        "antenna": {"rz": [(0, 0), (1, 4), (2, -3), (3, 2), (4, 0)]}}),
        "Move": {"hull": {"ty": [(0, 0), (0.18, 0.025), (0.36, 0)]}, **_spin_anim(hull.wheels)},
    }
    return finalize("ra2_allies_grizzly", hull.root, anims)


def build_ra2_allies_artillery():
    hull = _tracked_hull(3.3, 1.55, 0.5, A_ACC, A_DARK)
    # 开放式炮架 + 长管
    t = _turret_node(hull.root, (-0.15, hull.deck_y + 0.03, 0), (1.35, 1.25), 0.42, A_ACC)
    _put(t, geom.box((0.9, 0.32, 1.1)), A_BODY, (0, 0.38, 0))
    b = t.add(Node("barrel", pos=(0.6, 0.42, 0)))
    _put(b, geom.cylinder(0.075, 2.6, 12, "x"), GUN, (1.3, 0, 0), shiny=True)
    _put(b, geom.cylinder(0.11, 0.5, 12, "x"), GUN, (0.2, 0, 0), shiny=True)
    _put(b, geom.box((0.12, 0.16, 0.16)), STEEL, (2.2, 0.12, 0))
    anims = {
        "Idle": _turret_idle("hull", {"barrel": {"rz": [(0, 0), (3, -3), (6, 0)]}}),
        "Move": {"hull": {"ty": [(0, 0), (0.18, 0.025), (0.36, 0)]}, **_spin_anim(hull.wheels)},
    }
    return finalize("ra2_allies_artillery", hull.root, anims)


def build_ra2_allies_tank_destroyer():
    hull = _tracked_hull(3.2, 1.6, 0.5, A_BODY, A_DARK)
    # 无炮塔，固定战斗室 + 大炮
    _put(hull.root, geom.frustum((2.0, 1.45), (1.5, 1.1), 0.62), A_BODY,
         (0.1, hull.deck_y + 0.21, 0))
    _put(hull.root, geom.wedge((0.7, 0.5, 1.2)), A_ACC, (0.95, hull.deck_y + 0.23, 0))
    b = hull.root.add(Node("barrel", pos=(1.1, hull.deck_y + 0.38, 0)))
    _put(b, geom.cylinder(0.085, 2.1, 12, "x"), GUN, (1.05, 0, 0), shiny=True)
    _put(b, geom.cylinder(0.12, 0.55, 12, "x"), GUN, (0.25, 0, 0), shiny=True)
    anims = {
        "Idle": {"barrel": {"rz": [(0, 0), (3.5, -2), (7, 0)]}},
        "Move": {"hull": {"ty": [(0, 0), (0.18, 0.025), (0.36, 0)]}, **_spin_anim(hull.wheels)},
    }
    return finalize("ra2_allies_tank_destroyer", hull.root, anims)


def build_ra2_allies_prism_tank():
    hull = _tracked_hull(3.0, 1.5, 0.42, WHITE, A_ACC)
    t = _turret_node(hull.root, (0, hull.deck_y + 0.01, 0), (1.45, 1.25), 0.46, WHITE)
    # 棱镜晶体
    _put(t, geom.prism([(-0.22, 0), (0.22, 0), (0, 0.7)], 0.32), CRYSTAL, (0, 0.62, 0), shiny=True)
    _put(t, geom.box((0.5, 0.12, 0.5)), A_BLUE, (0, 0.55, 0))
    _put(t, geom.cylinder(0.05, 0.9, 8, "x"), STEEL, (0.75, 0.35, 0), shiny=True)
    anims = {
        "Idle": _turret_idle("hull"),
        "Move": {"hull": {"ty": [(0, 0), (0.18, 0.025), (0.36, 0)]}, **_spin_anim(hull.wheels)},
    }
    return finalize("ra2_allies_prism_tank", hull.root, anims)


def build_ra2_allies_mirage():
    hull = _tracked_hull(3.0, 1.5, 0.42, A_ACC, A_DARK)
    t = _turret_node(hull.root, (0, hull.deck_y + 0.01, 0), (1.4, 1.22), 0.5, A_BODY)
    _put(t, geom.wedge((0.5, 0.42, 0.95)), A_BODY, (0.9, 0.22, 0))
    _barrel(t, 1.75, 0.06)
    _put(t, geom.box((0.35, 0.2, 0.8)), A_DARK, (-0.85, 0.28, 0))
    anims = {
        "Idle": _turret_idle("hull"),
        "Move": {"hull": {"ty": [(0, 0), (0.18, 0.025), (0.36, 0)]}, **_spin_anim(hull.wheels)},
    }
    return finalize("ra2_allies_mirage", hull.root, anims)


def build_ra2_allies_ifv():
    root = Node("hull")
    _put(root, geom.frustum((2.5, 1.35), (2.2, 1.15), 0.55), A_BODY, (0, 0.72, 0))
    _put(root, geom.wedge((0.55, 0.5, 1.15)), A_BODY, (1.25, 0.72, 0))
    _put(root, geom.box((0.7, 0.35, 1.0)), A_ACC, (-0.9, 1.05, 0))
    xs = _linspace(-0.9, 0.95, 4)
    wl = _wheel_row(root, "l", xs, 0.72, r=0.28, thick=0.22)
    wr = _wheel_row(root, "r", xs, -0.72, r=0.28, thick=0.22)
    t = _turret_node(root, (0.15, 1.12, 0), (0.72, 0.68), 0.32, A_ACC)
    _put(t, geom.cylinder(0.045, 0.95, 10, "x"), GUN, (0.55, 0.12, 0), shiny=True)
    anims = {
        "Idle": _turret_idle("hull"),
        "Move": {"hull": {"ty": [(0, 0), (0.15, 0.02), (0.3, 0)]}, **_spin_anim(wl + wr)},
    }
    return finalize("ra2_allies_ifv", root, anims)


def build_ra2_allies_mcv():
    hull = _tracked_hull(3.6, 1.8, 0.62, A_BODY, A_DARK)
    _put(hull.root, geom.box((1.6, 0.7, 1.5)), A_ACC, (-0.7, hull.deck_y + 0.32, 0))
    _put(hull.root, geom.box((0.8, 0.5, 1.2)), A_BODY, (1.1, hull.deck_y + 0.22, 0))
    _put(hull.root, geom.box((0.15, 0.15, 1.3)), STEEL, (1.55, hull.deck_y + 0.52, 0), shiny=True)
    # 起重臂
    arm = hull.root.add(Node("arm", pos=(-1.4, hull.deck_y + 0.67, 0)))
    _put(arm, geom.box((1.2, 0.12, 0.14)), YELLOW, (0, 0, 0))
    _put(arm, geom.box((0.25, 0.25, 0.25)), STEEL, (-0.7, -0.15, 0), shiny=True)
    anims = {
        "Idle": {"arm": {"rz": [(0, 0), (3, -6), (6, 0)]}},
        "Move": {"hull": {"ty": [(0, 0), (0.2, 0.02), (0.4, 0)]}, **_spin_anim(hull.wheels)},
    }
    return finalize("ra2_allies_mcv", hull.root, anims)


def build_ra2_allies_chrono_miner():
    root = Node("hull")
    _put(root, geom.box((2.6, 0.7, 1.5)), YELLOW, (0, 0.78, 0))
    _put(root, geom.box((1.1, 0.55, 1.35)), YELLOW, (1.05, 1.35, 0))
    _put(root, geom.box((0.7, 0.4, 1.2)), A_ACC, (-1.1, 1.25, 0))
    _put(root, geom.box((0.5, 0.35, 0.9)), CRYSTAL, (-1.1, 1.55, 0), shiny=True)
    xs = _linspace(-0.95, 0.95, 4)
    wl = _wheel_row(root, "l", xs, 0.8, r=0.3, thick=0.24)
    wr = _wheel_row(root, "r", xs, -0.8, r=0.3, thick=0.24)
    scoop = root.add(Node("scoop", pos=(1.7, 0.55, 0)))
    _put(scoop, geom.box((0.45, 0.5, 1.2)), STEEL, (0.15, 0, 0), shiny=True)
    anims = {
        "Idle": {"scoop": {"rz": [(0, 0), (2.5, -8), (5, 0)]}},
        "Move": {"hull": {"ty": [(0, 0), (0.15, 0.02), (0.3, 0)]}, **_spin_anim(wl + wr)},
    }
    return finalize("ra2_allies_chrono_miner", root, anims)


def build_ra2_allies_repair_vehicle():
    root = Node("hull")
    _put(root, geom.box((2.7, 0.65, 1.45)), YELLOW, (0, 0.72, 0))
    _put(root, geom.box((1.0, 0.6, 1.3)), YELLOW, (1.0, 1.3, 0))
    _put(root, geom.box((0.85, 0.45, 1.25)), A_ACC, (-1.0, 1.25, 0))
    xs = _linspace(-0.95, 0.95, 4)
    wl = _wheel_row(root, "l", xs, 0.78, r=0.3, thick=0.22)
    wr = _wheel_row(root, "r", xs, -0.78, r=0.3, thick=0.22)
    crane = root.add(Node("crane", pos=(-1.35, 1.55, 0)))
    _put(crane, geom.cylinder(0.07, 1.5, 8, "y"), STEEL, (0, 0.75, 0), shiny=True)
    _put(crane, geom.box((1.1, 0.1, 0.12)), STEEL, (0.45, 1.5, 0), shiny=True)
    _put(crane, geom.box((0.12, 0.35, 0.12)), GUN, (0.95, 1.28, 0))
    anims = {
        "Idle": {"crane": {"ry": [(0, 0), (3, 12), (6, 0)]}},
        "Move": {"hull": {"ty": [(0, 0), (0.15, 0.02), (0.3, 0)]}, **_spin_anim(wl + wr)},
    }
    return finalize("ra2_allies_repair_vehicle", root, anims)


def build_ra2_allies_truck():
    root = Node("hull")
    _put(root, geom.box((2.9, 0.7, 1.5)), GREEN, (0, 0.75, 0))
    _put(root, geom.box((1.05, 0.65, 1.4)), GREEN, (1.15, 1.35, 0))
    _put(root, geom.box((1.55, 0.75, 1.45)), GREEN, (-0.85, 1.35, 0))
    _put(root, geom.box((0.85, 0.35, 1.3)), A_DARK, (1.15, 1.45, 0))
    xs = _linspace(-1.05, 1.05, 4)
    wl = _wheel_row(root, "l", xs, 0.8, r=0.3, thick=0.22)
    wr = _wheel_row(root, "r", xs, -0.8, r=0.3, thick=0.22)
    anims = {
        "Idle": {},
        "Move": {"hull": {"ty": [(0, 0), (0.15, 0.018), (0.3, 0)]}, **_spin_anim(wl + wr)},
    }
    return finalize("ra2_allies_truck", root, anims)


def build_ra2_allies_carrier():
    root = Node("root")
    # 船体：放样长条
    secs = [(-2.2, 0.28, 0.55), (-1.6, 0.32, 0.75), (-0.6, 0.35, 0.85), (0.6, 0.35, 0.85),
            (1.5, 0.3, 0.7), (2.1, 0.18, 0.4)]
    hull = _loft(secs, 10)
    _put(root, hull, A_BODY, (0, 0.15, 0))
    _put(root, geom.box((3.4, 0.1, 1.15)), A_ACC, (0, 0.95, 0))  # 飞行甲板
    _put(root, geom.box((0.7, 0.55, 0.5)), A_BODY, (-1.1, 1.25, 0.2))  # 岛式建筑
    _put(root, geom.cylinder(0.035, 1.1, 6, "y"), STEEL, (-1.1, 1.95, 0.2))
    _put(root, geom.box((0.35, 0.28, 0.35)), A_ACC, (-1.1, 1.62, 0.2))
    anims = {
        "Idle": {"root": {"ty": [(0, 0), (2.5, 0.03), (5, 0)]}},
        "Move": {"root": {"ty": [(0, 0), (1.2, 0.04), (2.4, 0)]}},
    }
    return finalize("ra2_allies_carrier", root, anims)


def build_ra2_allies_destroyer():
    root = Node("root")
    secs = [(-1.7, 0.22, 0.42), (-1.1, 0.26, 0.55), (0, 0.3, 0.62), (1.0, 0.26, 0.52),
            (1.55, 0.12, 0.28)]
    _put(root, _loft(secs, 10), A_BODY, (0, 0.12, 0))
    _put(root, geom.box((1.3, 0.22, 0.7)), A_ACC, (-0.15, 0.72, 0))
    _put(root, geom.box((0.55, 0.45, 0.45)), A_BODY, (-0.35, 1.05, 0))
    _put(root, geom.cylinder(0.03, 0.85, 6, "y"), STEEL, (-0.35, 1.6, 0))
    _put(root, geom.cylinder(0.07, 0.55, 10, "y"), GUN, (0.45, 0.95, 0), shiny=True)
    _put(root, geom.cylinder(0.06, 0.5, 10, "y"), GUN, (0.85, 0.88, 0), shiny=True)
    anims = {
        "Idle": {"root": {"ty": [(0, 0), (2.2, 0.025), (4.4, 0)]}},
        "Move": {"root": {"ty": [(0, 0), (1.1, 0.035), (2.2, 0)]}},
    }
    return finalize("ra2_allies_destroyer", root, anims)


def build_ra2_allies_black_eagle():
    root = Node("root")
    # 机身
    secs = [(0.95, 0.02, 0.02), (0.7, 0.09, 0.07), (0.25, 0.14, 0.12), (-0.35, 0.13, 0.11),
            (-0.85, 0.08, 0.06), (-1.15, 0.02, 0.02)]
    _put(root, _loft(secs, 8), A_DARK)
    # 三角翼（±z 成对）
    _wing_pair(root, [(0.35, 0), (-0.75, 0), (-0.55, 0.95), (0.15, 0.42)], 0.05, A_DARK)
    # 平尾（±z 成对）
    _wing_pair(root, [(-0.35, 0), (-0.95, 0), (-0.85, 0.42), (-0.5, 0.3)], 0.045, A_ACC, (0, 0.06, 0))
    # 双垂尾（外倾，±z 成对）
    for sgn in (1, -1):
        _put(root, geom.prism([(-0.45, 0), (-1.0, 0), (-0.85, 0.55), (-0.55, 0.4)], 0.05), A_ACC,
             (-0.1, 0.12, sgn * 0.22), (sgn * 12, 0, 0))
        _put(root, geom.cylinder(0.05, 0.22, 8, "x"), STEEL, (-1.02, 0, sgn * 0.14), shiny=True)
    anims = {
        "Idle": {"root": {"ty": [(0, 0), (1.5, 0.03), (3, 0)]}},
        "Move": {"root": {"ry": [(0, 0), (0.6, 3), (1.2, 0)]}},
    }
    return finalize("ra2_allies_black_eagle", root, anims)


def build_ra2_allies_harrier():
    root = Node("root")
    secs = [(1.15, 0.03, 0.03), (0.85, 0.11, 0.09), (0.3, 0.16, 0.13), (-0.3, 0.15, 0.12),
            (-0.85, 0.09, 0.07), (-1.15, 0.02, 0.02)]
    _put(root, _loft(secs, 8), A_ACC)
    _wing_pair(root, [(0.55, 0.22), (-0.35, 0), (-0.95, 0.95), (0.15, 0.62)], 0.05, A_ACC)
    _wing_pair(root, [(-0.35, 0.12), (-0.95, 0), (-1.05, 0.42), (-0.55, 0.38)], 0.04, A_ACC, (0, 0.02, 0))
    _put(root, geom.prism([(-0.4, 0), (-1.05, 0), (-0.9, 0.52), (-0.55, 0.38)], 0.05), A_ACC, (0, 0.1, 0))
    _put(root, geom.cylinder(0.06, 0.3, 8, "x"), GUN, (-1.15, 0, 0), shiny=True)
    for sgn in (1, -1):
        _put(root, geom.cylinder(0.045, 0.7, 6, "x"), STEEL, (0.1, -0.02, sgn * 0.72), shiny=True)
    anims = {
        "Idle": {"root": {"ty": [(0, 0), (1.5, 0.025), (3, 0)]}},
        "Move": {"root": {"ry": [(0, 0), (0.8, 2), (1.6, 0)]}},
    }
    return finalize("ra2_allies_harrier", root, anims)


def build_ra2_allies_nighthawk():
    root = Node("body")
    _put(root, geom.box((1.35, 0.32, 0.42)), A_DARK, (0, 0.2, 0))
    _put(root, geom.uv_sphere(0.22, 10, 7), A_DARK, (0.72, 0.22, 0), scale=(1.3, 0.85, 0.9))
    _put(root, geom.box((0.12, 0.28, 0.08)), A_ACC, (-0.55, 0.45, 0))
    _put(root, geom.box((1.6, 0.06, 0.14)), A_ACC, (0, 0.38, 0))
    # 尾梁
    _put(root, geom.box((0.85, 0.12, 0.12)), A_DARK, (-1.05, 0.22, 0))
    _put(root, geom.box((0.1, 0.42, 0.08)), A_ACC, (-1.4, 0.42, 0))
    # 主旋翼
    rotor = root.add(Node("rotor", pos=(0, 0.52, 0)))
    _put(rotor, geom.box((2.4, 0.03, 0.09)), GUN, shiny=True)
    _put(rotor, geom.box((0.09, 0.03, 2.4)), GUN, shiny=True)
    _put(rotor, geom.cylinder(0.06, 0.14, 8, "y"), STEEL, shiny=True)
    anims = {
        "Idle": {"rotor": {"ry": [(0, 0), (0.35, 180), (0.7, 360)]}, "body": {"ty": [(0, 0), (1.4, 0.03), (2.8, 0)]}},
        "Move": {"rotor": {"ry": [(0, 0), (0.25, 180), (0.5, 360)]}, "body": {"ty": [(0, 0), (0.8, 0.03), (1.6, 0)]}},
    }
    return finalize("ra2_allies_nighthawk", root, anims)


def build_ra2_soviet_kirov():
    root = Node("body")
    # 雪茄形艇囊：沿 +x 放样，中段最粗
    _put(root, _loft([(1.85, 0.12, 0.12), (1.45, 0.38, 0.38), (0.9, 0.58, 0.58), (0.2, 0.65, 0.65),
                      (-0.55, 0.58, 0.58), (-1.2, 0.38, 0.38), (-1.75, 0.12, 0.12)], 14), S_RED)
    _put(root, geom.box((1.15, 0.26, 0.5)), S_DARK, (-0.05, -0.72, 0))
    _put(root, geom.box((0.55, 0.2, 0.38)), S_RED, (0.45, -0.82, 0))
    # 尾翼
    _put(root, geom.prism([(0, 0), (0.72, 0), (0.5, 0.42), (0, 0.36)], 0.05), S_RED,
         (-1.7, 0.28, 0), (0, 0, 0))
    _put(root, geom.prism([(0, 0), (0.55, 0), (0.38, 0.32), (0, 0.28)], 0.05), S_RED,
         (-1.65, -0.15, 0), (0, 0, 0))
    for sgn in (1, -1):
        _put(root, geom.prism([(0, 0), (0.55, 0), (0.38, 0.3), (0, 0.26)], 0.05), S_RED,
             (-1.6, 0.05, sgn * 0.35), (0, 90 if sgn > 0 else -90, 0))
        _put(root, geom.cylinder(0.08, 0.25, 10, "z"), GUN, (0.55, -0.88, sgn * 0.26), shiny=True)
    anims = {
        "Idle": {"body": {"ty": [(0, 0), (2.8, 0.05), (5.6, 0)]}},
        "Move": {"body": {"ty": [(0, 0), (1.4, 0.07), (2.8, 0)]}},
    }
    return finalize("ra2_soviet_kirov", root, anims)


def build_ra2_soviet_mig():
    root = Node("root")
    secs = [(1.0, 0.025, 0.025), (0.75, 0.1, 0.08), (0.25, 0.15, 0.12), (-0.35, 0.13, 0.1),
            (-0.85, 0.07, 0.05), (-1.05, 0.02, 0.02)]
    _put(root, _loft(secs, 8), S_ACC)
    _wing_pair(root, [(0.35, 0.1), (-0.6, 0), (-0.85, 0.75), (0.05, 0.5)], 0.045, S_ACC)
    _wing_pair(root, [(-0.35, 0), (-0.85, 0), (-0.8, 0.35), (-0.45, 0.25)], 0.04, S_ACC, (0, 0.05, 0))
    _put(root, geom.prism([(-0.35, 0), (-0.9, 0), (-0.75, 0.48), (-0.45, 0.32)], 0.05), S_RED, (0, 0.1, 0))
    for sgn in (1, -1):
        _put(root, geom.cylinder(0.045, 0.55, 8, "x"), STEEL, (0.05, -0.05, sgn * 0.5), shiny=True)
        _put(root, geom.cylinder(0.06, 0.12, 8, "x"), S_RED, (0.32, -0.05, sgn * 0.5), shiny=True)
    _put(root, geom.cylinder(0.05, 0.22, 8, "x"), STEEL, (-1.05, 0, 0), shiny=True)
    anims = {
        "Idle": {"root": {"ty": [(0, 0), (1.5, 0.025), (3, 0)]}},
        "Move": {"root": {"ry": [(0, 0), (0.8, 2), (1.6, 0)]}},
    }
    return finalize("ra2_soviet_mig", root, anims)


def build_ra2_soviet_rhino():
    hull = _tracked_hull(3.35, 1.62, 0.5, S_BODY, S_DARK)
    t = _turret_node(hull.root, (0.1, hull.deck_y + 0.03, 0), (1.65, 1.4), 0.55, S_BODY)
    _put(t, geom.wedge((0.6, 0.5, 1.0)), S_BODY, (1.05, 0.25, 0))
    _put(t, geom.box((0.5, 0.38, 1.1)), S_BODY, (-1.0, 0.2, 0))
    _barrel(t, 2.1, 0.065)
    anims = {
        "Idle": _turret_idle("hull", {"barrel": {"rz": [(0, 0), (2.5, -1.5), (5, 0)]}}),
        "Move": {"hull": {"ty": [(0, 0), (0.18, 0.025), (0.36, 0)]}, **_spin_anim(hull.wheels)},
    }
    return finalize("ra2_soviet_rhino", hull.root, anims)


def build_ra2_soviet_apocalypse():
    hull = _tracked_hull(3.6, 1.85, 0.58, S_BODY, S_DARK)
    t = _turret_node(hull.root, (0.1, hull.deck_y + 0.09, 0), (1.85, 1.55), 0.62, S_BODY)
    _put(t, geom.box((0.7, 0.5, 1.3)), S_ACC, (-1.15, 0.25, 0))
    for sgn in (1, -1):
        b = t.add(Node(f"barrel{sgn}", pos=(1.25, 0.35, sgn * 0.22)))
        _put(b, geom.cylinder(0.075, 2.0, 12, "x"), GUN, (1.0, 0, 0), shiny=True)
        _put(b, geom.cylinder(0.11, 0.5, 12, "x"), GUN, (0.22, 0, 0), shiny=True)
    anims = {
        "Idle": _turret_idle("hull", {"barrel1": {"rz": [(0, 0), (3, -1.2), (6, 0)]},
                                 "barrel-1": {"rz": [(0, 0), (3, -1.2), (6, 0)]}}),
        "Move": {"hull": {"ty": [(0, 0), (0.2, 0.028), (0.4, 0)]}, **_spin_anim(hull.wheels)},
    }
    return finalize("ra2_soviet_apocalypse", hull.root, anims)


def build_ra2_soviet_tesla_tank():
    hull = _tracked_hull(3.0, 1.5, 0.42, S_BODY, S_DARK)
    t = _turret_node(hull.root, (0, hull.deck_y + 0.01, 0), (1.35, 1.2), 0.42, S_ACC)
    _put(t, geom.cylinder(0.045, 1.55, 8, "y"), STEEL, (0, 1.15, 0), shiny=True)
    _put(t, geom.uv_sphere(0.16, 10, 7), CRYSTAL, (0, 1.95, 0), shiny=True)
    for sgn in (1, -1):
        _put(t, geom.cylinder(0.035, 0.7, 8, "y"), STEEL, (0, 1.0, sgn * 0.35), shiny=True)
    anims = {
        "Idle": _turret_idle("hull"),
        "Move": {"hull": {"ty": [(0, 0), (0.18, 0.025), (0.36, 0)]}, **_spin_anim(hull.wheels)},
    }
    return finalize("ra2_soviet_tesla_tank", hull.root, anims)


def build_ra2_soviet_v3_launcher():
    hull = _tracked_hull(3.3, 1.55, 0.48, S_BODY, S_DARK)
    _put(hull.root, geom.box((1.3, 0.4, 1.35)), S_ACC, (-0.5, hull.deck_y + 0.24, 0))
    rail = hull.root.add(Node("rail", pos=(0.25, hull.deck_y + 0.39, 0)))
    _put(rail, geom.box((2.3, 0.12, 0.85)), S_DARK, (0, 0, 0), (0, 0, -12))
    _put(rail, geom.cylinder(0.14, 2.1, 12, "x"), S_RED, (0, 0.18, 0), (0, 0, -12), shiny=True)
    _put(rail, geom.cylinder(0.18, 0.35, 12, "x"), STEEL, (1.05, 0.42, 0), (0, 0, -12), shiny=True)
    anims = {
        "Idle": {"rail": {"rz": [(0, -12), (3, -20), (6, -12)]}},
        "Move": {"hull": {"ty": [(0, 0), (0.18, 0.022), (0.36, 0)]}, **_spin_anim(hull.wheels)},
    }
    return finalize("ra2_soviet_v3_launcher", hull.root, anims)


def build_ra2_soviet_flak_track():
    hull = _tracked_hull(2.8, 1.45, 0.42, S_BODY, S_DARK)
    t = _turret_node(hull.root, (0, hull.deck_y - 0.01, 0), (1.1, 1.0), 0.38, S_ACC)
    for sgn in (1, -1):
        _put(t, geom.cylinder(0.055, 1.15, 10, "x"), GUN, (0.45, 0.22, sgn * 0.12), (0, 0, 8), shiny=True)
    anims = {
        "Idle": _turret_idle("hull"),
        "Move": {"hull": {"ty": [(0, 0), (0.16, 0.022), (0.32, 0)]}, **_spin_anim(hull.wheels)},
    }
    return finalize("ra2_soviet_flak_track", hull.root, anims)


def build_ra2_soviet_demolition_truck():
    root = Node("hull")
    _put(root, geom.box((2.7, 0.65, 1.45)), S_DARK, (0, 0.72, 0))
    _put(root, geom.box((1.0, 0.6, 1.3)), S_BODY, (1.05, 1.3, 0))
    _put(root, geom.box((1.4, 0.55, 1.35)), S_RED, (-0.9, 1.28, 0))
    for i in range(3):
        _put(root, geom.cylinder(0.16, 1.15, 10, "z"), S_RED, (-1.35 + i * 0.02, 1.65 + i * 0.28, 0))
    xs = _linspace(-0.95, 0.95, 4)
    wl = _wheel_row(root, "l", xs, 0.78, r=0.3, thick=0.22)
    wr = _wheel_row(root, "r", xs, -0.78, r=0.3, thick=0.22)
    anims = {
        "Idle": {},
        "Move": {"hull": {"ty": [(0, 0), (0.15, 0.02), (0.3, 0)]}, **_spin_anim(wl + wr)},
    }
    return finalize("ra2_soviet_demolition_truck", root, anims)


def build_ra2_soviet_artillery():
    hull = _tracked_hull(3.35, 1.55, 0.5, S_BODY, S_DARK)
    t = _turret_node(hull.root, (-0.1, hull.deck_y + 0.03, 0), (1.3, 1.22), 0.4, S_ACC)
    b = t.add(Node("barrel", pos=(0.55, 0.4, 0)))
    _put(b, geom.cylinder(0.08, 2.75, 12, "x"), GUN, (1.38, 0, 0), shiny=True)
    _put(b, geom.cylinder(0.12, 0.55, 12, "x"), GUN, (0.2, 0, 0), shiny=True)
    anims = {
        "Idle": _turret_idle("hull", {"barrel": {"rz": [(0, 0), (3.5, -2.5), (7, 0)]}}),
        "Move": {"hull": {"ty": [(0, 0), (0.18, 0.025), (0.36, 0)]}, **_spin_anim(hull.wheels)},
    }
    return finalize("ra2_soviet_artillery", hull.root, anims)


def build_ra2_soviet_mcv():
    hull = _tracked_hull(3.6, 1.8, 0.62, S_BODY, S_DARK)
    _put(hull.root, geom.box((1.7, 0.75, 1.55)), S_ACC, (-0.65, hull.deck_y + 0.35, 0))
    _put(hull.root, geom.box((0.85, 0.5, 1.25)), S_BODY, (1.1, hull.deck_y + 0.25, 0))
    _put(hull.root, geom.box((0.15, 0.15, 1.35)), STEEL, (1.55, hull.deck_y + 0.55, 0), shiny=True)
    arm = hull.root.add(Node("arm", pos=(-1.45, hull.deck_y + 0.72, 0)))
    _put(arm, geom.box((1.25, 0.12, 0.14)), S_RED, (0, 0, 0))
    anims = {
        "Idle": {"arm": {"rz": [(0, 0), (3, -5), (6, 0)]}},
        "Move": {"hull": {"ty": [(0, 0), (0.2, 0.02), (0.4, 0)]}, **_spin_anim(hull.wheels)},
    }
    return finalize("ra2_soviet_mcv", hull.root, anims)


def build_ra2_soviet_war_miner():
    hull = _tracked_hull(3.1, 1.55, 0.5, S_BODY, S_DARK)
    _put(hull.root, geom.box((1.1, 0.6, 1.35)), S_ACC, (-0.85, hull.deck_y + 0.31, 0))
    _put(hull.root, geom.box((0.85, 0.5, 1.2)), S_BODY, (1.05, hull.deck_y + 0.25, 0))
    drill = hull.root.add(Node("drill", pos=(1.75, hull.deck_y - 0.32, 0)))
    _put(drill, geom.cylinder(0.32, 0.55, 12, "x"), STEEL, (0, 0, 0), shiny=True)
    _put(drill, geom.cylinder(0.18, 0.75, 10, "x"), GUN, (0.15, 0, 0), shiny=True)
    anims = {
        "Idle": {"drill": {"rx": [(0, 0), (0.5, 180), (1.0, 360)]}},
        "Move": {"hull": {"ty": [(0, 0), (0.18, 0.025), (0.36, 0)]}, **_spin_anim(hull.wheels)},
    }
    return finalize("ra2_soviet_war_miner", hull.root, anims)


def build_ra2_soviet_tesla_coil():
    root = Node("base")
    _put(root, geom.frustum((1.25, 1.25), (0.95, 0.95), 0.55), S_DARK, (0, 0.28, 0))
    _put(root, geom.cylinder(0.14, 1.6, 10), STEEL, (0, 1.35, 0), shiny=True)
    _put(root, geom.cylinder(0.22, 0.18, 10), S_RED, (0, 2.1, 0))
    _put(root, geom.uv_sphere(0.22, 12, 8), CRYSTAL, (0, 2.35, 0), shiny=True)
    for sgn in (1, -1):
        _put(root, geom.cylinder(0.035, 0.85, 6, "x"), STEEL, (0, 1.85, sgn * 0.38), (90, 0, 0), shiny=True)
    anims = {
        "Idle": {"base": {"ry": [(0, 0), (4, 0)]}},
        "Move": {},
    }
    return finalize("ra2_soviet_tesla_coil", root, anims)


def build_ra2_allies_prism_tower():
    root = Node("base")
    _put(root, geom.frustum((1.2, 1.2), (0.9, 0.9), 0.6), A_ACC, (0, 0.3, 0))
    _put(root, geom.cylinder(0.13, 1.5, 10), STEEL, (0, 1.35, 0), shiny=True)
    _put(root, geom.prism([(-0.28, 0), (0.28, 0), (0, 0.85)], 0.36), CRYSTAL, (0, 2.05, 0), shiny=True)
    anims = {
        "Idle": {"base": {"ry": [(0, 0), (4, 0)]}},
        "Move": {},
    }
    return finalize("ra2_allies_prism_tower", root, anims)


def build_ra2_allies_grand_cannon():
    root = Node("base")
    _put(root, geom.frustum((1.7, 1.7), (1.25, 1.25), 0.7), A_DARK, (0, 0.35, 0))
    _put(root, geom.box((1.15, 0.55, 1.15)), A_BODY, (0, 1.0, 0))
    b = root.add(Node("barrel", pos=(0.35, 1.25, 0)))
    _put(b, geom.cylinder(0.12, 1.9, 12, "x"), GUN, (0.95, 0, 0), shiny=True)
    _put(b, geom.cylinder(0.17, 0.5, 12, "x"), GUN, (0.15, 0, 0), shiny=True)
    anims = {
        "Idle": {"barrel": {"rz": [(0, 0), (3, -3), (6, 0)]}},
        "Move": {},
    }
    return finalize("ra2_allies_grand_cannon", root, anims)


def build_ra2_allies_patriot():
    root = Node("base")
    _put(root, geom.box((1.15, 0.35, 1.15)), A_BODY, (0, 0.18, 0))
    _put(root, geom.box((0.85, 0.45, 0.85)), A_ACC, (0, 0.62, 0))
    t = root.add(Node("turret", pos=(0, 0.95, 0)))
    for sgn in (1, -1):
        _put(t, geom.cylinder(0.11, 0.9, 10, "x"), A_DARK, (0.35, 0.15, sgn * 0.18), (0, 0, -18), shiny=True)
    anims = {
        "Idle": _turret_idle("base"),
        "Move": {},
    }
    return finalize("ra2_allies_patriot", root, anims)


def build_ra2_allies_pillbox():
    root = Node("base")
    _put(root, geom.cylinder(0.85, 0.55, 8), A_DARK, (0, 0.28, 0))
    _put(root, geom.cylinder(0.72, 0.45, 8), A_BODY, (0, 0.72, 0))
    _put(root, geom.box((0.85, 0.18, 0.12)), GUN, (0.15, 0.72, 0))
    _put(root, geom.box((0.1, 0.28, 1.25)), A_DARK, (-0.65, 0.45, 0))
    anims = {"Idle": {}, "Move": {}}
    return finalize("ra2_allies_pillbox", root, anims)


def build_ra2_allies_bunker():
    root = Node("base")
    _put(root, geom.box((1.7, 0.95, 1.55)), A_DARK, (0, 0.48, 0))
    _put(root, geom.box((1.85, 0.22, 1.7)), A_BODY, (0, 1.05, 0))
    _put(root, geom.box((0.9, 0.32, 0.14)), GUN, (0.25, 0.72, 0))
    for sgn in (1, -1):
        _put(root, geom.box((1.75, 0.18, 0.12)), A_BODY, (0, 0.95, sgn * 0.78))
    anims = {"Idle": {}, "Move": {}}
    return finalize("ra2_allies_bunker", root, anims)


def build_ra2_soviet_bunker():
    root = Node("base")
    _put(root, geom.frustum((1.85, 1.7), (1.55, 1.4), 0.85), S_DARK, (0, 0.43, 0))
    _put(root, geom.box((1.95, 0.2, 1.75)), S_BODY, (0, 0.95, 0))
    _put(root, geom.box((1.0, 0.3, 0.14)), GUN, (0.3, 0.68, 0))
    _put(root, geom.box((1.3, 0.16, 0.12)), S_RED, (0, 1.08, 0))
    anims = {"Idle": {}, "Move": {}}
    return finalize("ra2_soviet_bunker", root, anims)


def build_ra2_soviet_sentry_gun():
    root = Node("base")
    _put(root, geom.frustum((0.95, 0.95), (0.7, 0.7), 0.35), S_DARK, (0, 0.18, 0))
    t = root.add(Node("turret", pos=(0, 0.55, 0)))
    _put(t, geom.box((0.55, 0.35, 0.55)), S_BODY, (0, 0, 0))
    _put(t, geom.cylinder(0.05, 0.75, 10, "x"), GUN, (0.45, 0.08, 0), shiny=True)
    anims = {
        "Idle": _turret_idle("base"),
        "Move": {},
    }
    return finalize("ra2_soviet_sentry_gun", root, anims)


def build_ra2_soviet_flak_cannon():
    root = Node("base")
    _put(root, geom.frustum((1.25, 1.25), (0.9, 0.9), 0.5), S_DARK, (0, 0.25, 0))
    t = root.add(Node("turret", pos=(0, 0.72, 0)))
    _put(t, geom.box((0.75, 0.4, 0.75)), S_BODY, (0, 0, 0))
    for sgn in (1, -1):
        _put(t, geom.cylinder(0.06, 1.15, 10, "x"), GUN, (0.5, 0.18, sgn * 0.16), (0, 0, 22), shiny=True)
    anims = {
        "Idle": _turret_idle("base"),
        "Move": {},
    }
    return finalize("ra2_soviet_flak_cannon", root, anims)


def build_ra2_soviet_wall():
    root = Node("base")
    _put(root, geom.box((1.5, 1.15, 0.55)), S_DARK, (0, 0.58, 0))
    _put(root, geom.box((1.6, 0.16, 0.65)), S_BODY, (0, 1.22, 0))
    for x in (-0.55, 0, 0.55):
        _put(root, geom.box((0.28, 0.14, 0.14)), S_RED, (x, 1.35, 0))
    anims = {"Idle": {}, "Move": {}}
    return finalize("ra2_soviet_wall", root, anims)


def build_ra2_soviet_mine():
    root = Node("base")
    _put(root, geom.cylinder(0.42, 0.16, 14), S_DARK, (0, 0.08, 0))
    _put(root, geom.uv_sphere(0.2, 10, 6), S_BODY, (0, 0.22, 0), scale=(1, 0.55, 1))
    _put(root, geom.cylinder(0.06, 0.12, 8), S_RED, (0, 0.32, 0))
    anims = {"Idle": {}, "Move": {}}
    return finalize("ra2_soviet_mine", root, anims)


def build_ra2_soviet_terror_drone():
    root = Node("body")
    _put(root, geom.uv_sphere(0.22, 10, 7), S_DARK, (0, 0.55, 0), scale=(1.15, 0.8, 1.0))
    _put(root, geom.uv_sphere(0.1, 8, 6), S_RED, (0.18, 0.55, 0), shiny=True)
    for i, (ang, ln) in enumerate([(40, 0.75), (140, 0.8), (220, 0.8), (320, 0.75)]):
        a = math.radians(ang)
        leg = root.add(Node(f"leg{i}", pos=(0, 0.5, 0), rot=(0, 0, 0)))
        _put(leg, geom.box((ln, 0.06, 0.08)), S_ACC, (ln * 0.5, -0.18, 0), (0, 0, -32))
        _put(leg, geom.box((ln * 0.7, 0.05, 0.07)), S_ACC, (ln * 0.95, -0.55, 0), (0, 0, 28))
        leg.rot[1] = math.degrees(a)
    anims = {
        "Idle": {f"leg{i}": {"ry": [(0, 0), (1.2, 6 if i % 2 else -6), (2.4, 0)]} for i in range(4)},
        "Move": {"body": {"ty": [(0, 0), (0.3, 0.06), (0.6, 0)]}},
    }
    return finalize("ra2_soviet_terror_drone", root, anims, unit_type="air")


def build_ra2_soviet_squid():
    root = Node("body")
    _put(root, geom.uv_sphere(0.55, 12, 8), S_RED, (0, 0.85, 0), scale=(1, 1.15, 1))
    _put(root, geom.uv_sphere(0.22, 10, 7), S_DARK, (0, 1.55, 0), scale=(0.8, 0.7, 0.8))
    for sgn in (1, -1):
        _put(root, geom.uv_sphere(0.08, 8, 6), CRYSTAL, (0.18, 1.6, sgn * 0.16), shiny=True)
    for i in range(6):
        ang = i * 60 + 30          # 30° 相位保证触手集关于 z=0 镜像闭合
        a = math.radians(ang)
        arm = root.add(Node(f"arm{i}", pos=(0, 0.55, 0), rot=(0, math.degrees(a), 0)))
        _put(arm, geom.box((1.15, 0.11, 0.13)), S_RED, (0.55, -0.35, 0), (0, 0, -28))
        _put(arm, geom.box((0.7, 0.08, 0.1)), S_RED, (1.15, -0.85, 0), (0, 0, -18))
    anims = {
        "Idle": {f"arm{i}": {"rz": [(0, -28), (1.5, -36 if min(i, 5 - i) % 2 else -20), (3, -28)]}
                 for i in range(6)},
        "Move": {"body": {"ty": [(0, 0), (1.2, 0.05), (2.4, 0)]}},
    }
    return finalize("ra2_soviet_squid", root, anims, unit_type="sea")


def build_ra2_soviet_typhoon_sub():
    root = Node("body")
    secs = [(1.65, 0.18, 0.18), (1.15, 0.28, 0.28), (0.35, 0.32, 0.32), (-0.55, 0.3, 0.3),
            (-1.25, 0.2, 0.2), (-1.65, 0.08, 0.08)]
    _put(root, _loft(secs, 12), S_DARK)
    _put(root, geom.box((0.55, 0.28, 0.3)), S_BODY, (0.15, 0.42, 0))
    _put(root, geom.cylinder(0.05, 0.45, 8, "y"), STEEL, (0.15, 0.75, 0), shiny=True)
    _put(root, geom.prism([(0, 0), (0.55, 0), (0.4, 0.35), (0, 0.3)], 0.05), S_DARK,
         (-1.55, 0.15, 0), (0, 0, 0))
    anims = {
        "Idle": {"body": {"ty": [(0, 0), (2.8, 0.02), (5.6, 0)]}},
        "Move": {"body": {"ty": [(0, 0), (1.4, 0.03), (2.8, 0)]}},
    }
    return finalize("ra2_soviet_typhoon_sub", root, anims)


def build_ra2_soviet_dreadnought():
    root = Node("root")
    secs = [(-2.15, 0.25, 0.48), (-1.5, 0.3, 0.62), (-0.4, 0.33, 0.7), (0.7, 0.3, 0.62),
            (1.55, 0.22, 0.42), (2.0, 0.1, 0.2)]
    _put(root, _loft(secs, 10), S_BODY, (0, 0.12, 0))
    _put(root, geom.box((1.15, 0.35, 0.65)), S_ACC, (-0.25, 0.78, 0))
    _put(root, geom.box((0.5, 0.42, 0.42)), S_BODY, (-0.45, 1.12, 0))
    _put(root, geom.cylinder(0.03, 0.9, 6, "y"), STEEL, (-0.45, 1.68, 0))
    for x in (0.45, 0.85):
        _put(root, geom.cylinder(0.13, 0.7, 10, "x"), GUN, (x, 1.05, 0), (0, 0, -22), shiny=True)
    anims = {
        "Idle": {"root": {"ty": [(0, 0), (2.4, 0.025), (4.8, 0)]}},
        "Move": {"root": {"ty": [(0, 0), (1.2, 0.035), (2.4, 0)]}},
    }
    return finalize("ra2_soviet_dreadnought", root, anims)


def build_ra2_soviet_sea_scorpion():
    root = Node("root")
    secs = [(-1.05, 0.18, 0.3), (-0.55, 0.22, 0.4), (0.25, 0.22, 0.4), (0.9, 0.14, 0.24)]
    _put(root, _loft(secs, 10), S_BODY, (0, 0.1, 0))
    t = root.add(Node("turret", pos=(-0.1, 0.55, 0)))
    _put(t, geom.box((0.55, 0.32, 0.5)), S_ACC, (0, 0, 0))
    for sgn in (1, -1):
        _put(t, geom.cylinder(0.05, 0.75, 10, "x"), GUN, (0.35, 0.12, sgn * 0.1), (0, 0, 10), shiny=True)
    anims = {
        "Idle": _turret_idle("root"),
        "Move": {"root": {"ty": [(0, 0), (1, 0.03), (2, 0)]}},
    }
    return finalize("ra2_soviet_sea_scorpion", root, anims)


# ---------- 步兵 / 人形 ----------
def build_ra2_allies_dog():
    return _dog("ra2_allies_dog", A_BODY)


def build_ra2_soviet_dog():
    return _dog("ra2_soviet_dog", S_BODY)


def _dog(name, coat):
    """狗（圆润版）：椭球身/圆柱腿 + 分部件 leg_fl/fr/bl/br。"""
    root = Node("body")
    # 身体：长椭球 + 胸腔椭球
    _put(root, geom.uv_sphere(1.0, 14, 10), coat, (0, 0.62, 0), scale=(0.48, 0.215, 0.20))
    _put(root, geom.uv_sphere(1.0, 12, 9), coat, (0.30, 0.64, 0), scale=(0.24, 0.22, 0.19))
    # 颈 + 头 + 吻
    _put(root, geom.uv_sphere(1.0, 12, 9), coat, (0.52, 0.72, 0), scale=(0.16, 0.17, 0.155))
    _put(root, geom.uv_sphere(0.175, 14, 10), coat, (0.78, 0.83, 0))
    _put(root, geom.uv_sphere(1.0, 10, 7), RUBBER, (0.95, 0.75, 0), scale=(0.13, 0.075, 0.075))
    # 耳
    for sgn in (1, -1):
        _put(root, geom.uv_sphere(1.0, 10, 7), coat, (0.72, 1.0, sgn * 0.11),
             (sgn * 18, 0, 0), scale=(0.045, 0.10, 0.055))
    # 尾：圆柱（嵌入臀部）
    _put(root, geom.cylinder(0.038, 0.38, 8), coat, (-0.46, 0.72, 0), (0, 0, -50))
    # 四腿：圆柱分部件（髋/肩关节 y=0.54）
    for side, x, z in (("fl", 0.32, 0.14), ("fr", 0.32, -0.14),
                       ("bl", -0.32, 0.14), ("br", -0.32, -0.14)):
        leg = root.add(Node(f"leg_{side}", pos=(x, 0.54, z)))
        _put(leg, geom.cylinder(0.062, 0.52, 10), coat, (0, -0.26, 0))
        _put(leg, geom.uv_sphere(1.0, 10, 7), RUBBER, (0.035, -0.50, 0), scale=(0.085, 0.05, 0.10))
    anims = {
        "Idle": {"body": {"ty": [(0, 0), (1.2, 0.015), (2.4, 0)]}},
        "Walk": {
            "body": {"ty": [(0, 0), (0.14, 0.05), (0.28, 0)]},
            "leg_fl": {"rx": [(0, 20), (0.14, -20), (0.28, 20)]},
            "leg_br": {"rx": [(0, 20), (0.14, -20), (0.28, 20)]},
            "leg_fr": {"rx": [(0, -20), (0.14, 20), (0.28, -20)]},
            "leg_bl": {"rx": [(0, -20), (0.14, 20), (0.28, -20)]},
        },
        "Fire": {
            "body": {"tx": [(0, 0), (0.1, 0.14), (0.32, 0)]},
            "leg_fl": {"rx": [(0, 0), (0.1, -25), (0.3, 0)]},
            "leg_fr": {"rx": [(0, 0), (0.1, -25), (0.3, 0)]},
        },
    }
    return finalize(name, root, anims)


def build_ra2_allies_gi():
    return _simple_infantry("ra2_allies_gi", (SKIN, GREEN, A_DARK), hat="helmet", gun=True, backpack=True)


def build_ra2_allies_engineer():
    return _simple_infantry("ra2_allies_engineer", (SKIN, ORANGE, A_DARK), hat="hardhat", gun=False,
                            extra=lambda r: _put(r, geom.box((0.12, 0.35, 0.28)), YELLOW, (-0.2, 1.1, 0)) or
                                            _put(r, geom.cylinder(0.03, 0.55, 6, "z"), STEEL, (0.28, 1.05, 0), (0, 0, 25), shiny=True))


def build_ra2_soviet_engineer():
    return _simple_infantry("ra2_soviet_engineer", (SKIN, S_BODY, S_DARK), hat="ushanka", gun=False,
                            extra=lambda r: _put(r, geom.box((0.12, 0.35, 0.28)), S_DARK, (-0.2, 1.1, 0)) or
                                            _put(r, geom.cylinder(0.03, 0.55, 6, "z"), STEEL, (0.28, 1.05, 0), (0, 0, 25), shiny=True))


def build_ra2_allies_paratrooper():
    return _simple_infantry("ra2_allies_paratrooper", (SKIN, GREEN, A_DARK), hat="helmet", gun=True, backpack=True,
                            extra=lambda r: _put(r, geom.uv_sphere(0.28, 10, 7), A_ACC, (-0.32, 1.15, 0), scale=(0.55, 1, 1)))


def build_ra2_soviet_paratrooper():
    return _simple_infantry("ra2_soviet_paratrooper", (SKIN, S_BODY, S_DARK), hat="helmet", gun=True, backpack=True,
                            extra=lambda r: _put(r, geom.uv_sphere(0.28, 10, 7), S_ACC, (-0.32, 1.15, 0), scale=(0.55, 1, 1)))


def build_ra2_allies_seal():
    return _simple_infantry("ra2_allies_seal", (SKIN, GUN, GUN), hat="helmet", gun=True, backpack=True)


def build_ra2_allies_sniper():
    def extra(r):
        _put(r, geom.box((0.95, 0.06, 0.07)), GUN, (0.42, 1.15, 0.1), shiny=True)
        _put(r, geom.cylinder(0.035, 0.22, 8, "y"), GUN, (0.35, 1.28, 0.1), shiny=True)
    return _simple_infantry("ra2_allies_sniper", (SKIN, GREEN, GREEN), hat="helmet", gun=False,
                            backpack=True, extra=extra)


def build_ra2_allies_tanya():
    def extra(r):
        # 金发马尾 + 双枪（贴手） + 露脐装
        _put(r, geom.uv_sphere(0.155, 12, 9), ORANGE, (0, 1.56, 0), scale=(1.05, 1.15, 1.05))
        _put(r, geom.cylinder(0.075, 0.55, 10), ORANGE, (-0.18, 1.35, -0.12), (0, 0, -35))
        _put(r, geom.uv_sphere(1.0, 10, 7), SKIN, (0, 1.18, 0), scale=(0.145, 0.115, 0.105))
        for sgn in (1, -1):
            _put(r, geom.box((0.30, 0.085, 0.075)), GUN, (0.14, 0.88, sgn * 0.26), (0, 0, 12), shiny=True)
            _put(r, geom.box((0.11, 0.15, 0.095)), GUN, (0.06, 0.84, sgn * 0.26))
    return _simple_infantry("ra2_allies_tanya", (SKIN, GUN, A_DARK), hat=None, gun=False, extra=extra)


def build_ra2_soviet_conscript():
    return _simple_infantry("ra2_soviet_conscript", (SKIN, S_BODY, S_DARK), hat="ushanka", gun=True)


def build_ra2_soviet_desolator():
    return _simple_infantry("ra2_soviet_desolator", (_c("9A8A70"), GREEN, GREEN), hat="helmet", gun=True,
                            backpack=True)


def build_ra2_soviet_flak_trooper():
    def extra(r):
        _put(r, geom.cylinder(0.06, 0.7, 8, "x"), GUN, (0.35, 1.15, 0.1), shiny=True)
        _put(r, geom.box((0.2, 0.18, 0.18)), S_ACC, (0.15, 1.28, 0.1))
    return _simple_infantry("ra2_soviet_flak_trooper", (SKIN, S_BODY, S_DARK), hat="helmet", gun=False, extra=extra)


def build_ra2_soviet_tesla_trooper():
    def extra(r):
        _put(r, geom.cylinder(0.04, 0.7, 8, "x"), STEEL, (0.35, 1.15, 0.12), shiny=True)
        _put(r, geom.uv_sphere(0.09, 8, 6), CRYSTAL, (0.72, 1.18, 0.12), shiny=True)
        _put(r, geom.box((0.16, 0.28, 0.2)), A_ACC, (-0.2, 1.15, 0))
    return _simple_infantry("ra2_soviet_tesla_trooper", (SKIN, A_ACC, A_DARK), hat="helmet", gun=False, extra=extra)


def build_ra2_soviet_ivan():
    def extra(r):
        _put(r, geom.cylinder(0.075, 0.16, 10), S_RED, (0.3, 1.18, 0.12), shiny=True)
        _put(r, geom.cylinder(0.02, 0.12, 6, "y"), GUN, (0.3, 1.3, 0.12))
    return _simple_infantry("ra2_soviet_ivan", (SKIN, S_BODY, S_DARK), hat=None, gun=False, extra=extra)


def build_ra2_soviet_boris():
    def extra(r):
        _put(r, geom.box((0.85, 0.08, 0.08)), GUN, (0.35, 1.12, 0.1), shiny=True)
    return _simple_infantry("ra2_soviet_boris", (SKIN, S_BODY, S_DARK), hat="beret", gun=False, extra=extra)


def build_ra2_soviet_yuri():
    def extra(r):
        _put(r, geom.cylinder(0.22, 0.62, 12), _c("4A2A6A"), (0, 0.75, 0))
        _put(r, geom.uv_sphere(0.13, 10, 7), _c("D8C8E8"), (0, 1.52, 0))
        _put(r, geom.cylinder(0.025, 1.15, 6), _c("8A6AC0"), (0.18, 1.15, 0), shiny=True)
        _put(r, geom.uv_sphere(0.09, 8, 6), CRYSTAL, (0.18, 1.78, 0), shiny=True)
    root = _simple_infantry("ra2_soviet_yuri", (SKIN, _c("4A2A6A"), _c("4A2A6A")), hat=None, gun=False, extra=extra)
    return root


# ========================= 注册表 =========================
def _lazy_all():
    """返回 {照片名(不含扩展名): builder}。"""
    table = {}
    for k, v in globals().items():
        if k.startswith("build_") and callable(v):
            name = k[len("build_"):]
            table[name] = v
    return table


RA2_BUILDERS = _lazy_all()
