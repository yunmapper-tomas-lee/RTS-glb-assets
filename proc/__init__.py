"""程序化 RTS 单位生成器：模型 → GLB（节点动画）+ 8/16/32 方向 sprite。

## 坐标与尺度
- y-up，+x 为模型前方，1 单位（格）≈ 1 米；glTF 直接以此为米。
- yaw=0 为前方（+x）；yaw 增大 = 俯视顺时针（render_dirs 的 k·360/dirs）。
- z 为左右轴：+z 是模型左侧（面向 +x 时）；wheel_l* 在 +z、wheel_r* 在 -z。

## RTS 接入约定（glb.py / build_ra2.py 保证）
- 动画三轨：Idle / Walk / Fire；空轨（建筑 Walk）不导出 clip。
- 节点命名：wheel_*（wheel_l0…/wheel_r0…/wheel_idler_l/…）、turret、barrel（多管 barrel1/barrel-1）。
- 步兵分部件 leg_l/leg_r/arm_l/arm_r；狗 leg_fl/fr/bl/br。
- 动画 extras：loop（Idle/Walk=true, Fire=false）、Walk 的 cycleDistance（每循环位移·格）。
- 根 extras（Unit.meta）：unitType（infantry/dog/tracked/wheeled/air/sea/building）、
  speed（建议移速·格/秒）、walkCycleDistance。
- 播放速率换算：rate = speed / (cycleDistance / duration)；Walk 全通道统一 0.7s/循环。
- 炮塔朝向由引擎控制：Idle 不驱动 turret（引擎索敌转塔不被打架）。

## sprite 约定（render.py / main.py）
- RGBA 透明底；sprites/<单位>/dir_<k>.png 与 <单位>_sheet.png；
  sprites/<单位>/meta.json 含与 GLB 同源的 unit.meta + 帧信息。
- 32 向取偶数下标即 16 向、再取偶数即 8 向，三层密度同源。

## 几何（geom.py）
- box/cylinder/frustum/wedge/uv_sphere/loft/prism/hexa + mirrored_z/transformed/merge；
  prism 的多边形须为凸（fan 三角化假设凸面）。
- GLB 顶点：POSITION/NORMAL（auto-smooth 30°）/TEXCOORD_0（三平面 UV_SCALE=0.5）/COLOR_0（albedo）。
"""
