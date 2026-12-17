# 常用光学映射 bench@1

[模型实现](../architecture/models.py)用 HKSOP/0.7 表达式定义一个截面到下一个截面的变化。器件库给出实物和参数，映射只读当前输入和显式参数。下文以单色、近轴、静态模型为限。本文的示例值用于核对公式，不代表产品允差或实测性能。

## 最小示例

将 2 mW 水平线偏振经 22.5° 半波片后送入理想 PBS。两路各得 1 mW。输出端口按透射、反射排列。示例使用有理数角度，避免将物理允差混入浮点误差。

```python
from architecture import models
from fractions import Fraction
from language.hksop07.compile07 import compose, lower
from language.hksop07.solver_periodic import solve

beam = dict(power=2, s1=2, s2=0, s3=0)
models.validate_state(beam)
case = {
    "format": "HKSOP/0.7", "mode": "candidate", "id": "split", "root": "G",
    "vectors": {"I": {"v": beam}, "X": {}, "T": {}, "R": {}},
    "maps": {
        "G": {"op": "group", "in": ["I"], "out": ["T", "R"], "children": ["H", "P"]},
        "H": {"op": "bench_hwp", "in": ["I"], "out": ["X"],
              "params": {"fields": list(beam), "axis": Fraction(45, 2)}},
        "P": {"op": "bench_pbs", "in": ["X"], "out": ["T", "R"],
              "params": {"fields": list(beam)}}
    }
}
compiled = compose(case, models=[models])
result = solve(lower(compiled))
assert result["fields"]["T.power"]["value"] == result["fields"]["R.power"]["value"] == 1
```

编译后的文档保留表达式、原操作和因素 ID。模型按 `fields` 声明顺序写入所有输出截面，装配器拒绝无说明的字段丢失和未定义引用。分光不复制独立控制量。需要降维或换基时，另写有明确输入与输出的 `expr` 映射。

## 截面状态与参考系

| 分量 | 单位 | 建模要求 |
| --- | --- | --- |
| `power` | mW | 总功率 P ≥ 0。只计算功率时可单独使用 |
| `s1,s2,s3` | mW | 与 power 同时给出。三个分量平方和 ≤ P²，允许非偏振、部分偏振与零光强 |
| `dx,da` 和 `dh,db` | µm、µrad | 横向与竖向各自成对。描述沿名义光线展开的局部位置及斜率偏差 |
| `qRe,qIm` | mm | 同时给出。采用 q = z + i zR，zR > 0，假设单轴对称基模 |
| `lambda` | nm | 正值，表示参考激光波长。移频独立记录 |
| `freqShift` | MHz | 相对参考光的累计有符号频移 |

采用约定的局部 P、S 基底和 exp(−iωt) 时间因子。s1 = |Ep|² − |Es|²，s2 = 2 Re(Ep* Es)，s3 = 2 Im(Ep* Es)，星号表示复共轭。部分偏振取相应时间平均。快轴角从 P 向 S 为正。镜面和分光端口使用沿名义路径运输的基底，镜面符号仅描述局部光线坐标。不含镀膜引入的相对相位或不同偏振损耗。比较不同物理路径前，应将方向与偏振统一到所需的观测基底。

## 操作

每个映射单输入，除 PBS 和取样器外均为单输出。公共参数 `fields` 要逐项列出传入的分量。带功率时，可用 `eta` 表示此级总通光效率，范围 [0,1]。除下表的必填项外，省略 `eta` 表示采用理想无损假设。所有损耗和取样份额同时缩放 P、s1、s2、s3。可写有理数常量或 `@ID` 共享参数，需为 ID 声明正确单位。方向符号、增益、经过顺序、衍射级次均为常量。

| 操作 | 参数 | 变化 |
| --- | --- | --- |
| `bench_space` | `length` ≥ 0，mm | x′ = x + La/1000，a′ = a，两轴同理。均匀介质 q′ = q + L |
| `bench_lens` | `focal` ≠ 0，mm | 薄透镜，a′ = a − 1000x/f，两轴同理。q′ = q/(1 − q/f) |
| `bench_mirror` | `turn`、`tilt` 默认空数组，`sign`、`sign_y` 默认 +1 | 水平位置 x′ = sign·x，方向 a′ = sign·a + 2Σgᵢuᵢ，竖直用 tilt 和 sign_y。只适用已投影到局部方向的机械角响应 |
| `bench_hwp` | `axis`，度 | 半波片，快轴 θ。对线偏振 φ′ = 2θ − φ |
| `bench_qwp` | `axis`，度 | 四分之一波片，慢轴相对快轴相位 +π/2。当 θ = 0，+45° 线偏振变成 s3 = +P |
| `bench_dual` | `qwp`、`hwp` 两个快轴角，度。可选 `order` | 顺序穿过两片波片。默认 `QWP_HWP`，反向顺序用 `HWP_QWP`。eta 仅应用一次 |
| `bench_pbs` | 四维 Stokes 输入 | 透射功率 (P+s1)/2，反射功率 (P−s1)/2，出射分别纯 P 和纯 S。未建模消光泄漏 |
| `bench_sampler` | `reflectance` = r，范围 [0,1] | 透射份额 1−r，反射份额 r。r 为扣除总损耗后的反射份额，两端假定不改变偏振态 |
| `bench_aom` | `order` = −1、0、+1，`rf` ≥ 0，MHz。带功率时须给 `eta` | 仅跟踪选定的一个衍射级次。频移累加 order × rf。eta 为入射至所选端口的效率 |
| `bench_coupler` | 必给 `eta` | 耦合界面按输入端到选定测量面的标量效率预算。未根据模场重叠推导效率 |
| `bench_isolator` | 必给 `eta`，可选 `axis`，度 | 正向等效模型。指定轴时先做理想线偏投影，再应用通光效率。未指定轴时只缩放功率和 Stokes |

镜架的两列机械角用 µrad。每项可写常量、`"@u"` 或 `{"factor":"@u","gain":-1}`。每轴不能重复引用同一 ID，但不同轴可受同一原因驱动。增益无量纲。输入若已是光线角偏差，放入 da/db，避免再次乘二。

波片按 Stokes 三维向量 S 绕 n = (cos 2θ, sin 2θ, 0) 的旋转计算。半波片绕 n 转 π，四分之一波片绕 n 转 π/2。双片按光线实际顺序相乘。理想 PBS 和隔离器的线偏投影使用 p = (P + n·S)/2，出射 S′ = pn。两偏振通道的相位、有限消光、回程隔离度、基底变化和实际延迟误差需另行建模。

双程 AOM 用两个映射和两个不同截面，共用同一实物及射频因素。每次按传播方向选阶，经过次数不自动决定符号。相同 +1 级、100 MHz、各次 80% 效率时，总频移 +200 MHz，末端功率为输入的 64%，尚未计入中间损耗。单口 AOM 模型不输出其余级次，无法用它核实废光去向。

## 计算与验收边界

- `validate_params(mapping, factors)` 检查操作、端口、参数与当前因素值。采用完整的因素表时同时检查单位。输入和每级求值后用 `validate_state(values)` 核对工作点。当前点通过不能保证整个行程可行。
- 数值常量使用整数或 Fraction。按参考实现的 π 将度换成弧度。主轴处的固定旋转保留精确 0、±1 系数；可变角、变量相乘和可变分母通常需要非线性工作点计算。仿射求解超出能力时应保留 unknown。
- 所有未参与公式的分量在同一展开坐标下等值传递。耦合器处保留的光线和 q 仅供入射诊断，不能据此推断纤芯、光纤远端或再准直光束状态。真实隔离器的固定偏振旋转需单独指定输出基底或另建转换。所有级均未预测截光、散射和机械干涉。
- 从项目根目录运行 `python3 -B -m unittest discover -s tests -p 'test_models.py'`。测试覆盖编译、序列化回读、镜架共享因素、透镜复 q、两片顺序、分光、双程移频与非法输入。
