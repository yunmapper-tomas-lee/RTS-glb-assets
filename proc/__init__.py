"""程序化 RTS 单位生成器：模型 → GLB（节点动画）+ 4/8/16/32/64 方向 sprite。

## 坐标与尺度
- y-up，+x 为模型前方，1 单位（格）≈ 1 米；glTF 直接以此为米。
- yaw=0 为前方（+x）；yaw 增大 = 俯视顺时针（render_dirs 的 k·360/dirs）。
- z 为左右轴：+z 是模型左侧（面向 +x 时）；wheel_l* 在 +z、wheel_r* 在 -z。

## RTS 接入约定（rts.py 统一保证；glb.py / build_ra2.py 校验）
- 动画三轨：Idle / Walk / Fire；空轨（建筑 Walk）不导出 clip；Walk 统一 0.7 s/循环。
- 节点命名：wheel_*（wheel_l0…/wheel_r0…/wheel_idler_l/…）、turret、barrel（多管 barrel1/barrel-1）。
- 步兵分部件 leg_l/leg_r/arm_l/arm_r；狗 leg_fl/fr/bl/br。
- 动画 extras：loop（Idle/Walk=true, Fire=false）、Walk 的 cycleDistance（每循环位移·格）。
- 根 extras（Unit.meta）：unitType（infantry/dog/tracked/wheeled/air/sea/building）、
  speed（建议移速·格/秒）、walkCycleDistance。类型推断不准时用 finalize(unit_type=...) 覆盖。
- 播放速率换算：rate = speed / (cycleDistance / duration)。
- 炮塔朝向由引擎控制：Idle 不驱动 turret（引擎索敌转塔不被打架）。
- legacy 6 个写实单位不套这套契约：只在 --legacy 时导出到 generated/legacy/。

## sprite 约定（render.py / main.py）
- RGBA 透明底；sprites/<单位>/dir_<k>.png 与 <单位>_sheet.png；
  sprites/<单位>/meta.json 含与 GLB 同源的 unit.meta + 帧信息（rtsCompliant 标记是否合规）。
- 方向数只取 2 的幂（4/8/16/32/64）：高档位取偶数下标即低档位，四种密度同源。
- render_dirs 先求全部方向的并集视窗，再逐方向绘制：换向时模型缩放不跳。

## 几何（geom.py）
- box/cylinder/frustum/wedge/uv_sphere/loft/prism/hexa + mirrored_z/transformed/merge；
  prism 的多边形须为凸（fan 三角化假设凸面）。
- 面法线 / 朝外校准 / fan 三角化只有一份实现（geom.iter_faces），GLB 与 sprite 共用。
- GLB 顶点：POSITION/NORMAL（auto-smooth 30°）/TEXCOORD_0（三平面 UV_SCALE=0.5）/COLOR_0（albedo）。

## 贴图（P1，texture.py）
- `geom.textured(mesh, "camo")` 给 mesh 挂程序化贴图；`uv_mode="triplanar"`（平铺）或 `"decal"`（0..1 贴花）。
- `glb.py` 把 PNG 内嵌为 images/textures/samplers，按 (shiny, texture, wrap) 派生材质与 primitive；
  无贴图单位不写这些数组（产物字节与重构前一致）。
- `render.py` 对带贴图面走 numpy 光栅（`_draw_textured`：z-buffer + 双线性/mipmap + 描边），无贴图面仍走原 painter。
- 演示：`python tools/demo_textured.py` → `generated/demo_textured/`。

## 蒙皮（P3）
- 骨骼就是普通 `Node`（父节点 = 骨骼父级，TRS = 绑定姿势，动画通道照旧）。
- `geom.skinned(mesh, joints, weights)` 挂逐顶点权重（自动归一化，导出取前 4 影响）。
- `glb.py` 写 `skins[{joints, inverseBindMatrices, skeleton}]` + `JOINTS_0/WEIGHTS_0`；
  蒙皮 mesh 必须挂在身份 TRS 节点（glTF 忽略该节点 transform）。
- `render.py` 的 `_world_parts` 做 CPU LBS：`v' = Σ w · current(bone) × inverse(bind(bone)) · v`。
- 演示：`python tools/demo_skin.py` → `generated/skin_demo/`（连续蒙皮 vs 刚性分段）。
- 落地：`proc/skinned_units.py` 在 GI/狗 上做"刚性躯干 + 蒙皮四肢"变体（含枪 `grip_*` 挂点、
  `hand_*`+`finger_*` 骨、平底脚掌双点）；`proc/skinned_squid.py` 做 squid 三段触手蒙皮
  （均不注册进 59 单位）；`python tools/demo_skinned_units.py` → `generated/skinned_units/`。

## 蒙皮质量（P3.5）
- `proc/skinning.py`：向量化 LBS / DQS；sprite 可 `skinning_mode="dqs"`（GLB 仍只导出 LBS）。
- `proc/ik.py`：两骨骼解析 IK + 脚部贴地烘焙（GI/狗变体默认开启）。
- 蒙皮 UV 锚在绑定姿势（`_world_parts` 返回 `uv_verts`），贴图不随形变滑动。
- `render_dirs/anim_strip(..., jobs=N)` 与 CLI `--jobs N` 多进程出图，结果与单进程逐字节一致。
- 演示：`python tools/demo_p35.py` → `generated/p35/`。

## 校验与测试
- build_glb / verify_glb 用 GLBError + _require 报错（不是 assert），python -O 不会阉割门禁。
- 测试：python -m unittest discover -s tests -t .（或 pytest）；golden 哈希在 tests/golden/。
"""
