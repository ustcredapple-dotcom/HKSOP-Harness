# 从光纤分光需求生成可复算的候选方案

[propose](../architecture/synthesis.py) 接收一份 HKSOP/0.7 需求和板面条件。它尝试串接半波片与 PBS，按需加入各路调功、光阱和双折镜。通过几何筛选后，将候选子图替换到原始需求的根映射，使用 `bench@1` 编译，再从图上读取功率、偏振与局部调节响应。输入对象保持不变。

## 复算 399 nm 示例

从仓库根目录执行以下代码，依赖 Python 标准库和本仓库模块。原始条件见 [requirements-399.json](../examples/requirements-399.json)。

```python
from pathlib import Path
from architecture.api import perform
from architecture.database import Design
from architecture.pipeline import core, compile_case, evaluate

spec = core.loads(Path("examples/requirements-399.json").read_text(encoding="utf-8"))
r = perform("propose", spec)
print(r["state"], r.get("nominal"), r.get("trials"))
if "design" in r:
    db = Design.from_dict(r["design"])
    point = evaluate(compile_case(db.document, ["bench@1"]))
    print(r["angles_deg"], r["power_balance"], r["unresolved"])
    print(point["outputs"], db.view("layout")["outputs"])
```

示例给定一根 399 nm 输入光纤，输入功率 100 mW。A、B、C 三根输出光纤均至少 20 mW，要求独立调功。末段平行指向 +x，最后两口机械中心距 100 mm，板面 450 × 350 mm。

| 复核项 | 默认理想模型的结果 |
|---|---|
| 主干半波片 H1、H2 | 17.6322°、22.5000° |
| 支路半波片 G1H、G2H、G3H | 31.7175°、31.7175°、13.2825° |
| 各路 | 分得 33.333 mW，光阱吸收 6.667 mW，光纤输出 26.667 mW |
| 总功率 | 光纤输出 80 mW，光阱 20 mW |
| 耦合头中心 | (428, 89)、(428, 189)、(428, 289) mm |
| 功率雅可比矩阵的秩 | 仅主干分光为 2，加入独立调功后为 3 |

这些角度相对于各处 P 轴，使用 0° 到 45° 的主值。默认 P 偏振入射，主干反射比例为 sin²(2θ)。透射 P 留在主干，反射 S 进入前两路。各路调功 PBS 都取透射光，余光进入光阱。前两路入射 S，透射比例为 sin²(2θ)。最后一路经 TURN 折转，模型保留 P，透射比例为 cos²(2θ)。实际镜面相位、局部坐标与波片零位均需核实。

示例将输入和输出效率都设为 1。固定所列角度时，每路入纤前有 26.667 mW，因此耦合效率至少约为 0.75 才有 20 mW。允许重新分配功率时，三个下限之和除以入射主干的功率，得到统一输出效率的必要下限 0.60。恰达此值时，调功没有额外余量。若输入效率取 0.9、输出效率取 0.8 并重新综合，则主干有 90 mW，三个光纤端各约 22 mW。输入损失 10 mW、光阱共 7.5 mW、输出耦合损失共 16.5 mW。这些数值都来自假设，未经实测。

## 输入与搜索边界

- `document` 使用一个 `unknown` 根映射，一个输入和 2 至 32 个有序输出。输入只含确定的正数 `lambda`（nm）与 `power`（mW）。数值取输入光纤端，随后经过输入耦合器。带硬件绑定、额外输入状态、覆盖契约或记录模式的文档需使用其他规则。
- `requirements` 必填 `board_mm`、`spacing_mm`、布尔量 `independent_power`。可给 `direction`、`output_positions_mm`、`sizes` 及每种组合的几何搜索 `budget`，详见[平面布局](placement.md)。`steering` 缺省时分别试直行和双折镜，显式布尔值只试所选结构。候选按清单项数择少，未作全局优化。
- `input_efficiency` 对应输入耦合效率，`coupling_efficiency` 对应所有输出共用的耦合效率。两者均为大于 0 且不超过 1 的数，默认 1。假设连续光和理想 P 偏振，波片、PBS 和镜面忽略损耗，耦合效率与指向偏差相互独立。
- 从直接比较的单口功率提取上下界。支持两侧互换、容差、固定数值因素和输出功率断言。先满足各下限，直通时均摊剩余功率并重新分配超过上限的部分。独立调功时仍均摊余量，各路在其可用区间中点工作。复合表达式和周期比较留到工作点复核。所有约束和输出断言都参与最终检查。浮点三角运算可能导致零容差边界未通过，算法不会自行放宽容差。
- `independent_power=true` 要求功率雅可比矩阵满行秩，各口保持其余功率不变时仍有一个局部自由度，并且每路拥有一个处在行程内部、仅影响本路的有效调功轴。遇到涉及输出的 `domain` 或 `window` 边界时保守拒绝。上述检查没有证明有限调节范围、目标区间覆盖或锁定后的鲁棒性。

## 结果与实物审查

- `state=fail` 仅用于功率上下界直接矛盾，或按给定效率，所需功率超过无源系统可用功率。搜索未找到候选时为 `state=unknown`，各试验的原因保留在 `trials`。格式错误抛出 `ValueError`，规则不支持的输入抛出 `core.Unknown`。
- 找到候选时给出 `nominal=pass`，整体仍为 `state=unknown` 和 `manufacturing_released=false`。设计保存编译图、诊断、布局、清单、各次尝试与功率平衡。按原始输出顺序对应 F1 到 Fn。几何导出的 Gi 是一个调功模块，图中的 GiH 与 GiP 分别为波片和 PBS。
- `power_balance` 取自实际求值的截面。守恒残差为主干功率减去光纤输出、光阱和输出耦合损失之和。其相对数值容限为 10⁻¹²。`minimum_common_eta` 和各路 `min_required_eta` 只基于可直接提取的功率下限，后者固定当前角度，入纤前功率为零时返回 null。
- [光学件目录](../components/lbtek.json) 限 LBTEK，按波长和指定尺寸取候选，优先单线型号。相同等级按 SKU 排序。光阱按单口可承受全部主干连续功率作目录初筛。未覆盖件列入 `unresolved`，清单有候选仍需核实损伤阈值、工作入射角、消光比、模式匹配、接头、有效孔径与热负荷。双折镜使用 Kungshu LOUC1-DR 的 LBTEK MT-AM1S5 代理资料，±100 µrad 是演示扫描范围。
- 示例矩形包络为输入及输出耦合器 34 × 32、镜与 PBS 36 × 36、波片 28 × 28、调功模块 65 × 32、光阱 26 × 26 mm。需按实物复核外形、模块内传播及遮挡、光高、安装孔、尾纤和调整空间。

```sh
python3 -B -m unittest discover -s tests -p test_synthesis.py
```
