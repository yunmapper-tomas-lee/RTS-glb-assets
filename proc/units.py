"""6 种 RTS 单位的写实比例程序化造型（参考真实装备，RA2 配色）。

**非 RTS 合规（legacy）**：这 6 个单位保留写实动作名（Move/Run/Bomb/Launch/Land），
不套 Idle/Walk/Fire 三轨与 meta 契约；main.py 只在 --legacy 时导出，
并隔离到 generated/legacy/，避免与 RA2 单位混在一起造成契约误读。

坐标约定：+x 模型前方，y 高度，z 左右；角度为度。
参考原型：M1 坦克 / 德国牧羊犬 / 现代步兵(7.5 头身) / A-6 入侵者 / M198 榴弹炮 / 尼米兹航母。

v4：引入放样体(loft)/多边形拉伸(prism)/任意六面体(hexa) 原语，以及双骨 IK 摆姿。
"""
import math

from . import geom
from .model import Node, Unit, mat_apply, mat_trs

# legacy 动作名里哪些是循环播放（与 RTS 的 Idle/Walk/Move 不是同一套契约）
# 注意含 Walk：gi_soldier 的 Walk 是 1.0 s 的循环步态，与 RA2 的 0.7 s 契约无关但同样循环。
LEGACY_LOOP_ANIMS = frozenset({"Idle", "Walk", "Move", "Run"})


def _legacy_unit(name, root, anims):
    """legacy 出口：不套三轨/meta 契约，只把 loop 集合写进 Unit，供 GLB 与 meta 共用。"""
    return Unit(name, root, anims, loop_anims=LEGACY_LOOP_ANIMS)


def _c(hex_str):
    return tuple(int(hex_str[i:i + 2], 16) for i in (0, 2, 4))


def _put(node, mesh, color, offset=(0, 0, 0), rot=(0, 0, 0), scale=(1, 1, 1), shiny=False):
    node.part(geom.transformed(mesh, offset, rot, scale), color, shiny)
    return node


def _hang(sections, segments=10):
    """把沿 +x 的放样体转成"从节点原点向下垂"的肢体（+x → -y）。"""
    return geom.transformed(geom.loft(sections, segments), rot_deg=(0, 0, -90))


def _aim_rot(dx, dy, dz):
    """让沿 -y 悬垂的肢体（上臂/大腿）指向方向 d，返回 (rx, 0, rz)。"""
    n = math.sqrt(dx * dx + dy * dy + dz * dz)
    dx, dy, dz = dx / n, dy / n, dz / n
    rx = math.degrees(math.asin(max(-1.0, min(1.0, -dz))))
    rz = math.degrees(math.atan2(dx, -dy))
    return [rx, 0.0, rz]


def _aim_x_rot(dx, dy, dz):
    """让"前方为 +x"的物体（枪械）指向方向 d，返回 (0, ry, rz)。"""
    n = math.sqrt(dx * dx + dy * dy + dz * dz)
    dx, dy, dz = dx / n, dy / n, dz / n
    return [0.0, math.degrees(math.asin(max(-1.0, min(1.0, -dz)))), math.degrees(math.atan2(dy, dx))]


def _ik_pose(shoulder, target, l1, l2, pole):
    """双骨 IK（肩→肘→手）。返回 (上段 rot, 下段 rot)，下段 rot 相对上段。
    pole 为肘部朝向提示（如"向外、向下、向后"）。目标超距时肢体沿该方向伸直。
    """
    s, t = shoulder, target
    d = [t[i] - s[i] for i in range(3)]
    dist = math.sqrt(sum(c * c for c in d))
    u = [c / dist for c in d]
    dist = min(dist, (l1 + l2) * 0.999)
    cos_a = (l1 * l1 + dist * dist - l2 * l2) / (2 * l1 * dist)
    a = math.acos(max(-1.0, min(1.0, cos_a)))
    dot = sum(pole[i] * u[i] for i in range(3))
    p = [pole[i] - dot * u[i] for i in range(3)]
    pn = math.sqrt(sum(c * c for c in p)) or 1.0
    p = [c / pn for c in p]
    u1 = [u[i] * math.cos(a) + p[i] * math.sin(a) for i in range(3)]
    e = [s[i] + l1 * u1[i] for i in range(3)]
    v2 = [t[i] - e[i] for i in range(3)]
    n2 = math.sqrt(sum(c * c for c in v2))
    v2 = u1 if n2 > l2 or n2 < 1e-6 else [c / n2 for c in v2]
    r1 = _aim_rot(*u1)
    m = mat_trs((0, 0, 0), r1, (1, 1, 1))
    inv = [[m[j][i] for j in range(4)] for i in range(4)]     # 旋转矩阵的逆 = 转置
    return r1, _aim_rot(*mat_apply(inv, v2))


# ---------- 1. 主战坦克（M1 式：低矮车体、7 对负重轮外露、侧裙、尾舱炮塔、热护套炮管） ----------
def build_grizzly_tank():
    nato = _c("4B5340")
    nato_t = _c("555D48")
    nato_d = _c("3A4234")
    tread = _c("1F1F23")
    rubber = _c("2A2A30")
    steel = _c("8E97A1")
    gun_c = _c("3A4048")
    glass = _c("1E2630")

    root = Node("hull")
    _put(root, geom.frustum((2.95, 1.5), (2.65, 1.22), 0.44), nato, (0, 0.74, 0))
    _put(root, geom.wedge((0.42, 0.44, 1.42)), nato, (1.56, 0.74, 0))              # 首上斜甲
    _put(root, geom.wedge((0.35, 0.44, 1.42)), nato, (-1.58, 0.74, 0), (0, 180, 0))  # 尾部斜甲
    for z in (-0.3, 0.0, 0.3):
        _put(root, geom.box((0.55, 0.02, 0.2)), nato_d, (-1.0, 0.965, z))            # 发动机格栅
    _put(root, geom.cylinder(0.15, 0.05, 14, "y"), nato_d, (1.05, 0.98, 0))          # 驾驶员舱盖
    for sgn in (1, -1):
        _put(root, geom.box((0.12, 0.1, 0.2)), gun_c, (1.72, 0.84, sgn * 0.5))       # 大灯罩
        _put(root, geom.box((0.02, 0.07, 0.14)), glass, (1.79, 0.84, sgn * 0.5), shiny=True)
        _put(root, geom.box((0.3, 0.04, 0.4)), nato_d, (1.72, 0.56, sgn * 0.8))      # 前挡泥板
        # 履带：上下履带段 + 前后诱导轮/主动轮 + 竖直包边；负重轮在两段之间外露
        _put(root, geom.box((3.1, 0.06, 0.36)), tread, (0, 0.6, sgn * 0.8))
        _put(root, geom.box((3.3, 0.06, 0.36)), tread, (0, 0.03, sgn * 0.8))
        _put(root, geom.box((0.06, 0.42, 0.36)), tread, (1.74, 0.24, sgn * 0.8))
        _put(root, geom.box((0.06, 0.42, 0.36)), tread, (-1.74, 0.24, sgn * 0.8))
        _put(root, geom.box((3.2, 0.26, 0.03)), nato, (0, 0.52, sgn * 0.985))        # 侧裙
    for tag, z in (("l", 0.8), ("r", -0.8)):
        for i, x in enumerate((1.2, 0.8, 0.4, 0.0, -0.4, -0.8, -1.2)):
            w = root.add(Node(f"wheel_{tag}{i}", pos=(x, 0.26, z)))
            _put(w, geom.cylinder(0.2, 0.3, 18, "z"), rubber)
            _put(w, geom.cylinder(0.13, 0.32, 14, "z"), nato_d)
            _put(w, geom.box((0.36, 0.04, 0.33)), steel, (0, 0, 0), (0, 0, i * 30))   # 辐条（显出转动）
            _put(w, geom.cylinder(0.07, 0.36, 10, "z"), steel, shiny=True)
        for nm, x in (("idler", 1.6), ("sprocket", -1.6)):
            w = root.add(Node(f"{nm}_{tag}", pos=(x, 0.42, z)))
            _put(w, geom.cylinder(0.17, 0.34, 16, "z"), tread)
            _put(w, geom.cylinder(0.09, 0.38, 10, "z"), steel, shiny=True)
    turret = root.add(Node("turret", pos=(0.05, 0.96, 0)))
    _put(turret, geom.frustum((1.5, 1.3), (1.25, 1.05), 0.5), nato, (0, 0.25, 0))
    _put(turret, geom.wedge((0.55, 0.5, 0.9)), nato_t, (0.95, 0.25, 0))              # 前部斜甲
    _put(turret, geom.box((0.45, 0.36, 1.0)), nato, (-0.95, 0.18, 0))                # 尾舱
    _put(turret, geom.box((0.04, 0.04, 1.0)), nato_d, (-1.2, 0.44, 0))               # 尾舱护栏
    for dz in (0.5, -0.5):
        _put(turret, geom.box((0.45, 0.04, 0.04)), nato_d, (-1.0, 0.44, dz))
    _put(turret, geom.cylinder(0.17, 0.18, 14, "y"), nato_d, (-0.25, 0.58, 0.25))    # 车长塔
    _put(turret, geom.box((0.2, 0.16, 0.2)), nato_d, (0.05, 0.56, 0.25))             # 车长独立热像仪
    _put(turret, geom.box((0.22, 0.16, 0.22)), nato_d, (0.1, 0.56, -0.18))           # 炮长主瞄镜
    _put(turret, geom.box((0.02, 0.1, 0.16)), glass, (0.22, 0.56, -0.18), shiny=True)
    _put(turret, geom.cylinder(0.12, 0.06, 14, "y"), nato_d, (-0.25, 0.54, -0.28))   # 装填手舱盖
    _put(turret, geom.cylinder(0.012, 0.45, 6, "y"), steel, (-0.45, 0.72, 0.0))      # 横风传感器
    _put(turret, geom.cylinder(0.02, 0.4, 8, "y"), gun_c, (-0.12, 0.62, 0.22), (0, 0, -75), shiny=True)  # 高机
    for sgn in (1, -1):
        for dx in (0.0, 0.08, 0.16):
            _put(turret, geom.cylinder(0.025, 0.12, 8, "x"), gun_c, (0.45 + dx, 0.34, sgn * 0.56), shiny=True)
    _put(turret, geom.box((0.22, 0.36, 0.74)), nato_d, (1.18, 0.22, 0))              # 防盾
    antenna = turret.add(Node("antenna", pos=(-0.9, 0.4, 0.42)))
    _put(antenna, geom.cylinder(0.012, 1.0, 6, "y"), gun_c, (0, 0.5, 0))
    barrel = turret.add(Node("barrel", pos=(1.3, 0.22, 0)))
    _put(barrel, geom.cylinder(0.055, 1.9, 14, "x"), gun_c, (0.95, 0, 0), shiny=True)
    _put(barrel, geom.cylinder(0.075, 0.9, 14, "x"), gun_c, (0.75, 0, 0), shiny=True)   # 热护套
    _put(barrel, geom.cylinder(0.085, 0.22, 14, "x"), gun_c, (0.25, 0, 0), shiny=True)  # 抽气装置
    _put(barrel, geom.box((0.06, 0.1, 0.1)), steel, (1.1, 0.1, 0))                     # MRS

    spin = [(0, 0), (0.175, -90), (0.35, -180), (0.525, -270), (0.7, -360)]   # 前进时车轮绕 -z 转
    move = {f"wheel_{tag}{i}": {"rz": spin} for tag in ("l", "r") for i in range(7)}
    for tag in ("l", "r"):
        move[f"idler_{tag}"] = {"rz": spin}
        move[f"sprocket_{tag}"] = {"rz": spin}
    move["hull"] = {"ty": [(0, 0), (0.175, 0.03), (0.35, 0)]}
    move["turret"] = {"ry": [(0, 0), (0.7, 0)]}
    anims = {
        "Idle": {
            "turret": {"ry": [(0, 0), (2, -14), (4, 0)]},
            "barrel": {"rz": [(0, 0), (2, -1.5), (4, 0)]},
            "antenna": {"rz": [(0, 0), (1, 3), (2, -3), (3, 2), (4, 0)]},
        },
        "Move": move,
    }
    return _legacy_unit("grizzly_tank", root, anims)


# ---------- 2. 军犬（德国牧羊犬：放样躯干、黑鞍贴层、分段四肢、三角立耳、刀状尾） ----------
def build_attack_dog():
    fur = _c("8A5A2E")
    fur_d = _c("74481F")
    saddle = _c("2A221C")
    dark = _c("3A2A1E")
    nose = _c("141416")
    brass = _c("C8A040")

    root = Node("body")
    body = [(0.44, 0.58, 0, 0.11, 0.09), (0.33, 0.52, 0, 0.185, 0.12), (0.17, 0.53, 0, 0.17, 0.12),
            (0.02, 0.55, 0, 0.12, 0.095), (-0.15, 0.56, 0, 0.14, 0.11), (-0.31, 0.57, 0, 0.15, 0.125),
            (-0.42, 0.59, 0, 0.10, 0.09)]
    _put(root, geom.loft(body, 12), fur)                                                    # 胸深-腰收-臀阔
    _put(root, geom.loft([(x, cy, cz, ry + 0.008, rz + 0.008) for (x, cy, cz, ry, rz) in body[1:6]],
                         12, arc=(-72, 72)), saddle)                                      # 黑鞍（仅背脊，露出体侧黄褐）
    neck = root.add(Node("neck", pos=(0.38, 0.60, 0), rot=(0, 0, 40)))
    _put(neck, geom.loft([(0, 0, 0, 0.125, 0.105), (0.16, 0, 0, 0.105, 0.09), (0.3, 0.01, 0, 0.085, 0.078)], 12), fur)
    _put(neck, geom.cylinder(0.118, 0.035, 14, "x"), nose, (0.05, 0, 0))                   # 项圈
    _put(neck, geom.uv_sphere(0.018, 8, 5), brass, (0.11, -0.1, 0), shiny=True)            # 铜牌
    head = neck.add(Node("head", pos=(0.33, 0.02, 0), rot=(0, 0, -42)))
    _put(head, geom.uv_sphere(0.105, 12, 8), fur, (0.02, 0.03, 0), scale=(1.15, 0.95, 0.9))
    _put(head, geom.loft([(0.08, 0.0, 0, 0.07, 0.065), (0.2, -0.01, 0, 0.055, 0.05),
                          (0.3, -0.015, 0, 0.042, 0.038)], 10), dark)                      # 渐细长吻
    _put(head, geom.box((0.03, 0.035, 0.045)), nose, (0.31, -0.01, 0))
    for sgn in (1, -1):
        _put(head, geom.uv_sphere(0.017, 8, 5), nose, (0.075, 0.055, sgn * 0.062))         # 眼
        _put(head, geom.prism([(-0.04, 0), (0.04, 0), (0.015, 0.13)], 0.028), dark,
             (0.0, 0.09, sgn * 0.055), (sgn * 15, 0, 0))                                 # 三角立耳（微外张）
    tail = root.add(Node("tail", pos=(-0.42, 0.63, 0), rot=(0, 0, 155)))
    _put(tail, geom.loft([(0, 0, 0, 0.035, 0.035), (0.15, 0, 0, 0.047, 0.047), (0.3, 0, 0, 0.04, 0.04),
                          (0.42, 0, 0, 0.012, 0.012)], 10), dark, (0, 0, 0), (0, 0, 90))  # 刀状蓬尾
    for tag in ("fl", "fr"):
        leg = root.add(Node(f"leg_{tag}", pos=(0.34, 0.52, 0.11 if tag.endswith("l") else -0.11)))
        _put(leg, _hang([(0, 0, 0, 0.075, 0.065), (0.23, 0, 0, 0.06, 0.055), (0.25, -0.01, 0, 0.05, 0.045),
                         (0.48, -0.005, 0, 0.032, 0.032), (0.5, 0, 0, 0.03, 0.03)]), fur)
        _put(leg, geom.box((0.11, 0.045, 0.07)), dark, (0.01, -0.4975, 0))
    for tag in ("rl", "rr"):
        leg = root.add(Node(f"leg_{tag}", pos=(-0.34, 0.545, 0.11 if tag.endswith("l") else -0.11)))
        _put(leg, _hang([(0, 0, 0, 0.1, 0.075), (0.16, 0.02, 0, 0.09, 0.06), (0.25, 0.03, 0, 0.06, 0.045)]), fur)
        shin = leg.add(Node(f"shin_{tag}", pos=(0.03, -0.25, 0), rot=(0, 0, -25)))
        _put(shin, _hang([(0, 0, 0, 0.05, 0.04), (0.14, -0.005, 0, 0.03, 0.03), (0.24, 0, 0, 0.025, 0.025)]), fur_d)
        _put(shin, _hang([(0.24, 0, 0, 0.026, 0.026), (0.3, 0, 0, 0.025, 0.025)]), dark)
        _put(shin, geom.box((0.11, 0.045, 0.07)), dark, (0.01, -0.2925, 0))

    gait_a = [(0, 34), (0.15, 0), (0.3, -34), (0.45, 0), (0.6, 34)]
    gait_b = [(0, -34), (0.15, 0), (0.3, 34), (0.45, 0), (0.6, -34)]
    fold_a = [(0, -10), (0.15, -15), (0.3, -20), (0.45, -50), (0.6, -10)]   # 摆动相收腿、支撑相伸展
    fold_b = [(0, -20), (0.15, -50), (0.3, -10), (0.45, -15), (0.6, -20)]
    anims = {
        "Idle": {
            "tail": {"rz": [(0, 155), (0.5, 150), (1.0, 155), (1.5, 160), (2.0, 155)],
                     "rx": [(0, 12), (0.5, -12), (1.0, 12), (1.5, -12), (2.0, 12)]},
            "head": {"ry": [(0, 0), (0.9, 14), (1.8, -10), (2.4, 0)],
                     "rz": [(0, -42), (1.2, -45), (2.4, -42)]},
            "neck": {"rz": [(0, 40), (1.2, 38), (2.4, 40)]},
        },
        "Run": {
            "leg_fl": {"rz": gait_a}, "leg_rr": {"rz": gait_a},
            "leg_fr": {"rz": gait_b}, "leg_rl": {"rz": gait_b},
            "shin_rr": {"rz": fold_a}, "shin_rl": {"rz": fold_b},
            "body": {"ty": [(0, 0), (0.15, 0.05), (0.3, 0), (0.45, 0.05), (0.6, 0)]},
            "tail": {"rz": [(0, 100), (0.6, 100)],
                     "rx": [(0, 8), (0.15, -8), (0.3, 8), (0.45, -8), (0.6, 8)]},
            "neck": {"rz": [(0, 32), (0.6, 32)]},
            "head": {"rz": [(0, -34), (0.3, -30), (0.6, -34)]},
        },
    }
    return _legacy_unit("attack_dog", root, anims)


# ---------- 3. 现代步兵（7.5 头身放样躯干、双骨 IK 双手握枪低姿戒备、真实步行步态） ----------
def build_gi_soldier():
    uni = _c("55603F")
    uni_d = _c("4A5336")
    vest = _c("3A3D34")
    vest_d = _c("2E3129")
    helm = _c("4A5244")
    skin = _c("D0A884")
    glove = _c("3A3530")
    boot = _c("2A2622")
    gun = _c("2C2E32")
    glass = _c("1E2228")

    root = Node("torso")
    # 躯干（放样：腰细 → 胸阔 → 肩宽 → 颈收）；放样轴 +x 经 rz=90 转为 +y 向上
    _put(root, geom.loft([(0.0, 0, 0, 0.11, 0.15), (0.15, 0, 0, 0.115, 0.165), (0.3, 0, 0, 0.12, 0.19),
                          (0.45, 0, 0, 0.115, 0.22), (0.54, 0, 0, 0.09, 0.17), (0.58, 0, 0, 0.06, 0.08)], 12),
         uni, (0, 0.9, 0), (0, 0, 90))
    _put(root, geom.loft([(0.0, 0, 0, 0.11, 0.16), (0.12, 0, 0, 0.11, 0.15)], 12), uni_d, (0, 0.78, 0), (0, 0, 90))  # 骨盆
    _put(root, geom.loft([(0.1, 0, 0, 0.13, 0.18), (0.28, 0, 0, 0.14, 0.2), (0.42, 0, 0, 0.13, 0.225)], 12),
         vest, (0, 0.9, 0), (0, 0, 90))                                                    # 战术背心
    for z in (-0.08, 0.0, 0.08):
        _put(root, geom.box((0.05, 0.12, 0.06)), vest_d, (0.145, 1.18, z))                 # 弹匣袋
    _put(root, geom.loft([(0.0, 0, 0, 0.1, 0.15), (0.38, 0, 0, 0.09, 0.14)], 8), vest,
         (-0.22, 1.0, 0), (0, 0, 90))                                                     # 背包
    head = root.add(Node("head", pos=(0, 1.47, 0)))
    _put(head, geom.cylinder(0.05, 0.1, 10, "y"), skin, (0, 0.03, 0))
    _put(head, geom.uv_sphere(0.1, 12, 8), skin, (0, 0.15, 0), scale=(1.0, 1.1, 0.95))
    _put(head, geom.uv_sphere(0.125, 14, 8), helm, (0, 0.175, 0), scale=(1.0, 0.72, 1.05))
    for sgn in (1, -1):
        _put(head, geom.cylinder(0.055, 0.03, 10, "z"), helm, (0, 0.11, sgn * 0.105))     # 护耳
    _put(head, geom.box((0.05, 0.03, 0.16)), glass, (0.085, 0.235, 0), shiny=True)       # 盔上风镜

    # 步枪：握把在节点原点，枪口前下 40°（低姿戒备），右手握把、左手托护木（IK 求解）
    grip = (0.17, 1.12, -0.06)
    grot = _aim_x_rot(0.766, -0.643, 0.06)
    g = root.add(Node("gun", pos=grip, rot=grot))
    _put(g, geom.box((0.26, 0.08, 0.05)), gun, (0.06, 0.09, 0))                           # 机匣
    _put(g, geom.box((0.2, 0.06, 0.05)), gun, (0.29, 0.09, 0))                            # 护木
    _put(g, geom.cylinder(0.014, 0.22, 8, "x"), gun, (0.5, 0.1, 0), shiny=True)           # 枪管
    _put(g, geom.box((0.03, 0.05, 0.03)), gun, (0.46, 0.145, 0))                          # 准星
    _put(g, geom.box((0.05, 0.16, 0.04)), gun, (0.08, -0.04, 0), (0, 0, 15))              # 弹匣
    _put(g, geom.box((0.045, 0.11, 0.04)), gun, (0.0, -0.02, 0), (0, 0, -15))             # 握把
    _put(g, geom.box((0.2, 0.07, 0.04)), gun, (-0.17, 0.09, 0))                           # 枪托
    _put(g, geom.box((0.14, 0.04, 0.03)), gun, (0.06, 0.155, 0))                          # 提把/瞄具
    hand_l = mat_apply(mat_trs(grip, grot, (1, 1, 1)), (0.17, 0.03, 0.0))
    l1, l2 = 0.29, 0.28
    for tag, sh, hand, pole in (("l", (0, 1.40, 0.21), hand_l, (-0.3, -0.6, 0.8)),
                                ("r", (0, 1.40, -0.21), grip, (-0.5, -0.3, -0.8))):
        r1, r2 = _ik_pose(sh, hand, l1, l2, pole)
        arm = root.add(Node(f"arm_{tag}", pos=sh, rot=r1))
        _put(arm, geom.uv_sphere(0.065, 10, 6), vest, (0, 0.01, 0))                       # 肩垫
        _put(arm, _hang([(0, 0, 0, 0.055, 0.055), (l1, 0, 0, 0.045, 0.045)]), uni)
        fore = arm.add(Node(f"forearm_{tag}", pos=(0, -l1, 0), rot=r2))
        _put(fore, _hang([(0, 0, 0, 0.046, 0.046), (0.2, 0, 0, 0.038, 0.038), (l2 - 0.05, 0, 0, 0.033, 0.033)]), uni)
        _put(fore, geom.uv_sphere(0.05, 8, 5), glove, (0, -l2, 0))
    for tag, z in (("l", 0.1), ("r", -0.1)):
        leg = root.add(Node(f"thigh_{tag}", pos=(0, 0.9, z)))
        _put(leg, _hang([(0, 0, 0, 0.09, 0.085), (0.42, 0, 0, 0.062, 0.06)]), uni)
        _put(leg, geom.box((0.05, 0.1, 0.11)), vest, (0.075, -0.38, 0))                   # 护膝
        shin = leg.add(Node(f"shin_{tag}", pos=(0, -0.42, 0)))
        _put(shin, _hang([(0, 0, 0, 0.068, 0.062), (0.14, -0.005, 0, 0.062, 0.058), (0.4, 0, 0, 0.045, 0.045)]), uni_d)
        _put(shin, geom.box((0.24, 0.11, 0.14)), boot, (0.04, -0.425, 0))

    # 步态：脚跟着地时膝近伸直，蹬离时膝屈曲；两腿相差半个周期
    thigh_f = [(0, -15), (0.25, 2), (0.5, 20), (0.75, 4), (1.0, -15)]
    knee_f = [(0, -25), (0.25, -45), (0.5, -8), (0.75, -12), (1.0, -25)]
    thigh_b = [(0, 20), (0.25, 4), (0.5, -15), (0.75, 2), (1.0, 20)]
    knee_b = [(0, -8), (0.25, -12), (0.5, -25), (0.75, -45), (1.0, -8)]
    anims = {
        "Idle": {
            "torso": {"s": [(0, 1.0), (1.2, 1.012), (2.4, 1.0)]},
            "head": {"ry": [(0, 0), (1.0, 16), (2.0, -10), (2.4, 0)]},
            "gun": {"rz": [(0, -40), (1.2, -41.5), (2.4, -40)]},
        },
        "Walk": {
            "thigh_l": {"rz": thigh_f}, "shin_l": {"rz": knee_f},
            "thigh_r": {"rz": thigh_b}, "shin_r": {"rz": knee_b},
            "torso": {"ty": [(0, -0.03), (0.25, 0.01), (0.5, -0.03), (0.75, 0.01), (1.0, -0.03)],
                      "ry": [(0, 3), (0.5, -3), (1.0, 3)],
                      "rz": [(0, 1.5), (0.5, -1.5), (1.0, 1.5)]},
            "head": {"ry": [(0, -3), (0.5, 3), (1.0, -3)]},
        },
    }
    return _legacy_unit("gi_soldier", root, anims)


def _bomb_mesh():
    return geom.transformed(geom.uv_sphere(0.1, 10, 6), scale=(1, 2.2, 1), rot_deg=(0, 0, 90))


# ---------- 4. 舰载攻击机（A-6 式：放样机身、钝圆机头、并列双座舱、后掠梯形翼、翼下挂弹） ----------
def build_intruder():
    grey = _c("7A838D")
    grey_d = _c("5A626B")
    glass = _c("2E3F4E")
    dark = _c("1C1C20")
    bomb_c = _c("4A4F3A")

    root = Node("fuselage")
    _put(root, geom.loft([(1.45, 0.85, 0, 0.07, 0.07), (1.38, 0.85, 0, 0.15, 0.15), (1.2, 0.85, 0, 0.22, 0.22),
                          (0.95, 0.85, 0, 0.265, 0.265), (0.5, 0.85, 0, 0.28, 0.28), (-0.1, 0.85, 0, 0.27, 0.27),
                          (-0.7, 0.88, 0, 0.23, 0.23), (-1.2, 0.9, 0, 0.17, 0.17), (-1.55, 0.9, 0, 0.115, 0.115)], 14), grey)
    _put(root, geom.cylinder(0.13, 0.1, 14, "x"), dark, (-1.58, 0.9, 0))                  # 尾喷口
    _put(root, geom.loft([(1.0, 1.08, 0, 0.04, 0.08), (0.82, 1.12, 0, 0.1, 0.16), (0.45, 1.12, 0, 0.11, 0.17),
                          (0.15, 1.09, 0, 0.06, 0.14)], 12), glass, shiny=True)         # 并列双座舱盖
    for sgn in (1, -1):
        _put(root, geom.box((0.8, 0.2, 0.14)), grey_d, (0.3, 0.74, sgn * 0.3))            # 两侧进气道
        _put(root, geom.box((0.03, 0.16, 0.11)), dark, (0.71, 0.74, sgn * 0.3))
    wing = root.add(Node("wing"))
    wing_r = geom.hexa([(-0.7, 0.815, -1.45), (-0.3, 0.815, -1.45), (0.75, 0.78, 0), (-0.3, 0.78, 0),
                        (-0.7, 0.855, -1.45), (-0.3, 0.855, -1.45), (0.75, 0.92, 0), (-0.3, 0.92, 0)])
    _put(wing, wing_r, grey)
    _put(wing, geom.mirrored_z(wing_r), grey)                                            # 后掠梯形翼（根厚尖薄）
    stab_r = geom.hexa([(-1.62, 0.92, -0.62), (-1.38, 0.92, -0.62), (-1.1, 0.92, 0), (-1.5, 0.92, 0),
                        (-1.62, 0.96, -0.62), (-1.38, 0.96, -0.62), (-1.1, 0.98, 0), (-1.5, 0.98, 0)])
    _put(root, stab_r, grey)
    _put(root, geom.mirrored_z(stab_r), grey)                                            # 平尾
    _put(root, geom.prism([(-1.55, 0.98), (-1.05, 0.98), (-1.33, 1.62), (-1.58, 1.62)], 0.05), grey)  # 垂尾
    for pz, cx in ((1.0, -0.27), (-1.0, -0.27), (0.5, -0.03), (-0.5, -0.03)):
        _put(wing, geom.box((0.3, 0.1, 0.06)), grey_d, (cx, 0.73, pz))                   # 挂架
        if abs(pz) > 0.75:
            _put(wing, _bomb_mesh(), bomb_c, (cx, 0.62, pz))                             # 静态挂弹
    for k, pz, cx in ((0, 0.5, -0.03), (1, -0.5, -0.03)):
        b = wing.add(Node(f"bomb_{k}", pos=(cx, 0.62, pz)))
        _put(b, _bomb_mesh(), bomb_c, shiny=True)

    anims = {
        "Idle": {
            "fuselage": {"ty": [(0, 0), (2, 0.1), (4, 0)]},
            "wing": {"rx": [(0, 0), (2, 1.5), (4, 0)]},
        },
        "Bomb": {
            "bomb_0": {
                "s": [(0, 1.0), (0.4, 1.0), (1.7, 1.0), (1.8, 0.001), (2.6, 0.001)],
                "ty": [(0, 0), (0.4, 0), (1.7, -2.2)], "tx": [(0, 0), (0.4, 0), (1.7, 1.0)],
            },
            "bomb_1": {
                "s": [(0, 1.0), (0.9, 1.0), (2.2, 1.0), (2.3, 0.001), (2.6, 0.001)],
                "ty": [(0, 0), (0.9, 0), (2.2, -2.2)], "tx": [(0, 0), (0.9, 0), (2.2, 1.0)],
            },
            "fuselage": {"rz": [(0, 0), (0.4, 0), (0.7, -2.5), (1.2, 0), (2.6, 0)],
                         "ty": [(0, 0), (2.6, 0)]},
        },
    }
    return _legacy_unit("intruder", root, anims)


# ---------- 5. 155mm 榴弹炮（M198 式：箱型大架、大型炮盾、常仰角身管、辐条大轮、驻锄） ----------
def build_howitzer():
    green = _c("4E5A3D")
    dark = _c("343D2A")
    steel = _c("4A5058")
    rubber = _c("1E1E22")

    root = Node("carriage")
    _put(root, geom.cylinder(0.55, 0.04, 16, "y"), dark, (0.3, 0.02, 0))                  # 射击座盘
    _put(root, geom.box((0.75, 0.22, 1.05)), green, (0.3, 0.52, 0))                       # 下架
    for sgn in (1, -1):
        _put(root, geom.cylinder(0.05, 0.5, 10, "y"), steel, (0.12, 0.86, sgn * 0.2), (0, 0, 32), shiny=True)  # 平衡机
    for tag, sgn in (("l", 1), ("r", -1)):
        tr = root.add(Node(f"trail_{tag}", pos=(0.0, 0.42, sgn * 0.2), rot=(0, sgn * -20, 0)))
        _put(tr, geom.frustum((0.24, 0.3), (0.18, 0.22), 1.9), dark, (-1.0, 0, 0), (0, 0, 90))  # 箱型大架
        _put(tr, geom.box((0.15, 0.35, 0.4)), dark, (-1.95, -0.05, 0))                   # 驻锄
        _put(tr, geom.box((0.3, 0.08, 0.45)), dark, (-1.9, -0.2, 0))
        _put(tr, geom.box((0.5, 0.1, 0.34)), dark, (-0.6, 0.0, 0))                       # 加强节
        wl = root.add(Node(f"wheel_{tag}", pos=(0.45, 0.4, sgn * 0.62)))
        _put(wl, geom.cylinder(0.4, 0.22, 20, "z"), rubber)
        _put(wl, geom.cylinder(0.3, 0.24, 16, "z"), dark)
        _put(wl, geom.cylinder(0.14, 0.26, 12, "z"), steel, shiny=True)
        for ang in (0, 60, 120):
            _put(wl, geom.box((0.6, 0.06, 0.26)), steel, (0, 0, 0), (0, 0, ang))
    for sgn in (1, -1):
        _put(root, geom.cylinder(0.12, 0.04, 14, "z"), steel, (-0.05, 0.75, sgn * 0.5), shiny=True)  # 手轮
    barrel = root.add(Node("barrel", pos=(0.3, 0.95, 0), rot=(0, 0, 14)))
    _put(barrel, geom.box((0.08, 0.5, 1.5)), green, (0.2, -0.1, 0))                       # 炮盾下段
    _put(barrel, geom.box((0.08, 0.42, 1.2)), green, (0.17, 0.35, 0))                     # 炮盾上段
    _put(barrel, geom.cylinder(0.13, 0.5, 14, "x"), green, (0.0, 0, 0))                   # 摇架
    _put(barrel, geom.cylinder(0.075, 2.6, 16, "x"), steel, (1.2, 0, 0), shiny=True)      # 身管
    _put(barrel, geom.cylinder(0.1, 0.3, 14, "x"), steel, (1.35, 0, 0), shiny=True)       # 抽气装置
    _put(barrel, geom.cylinder(0.12, 0.38, 14, "x"), steel, (2.6, 0, 0), shiny=True)      # 制退器
    for sgn in (1, -1):
        _put(barrel, geom.box((0.25, 0.14, 0.1)), steel, (2.6, 0, sgn * 0.1))             # 侧排气孔
    shell = barrel.add(Node("shell", pos=(2.5, 0, 0), scale=(0.001, 0.001, 0.001)))
    _put(shell, geom.cylinder(0.075, 0.5, 12, "x"), _c("8A7330"), shiny=True)
    _put(shell, geom.wedge((0.18, 0.15, 0.15)), _c("6B5A2E"), (0.33, 0, 0))
    flash = barrel.add(Node("flash", pos=(3.0, 0, 0), scale=(0.001, 0.001, 0.001)))
    _put(flash, geom.uv_sphere(0.32, 10, 6), _c("E8C840"))

    anims = {
        "Idle": {
            "barrel": {"rz": [(0, 14), (1.5, 17), (3, 14)]},
        },
        "Fire": {
            "barrel": {"rz": [(0, 14), (0.15, 14)], "tx": [(0, 0), (0.15, -0.3), (1.0, 0), (2.2, 0)]},
            "shell": {"s": [(0, 0.001), (0.12, 0.001), (0.2, 1.0), (1.5, 0.8), (1.7, 0.001), (2.2, 0.001)],
                      "tx": [(0, 0), (0.2, 0), (1.5, 3.0), (1.7, 3.4)]},
            "flash": {"s": [(0, 0.001), (0.1, 0.001), (0.16, 1.7), (0.45, 1.0), (0.65, 0.001), (2.2, 0.001)]},
            "carriage": {"ry": [(0, 0), (0.15, -1.4), (1.0, 0), (2.2, 0)]},
        },
    }
    return _legacy_unit("howitzer", root, anims)


# ---------- 6. 核动力航母（尼米兹式：外飘甲板、左舷斜角甲板、右舷舰岛、弹射器轨道、多机停放） ----------
def _mini_plane(parent, name, pos, plane_c, glass, yaw=0.0):
    """舰载机（机身/座舱/后掠主翼/平尾/垂尾），几何整体缩放，返回飞机根节点。"""
    p = parent.add(Node(name, pos=pos, rot=(0, yaw, 0)))
    k = 0.78
    fus = geom.loft([(0.42, 0.06, 0, 0.02, 0.02), (0.34, 0.06, 0, 0.045, 0.042), (0.2, 0.06, 0, 0.05, 0.048),
                     (-0.1, 0.06, 0, 0.05, 0.048), (-0.36, 0.07, 0, 0.03, 0.03)], 10)
    w = geom.hexa([(-0.2, 0.045, -0.3), (0.05, 0.045, -0.3), (0.12, 0.045, 0), (-0.14, 0.045, 0),
                   (-0.2, 0.06, -0.3), (0.05, 0.06, -0.3), (0.12, 0.07, 0), (-0.14, 0.07, 0)])
    s = geom.hexa([(-0.4, 0.06, -0.13), (-0.3, 0.06, -0.13), (-0.26, 0.06, 0), (-0.38, 0.06, 0),
                   (-0.4, 0.07, -0.13), (-0.3, 0.07, -0.13), (-0.26, 0.075, 0), (-0.38, 0.075, 0)])
    body = geom.merge([fus, w, geom.mirrored_z(w), s, geom.mirrored_z(s),
                       geom.prism([(-0.42, 0.07), (-0.28, 0.07), (-0.36, 0.18), (-0.44, 0.18)], 0.015)])
    _put(p, body, plane_c, scale=(k, k, k))
    _put(p, geom.uv_sphere(0.05, 10, 6), glass, (0.12 * k, 0.1 * k, 0), scale=(1.6 * k, 0.6 * k, 0.8 * k), shiny=True)
    return p


def build_carrier():
    hull_c = _c("6A737C")
    deck_c = _c("3C434D")
    deck_l = _c("454C57")
    island_c = _c("767F88")
    white = _c("D8D8D8")
    yellow = _c("D8B040")
    below = _c("5A2E28")
    dark = _c("2A3038")
    plane_c = _c("8A94A0")
    glass = _c("2E3F4E")

    root = Node("hull")
    _put(root, geom.frustum((9.0, 2.3), (9.6, 2.7), 1.0), hull_c, (0, 0.75, 0))           # 舰体
    _put(root, geom.box((8.8, 0.5, 2.1)), below, (0, 0.1, 0))                              # 水线以下
    _put(root, geom.wedge((1.2, 1.0, 2.5)), hull_c, (5.1, 0.75, 0))                        # 舰艏
    _put(root, geom.uv_sphere(0.45, 12, 6), below, (5.3, 0.1, 0), scale=(1.6, 0.5, 0.8))   # 球鼻艏
    deck = root.add(Node("deck", pos=(0.2, 1.35, 0)))
    _put(deck, geom.box((10.2, 0.12, 3.0)), deck_c)                                        # 外飘甲板
    # 斜角甲板：自舰艉偏左舷，向舰艏以 6° 收向中线
    ang = deck.add(Node("angled", pos=(0.5, 0.07, 0.275), rot=(0, 6, 0)))
    _put(ang, geom.box((9.0, 0.015, 0.9)), deck_l)
    for i in range(8):
        _put(ang, geom.box((0.45, 0.02, 0.05)), yellow, (-4.0 + i * 1.05, 0.015, 0))      # 中线虚线
    for dz in (0.44, -0.44):
        _put(ang, geom.box((9.0, 0.02, 0.04)), white, (0, 0.015, dz))                     # 白色边线
    for cz in (-0.55, 0.15):                                                               # 舰艏弹射器轨道
        _put(deck, geom.box((6.2, 0.02, 0.04)), dark, (1.7, 0.07, cz))
    for dz in (-0.8, -0.3):                                                                # 舰艏着舰标线
        _put(deck, geom.box((1.2, 0.02, 0.04)), white, (4.2, 0.075, dz))
    for ex, ez in ((-1.6, -1.25), (2.6, -1.25), (-3.2, 1.25)):                             # 舷侧升降机
        _put(deck, geom.box((1.0, 0.03, 0.5)), deck_l, (ex, 0.075, ez))
    island = root.add(Node("island", pos=(1.0, 1.41, -1.05)))                             # 右舷舰岛
    _put(island, geom.frustum((1.5, 0.5), (1.3, 0.42), 0.9), island_c, (0, 0.45, 0))
    _put(island, geom.frustum((1.2, 0.5), (1.0, 0.42), 0.35), _c("D0D8E0"), (0, 1.05, 0))  # 舰桥
    _put(island, geom.box((1.1, 0.08, 0.44)), glass, (0, 1.08, 0), shiny=True)             # 舰桥窗
    _put(island, geom.box((0.4, 0.6, 0.35)), _c("2A2F36"), (-0.5, 1.5, 0))                 # 烟囱
    _put(island, geom.uv_sphere(0.1, 10, 6), _c("D8DEE6"), (0.45, 1.3, 0))                 # 卫星天线罩
    mast = island.add(Node("mast", pos=(0.2, 1.6, 0)))
    _put(mast, geom.cylinder(0.03, 0.7, 8, "y"), _c("3A4048"), (0, 0.35, 0))
    radar = mast.add(Node("radar", pos=(0, 0.75, 0)))
    _put(radar, geom.box((0.05, 0.22, 0.55)), _c("3A4048"), shiny=True)                    # 旋转平板雷达
    # 弹射位飞机 + 舷侧斜向停放
    _mini_plane(deck, "plane", (-1.4, 0.12, -0.55), plane_c, glass)
    for k, (px, pz, yaw) in enumerate(((-3.4, -1.0, 35), (-2.6, -1.05, 35), (3.6, 1.0, -40), (4.4, -1.0, 40))):
        _mini_plane(deck, f"parked_{k}", (px, 0.12, pz), plane_c, glass, yaw)

    anims = {
        "Idle": {
            "hull": {"ty": [(0, 0), (2.5, 0.06), (5, 0)], "rx": [(0, 0), (2.5, 0.6), (5, 0)]},
            "radar": {"ry": [(0, 0), (1.0, 120), (2.0, 240), (3.0, 360)]},
        },
        "Launch": {
            "plane": {"tx": [(0, -1.4), (0.6, -1.0), (1.6, 2.0), (3.0, 6.2)],
                      "ty": [(0, 0.12), (0.9, 0.12), (1.8, 0.9), (3.0, 2.6)],
                      "s": [(0, 1.0), (1.5, 0.9), (3.0, 0.3)]},
            "hull": {"ty": [(0, 0), (1.5, -0.04), (3.0, 0)]},
        },
        "Land": {
            "plane": {"tx": [(0, 6.2), (1.4, 2.0), (2.4, -1.0), (3.0, -1.4)],
                      "ty": [(0, 2.6), (1.2, 0.9), (2.2, 0.12), (3.0, 0.12)],
                      "s": [(0, 0.3), (1.5, 0.9), (3.0, 1.0)]},
            "hull": {"ty": [(0, 0), (1.5, 0.04), (3.0, 0)]},
        },
    }
    return _legacy_unit("carrier", root, anims)


BUILDERS = {
    "grizzly_tank": build_grizzly_tank,
    "attack_dog": build_attack_dog,
    "gi_soldier": build_gi_soldier,
    "intruder": build_intruder,
    "howitzer": build_howitzer,
    "carrier": build_carrier,
}
