# 测试（零第三方依赖，unittest 版）

```powershell
# 标准库即可跑（无需安装任何东西）
python -m unittest discover -s tests -t .

# 也兼容 pytest（可选安装：pip install -e ".[dev]"）
pytest
```

测试文件如下，全部秒级到十几秒：

| 文件 | 覆盖 | 对应审查项 |
|---|---|---|
| `test_model.py` | `mat_trs` 与 `euler_to_quat` 同构、`_lerp_keys` clamp、`anim_extras` 单源 | P1-2 |
| `test_geom.py` | 8 原语的闭合性 / 朝外法线、`mirrored_z`、共享内核 `iter_faces` | P1-1 |
| `test_assets.py` | 59 个 RA2 单位的三轨 / Walk 0.7s / meta 合法 / 节点名唯一 / 类型覆盖 | P0-3、P0-5 |
| `test_glb.py` | 全部 GLB 门禁、4 字节对齐、名字唯一、`-O` 下门禁仍 raise、golden 哈希 | P0-1、P0-2、P0-4 |
| `test_render.py` | 方向数校验、共享 lock（只调 1 次）、世界坐标复用、RGB bleed 逐位等价 | P1-5、P1-6 |
| `test_pipeline.py` | 注册表隔离、meta 与 GLB extras 同源、CLI 端到端、legacy 隔离 | P1-2、P1-4 |
| `test_texture.py` | P1：贴图确定性、UV 投影、贴图 GLB（images/textures/material 链路）、贴图渲染与 plain 的差异 | P1 |
| `test_determinism.py` | CI 跨平台回归：注入 1 ulp libm 扰动后 GLB 字节不变（dmath + 1e-6 量化） | CI |
| `test_skin.py` | P3：权重归一化/影响数、CPU 蒙皮（单骨骼旋转、静止姿势）、skins/JOINTS_0/WEIGHTS_0/IBM 链路、刚性对照无 skin、渲染确定性 | P3 |
| `test_skinned_squid.py` | P3.6：squid 6 触手蒙皮（12 joints）、刚性身体+蒙皮触手混排、Idle 动效、渲染确定性 | P3.6 |
| `test_skinned_units.py` | P3 落地：GI/狗 变体（root 承载 skin、`rig` 承接原根动画、4/8 joints）、59 注册表与原始 golden 不变、刚性+蒙皮混排、Walk 动效与渲染确定性 | P3 |
| `test_p35.py` | P3.5：DQS 单骨骼/体积对比、向量化 LBS 与逐顶点一致性、两骨骼 IK 解算、脚底贴地、蒙皮 UV 锚绑定姿势、多进程与单进程逐字节一致 | P3.5 |

## golden 哈希怎么更新

`tests/golden/glb_sha256.json` 是 59 个单位 GLB 的二进制回归基线。**只有在几何/动画确实
需要变化时**才更新，并且要在提交信息里说明原因：

```powershell
python -m proc.build_ra2   # 先确认产物能重新生成
python -c "import json,hashlib; from pathlib import Path; from proc.ra2_units import RA2_BUILDERS; from proc.glb import build_glb; p=Path('tests/golden/glb_sha256.json'); p.write_text(json.dumps({n: hashlib.sha256(build_glb(RA2_BUILDERS[n]())).hexdigest() for n in sorted(RA2_BUILDERS)}, indent=2, sort_keys=True)+'\n', encoding='utf-8')"
python -m unittest tests.test_glb -v   # 确认新基线全绿
```

如果只是渲染侧改动（`render.py`），GLB golden 不应变化；如果 GLB 哈希变了，先看
`tests/test_glb.py::test_golden_hashes_match` 的失败项，再决定是修代码还是更新基线。
