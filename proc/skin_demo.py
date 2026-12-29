"""P3 演示：骨骼蒙皮（连续蒙皮管 vs 刚性分段管）。

不注册进 `RA2_BUILDERS`：这是对照实验，避免改变 59 个正式单位的计数与 golden。
用法见 `tools/demo_skin.py`。
"""
import math

from . import geom
from .model import Node
from .rts import finalize

OLIVE = (126, 134, 92)
DARK = (58, 60, 52)

BONES = ("b0", "b1", "b2", "b3", "b4")
SEG = 0.5           # 每节骨骼长度
BASE_Y = 0.7        # 管的中心高度
N_SEG = 12          # 截面边数


def _tube_sections(x0=0.0, x1=SEG * (len(BONES) - 1), steps=20, r0=0.17, r1=0.07):
    secs = []
    for k in range(steps + 1):
        t = k / steps
        x = x0 + (x1 - x0) * t
        r = r0 + (r1 - r0) * t
        secs.append((x, 0.0, 0.0, r, r))
    return secs


def _tube_weights(mesh):
    """按顶点 x 在相邻两根骨骼间线性混合（最大 2 影响）。"""
    n = len(BONES)
    out = []
    for (x, _y, _z) in mesh.verts:
        t = (x - 0.0) / SEG
        if t <= 0:
            out.append({BONES[0]: 1.0})
        elif t >= n - 1:
            out.append({BONES[-1]: 1.0})
        else:
            i = int(math.floor(t))
            frac = t - i
            w = {BONES[i]: 1.0 - frac}
            if frac > 0:
                w[BONES[i + 1]] = frac
            out.append(w)
    return out


def _bone_chain(root):
    bones = []
    parent = root
    for i, name in enumerate(BONES):
        pos = (0.0, BASE_Y, 0.0) if i == 0 else (SEG, 0.0, 0.0)
        node = Node(name, pos=pos)
        parent.add(node)
        bones.append(node)
        parent = node
    return bones


def _wave_anim(amp0=8.0, amp_step=5.0):
    """行波：每节骨骼相位递增，首尾关键帧相同（可循环）。"""
    spec = {}
    dur = 2.4
    for i, name in enumerate(BONES[1:], start=1):
        amp = amp0 + amp_step * i
        phase = 0.55 * i
        keys = []
        for k in range(7):
            t = dur * k / 6
            val = amp * math.sin(2 * math.pi * t / dur + phase)
            keys.append((round(t, 3), round(val, 2)))
        spec[name] = {"rz": keys}
    return spec


def _build_tentacle(name, anim, texture=None):
    root = Node("hull")
    base = Node("base_static", pos=(-0.22, 0.42, 0.0))
    base.part(geom.box((0.42, 0.8, 0.5)), DARK)
    root.add(base)
    _bone_chain(root)

    mesh = geom.transformed(geom.loft(_tube_sections(), segments=N_SEG,
                                      ring=None), (0.0, BASE_Y, 0.0))
    weights = _tube_weights(mesh)
    mesh = geom.skinned(mesh, BONES, weights)
    if texture is not None:
        mesh = geom.textured(mesh, texture)
    root.part(mesh, OLIVE if texture is None else (255, 255, 255))

    anims = {"Idle": anim, "Walk": {}, "Fire": {}}
    return finalize(name, root, anims)


def build_demo_tentacle_skinned():
    """连续蒙皮：一根管 + 5 根骨骼 + 逐顶点权重。"""
    return _build_tentacle("ra2_demo_tentacle_skinned", _wave_anim())


def build_demo_tentacle_textured():
    """蒙皮 + 贴图联合：同一根蒙皮管贴程序化迷彩。"""
    return _build_tentacle("ra2_demo_tentacle_textured", _wave_anim(), texture="camo")


def build_demo_tentacle_bend(textured=False):
    """大角度弯折（单关节 120°）：LBS 会"糖纸"塌陷，DQS 保持体积。"""
    anim = {name: {"rz": [(0.0, 0), (1.0, 120 if i == 0 else 0), (2.0, 0)]}
            for i, name in enumerate(BONES[1:])}
    return _build_tentacle("ra2_demo_tentacle_bend_textured" if textured
                           else "ra2_demo_tentacle_bend",
                           anim, texture="camo" if textured else None)


def build_demo_tentacle_rigid():
    """刚性对照：同一根管切成 4 段，每段挂在一根骨骼上（弯曲处会出现折痕/缝）。"""
    root = Node("hull")
    base = Node("base_static", pos=(-0.22, 0.42, 0.0))
    base.part(geom.box((0.42, 0.8, 0.5)), DARK)
    root.add(base)
    bones = _bone_chain(root)

    steps = 5
    for i in range(len(BONES) - 1):
        secs = _tube_sections(i * SEG, (i + 1) * SEG, steps=steps,
                              r0=0.17 + (0.07 - 0.17) * (i / (len(BONES) - 1)),
                              r1=0.17 + (0.07 - 0.17) * ((i + 1) / (len(BONES) - 1)))
        mesh = geom.loft(secs, segments=N_SEG)
        # 每段自身的 x 从 0 开始；骨骼节点已在段起点
        mesh = geom.transformed(mesh, (-i * SEG, 0.0, 0.0))
        bones[i].part(mesh, OLIVE)

    anims = {"Idle": _wave_anim(), "Walk": {}, "Fire": {}}
    return finalize("ra2_demo_tentacle_rigid", root, anims)


DEMO_BUILDERS = {
    "ra2_demo_tentacle_skinned": build_demo_tentacle_skinned,
    "ra2_demo_tentacle_rigid": build_demo_tentacle_rigid,
    "ra2_demo_tentacle_textured": build_demo_tentacle_textured,
    "ra2_demo_tentacle_bend": build_demo_tentacle_bend,
    "ra2_demo_tentacle_bend_textured": lambda: build_demo_tentacle_bend(textured=True),
}
