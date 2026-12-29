# redelert-assets

程序化 RTS 单位资产管线：**一份 `Unit` 模型 → 顶点色 GLB（节点动画）+ 4/8/16/32/64 方向 sprite + RTS 元数据**。
零第三方 3D 依赖（纯 Python 手写 weld / GLB 打包 / 斜轴 painter），输出确定性字节，可做二进制回归。

- 59 个 RA2 风格单位（`ra2_*`）+ 6 个写实比例 legacy 单位（非 RTS 合规，隔离输出）
- GLB 2.0：POSITION / NORMAL / TEXCOORD_0 / COLOR_0，节点 TRS + 三轨动画（Idle/Walk/Fire）
- sprite：RGBA 透明底、RGB bleed 防暗边、共享视窗锁定；32→16→8→4 取偶数下标同源

完整技术文档见 **[proc/docs/README.md](proc/docs/README.md)**（架构、坐标契约、几何原语、GLB 导出、渲染器、单位库、CLI、扩展与验收）。

## 快速开始

```powershell
# 依赖：Python ≥ 3.10、Pillow、numpy（见 pyproject.toml）
pip install -e ".[dev]"          # 可选；不装也能直接跑

python -m proc.build_ra2         # 只出 59 个 RA2 GLB（带 RTS 合规门禁）→ generated/glb/
python -m proc.main              # 全量：GLB + 32 向 sprite + meta.json（较慢）
python -m proc.main ra2_allies_grizzly --dirs 16 --anim   # 单个单位 + 动画序列图
python -m proc.main --legacy     # 追加 6 个 legacy 单位 → generated/legacy/
python -m proc.check_symmetry    # z 镜像对称审计

python -m unittest discover -s tests -t .   # 111 个测试（零第三方依赖；兼容 pytest）
```

## 仓库结构

```
proc/                 生成器源码（纯 Python）
  rts.py              RTS 契约唯一实现：三轨 / Walk 归一 / Fire 自动 / meta 推断与覆盖
  model.py            Node/Unit、矩阵与四元数、动画采样、anim_extras
  geom.py             8 个几何原语 + 变换/镜像/合并 + 共享面法线内核
  glb.py              手写 GLB 导出与 verify_glb 门禁（GLBError，python -O 下仍生效；P1 内嵌贴图）
  texture.py          P1：程序化贴图（迷彩/金属/橡胶/玻璃/编号贴花）+ 共享 UV 投影
  render.py           斜轴软光栅 painter（共享视窗 + RGB bleed；贴图面 z-buffer + mipmap/双线性）
  textured_demo.py    P1 对照演示单位（同一 grizzly 几何 + 贴图，不注册进 59 单位）
  skin_demo.py        P3 对照演示：连续蒙皮管 vs 刚性分段（不注册进 59 单位）
  skinned_units.py    P3 落地：GI/狗 的"刚性躯干 + 蒙皮四肢"变体（不注册进 59 单位）
  skinned_squid.py    P3.6：squid 6 条触手蒙皮（不注册进 59 单位）
  skinning.py         P3.5：向量化 LBS / DQS 蒙皮；ik.py：两骨骼解析 IK
  ra2_units.py        59 个 RA2 单位
  units.py            6 个 legacy 写实单位
  main.py / build_ra2.py / check_symmetry.py   三个入口
  docs/               技术文档（从 README.md 开始）
tests/                111 个 unittest + tests/golden/glb_sha256.json 二进制基线
generated/            产物：glb/（59 RA2）、sprites/、anim/；legacy/ 下是 6 个 legacy
tools/validate_glb.mjs  可选 Khronos glTF-Validator 外部校验（node，不进入运行依赖）
tools/demo_textured.py  P1 对照：生成带贴图 GLB + plain/textured 对照图
tools/demo_skin.py      P3 对照：生成蒙皮 GLB + 蒙皮/刚性动画对照图
tools/demo_skinned_units.py  P3 落地：GI/狗 变体 + rigid/skinned/IK 对照图
tools/demo_p35.py       P3.5：DQS vs LBS + 蒙皮贴图 + 多进程基准
```

## 契约速查

- 坐标系：y-up，+x 为前方；`+z` 为模型左侧；1 格 ≈ 1 米。
- 三轨：`Idle` / `Walk` / `Fire`；空轨（建筑 Walk）不导出 clip；Walk 统一 0.7 s/循环。
- 节点名：`wheel_*`、`turret`、`barrel*`、`leg_l/leg_r/arm_l/arm_r`、`leg_fl/fr/bl/br`；单位内唯一。
- 元数据：`unitType`（infantry/dog/tracked/wheeled/air/sea/building）、`speed`、`walkCycleDistance`；
  推断不准时在出口传 `finalize(..., unit_type="sea")` 显式覆盖。
- GLB extras 与 sprite `meta.json` 的 `anims` 逐字段一致（同一 `anim_extras` 产出）。
- 引擎播放速率：`rate = speed / (cycleDistance / duration)`。
- **P1 贴图**：`geom.textured(mesh, "camo")` → GLB 内嵌 PNG（images/textures）与 sprite 逐像素采样；
  UV 只有 `triplanar` / `decal` 两种，程序化生成、零外部素材。演示见 `tools/demo_textured.py`。
- **P3 蒙皮**：骨骼 = 普通 `Node` 子树（复用 TRS/动画通道），`geom.skinned(mesh, joints, weights)`；
  GLB 写 `skins + JOINTS_0/WEIGHTS_0`，sprite 端 CPU LBS。蒙皮 mesh 必须挂在身份 TRS 节点。
  演示见 `tools/demo_skin.py`（连续蒙皮管 vs 刚性分段）；
  落地见 `proc/skinned_units.py`（GI/狗 四肢 + 枪独立后坐/换弹 + 手 IK 跟随握把 + 指骨 +
  脚底 heel/toe 双点 IK）与 `proc/skinned_squid.py`（squid 每条 6 骨的逐段行波触手）。
- **P3.5 质量项**：`skinning.py` 向量化 LBS/DQS（sprite 可选 DQS）、`ik.py` 脚部贴地、
  蒙皮 UV 锚绑定姿势、`--jobs` 多进程出图；演示 `tools/demo_p35.py`。
- **跨平台确定性**：`dmath.py` 纯 Python 三角函数 + 1e-6 量化，Windows 与 Linux CI 的 GLB 逐字节一致。

## 已知边界

- `units/` 照片是外部建模参考，**未随仓库入库**；构建只读代码，不读图片。
- `generated/sprites/` 目前只生成了 `ra2_allies_grizzly`（32 向 + 拼板）；全量出图较慢，按需运行 `python -m proc.main`。
  legacy 的 32 向 sprite 已生成在 `generated/legacy/sprites/`。
- legacy 6 个单位保留 `Move/Run/Bomb/Launch/Land` 等写实动作名，不套三轨契约（`meta.json` 标 `"rtsCompliant": false`）。
