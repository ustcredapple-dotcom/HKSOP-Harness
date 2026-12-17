# HKSOP 0.7

光路设计语言 · `HKSOP/0.7` · 2026-12-17

**两个新增能力。** 矢量分量可以声明周期，方向比较使用最短有符号残差。映射可以给同一因素的不同引用指定增益，表示联动、反向和减速。矢量 V、映射 F 和约束 C 仍是全部建模对象。

[周期与位置对照](examples/periodic-angles.json) · [半波片行程](examples/periodic-waveplate.json) · [双镜联动](examples/linkage.json) · [参考测试](test_hksop07.py)

本版沿用 [基础语法与拓扑](HKSOP-Core-0.6.md) 及 [模型、器件、工程规范与求解接口](HKSOP-0.6.md)。新文档使用 0.7 标识，以下规则优先。核心处理周期与单位，物理模型指定具体分量的周期，器件库描述实际增益、行程与扰动，工程规范提供允许值，求解器检验所有分支能否同时满足条件。

## 从三个例子开始

在 Harness 根目录使用 Python 3.11 或更高版本。示例均为演示参数，部分约束有意设置为不满足。

```sh
python3 -B language/hksop_language.py solve language/examples/periodic-angles.json
python3 -B language/hksop_language.py solve language/examples/periodic-waveplate.json --model polarization@2
python3 -B language/hksop_language.py solve language/examples/linkage.json --model ray1@2
```

| 例子 | 应看到的结果 |
|---|---|
| 同一个数值 179.5 | 线偏振对 0° 的残差为 −0.5°，在 ±1° 内。旋转方位角的残差为 +179.5°，超限。横向位置保留普通差值 |
| 半波片 | 两段可用的光学方位为 [0°,1°] 和 [179°,180°]。当前设定合格，目标 90° 不可达 |
| 联动镜 | J 只有一列，联合秩为 1。名义目标的共同解为 u = 3 µrad。当前 u = 0 时，角度和的最坏范围为 ±4 µrad，角度差恒为零 |

## 1　周期属于分量

`units` 按字段名声明数值空间。仅给单位字符串时使用原始数轴。新增形式要求 `unit` 和正数 `period`，两者采用同一单位。下例是字段声明片段。

```json
{
  "units": {
    "phi": {"unit":"deg","period":180},
    "azimuth": {"unit":"deg","period":360},
    "phase": {"unit":"rad","period":"2*pi"},
    "dx": "um"
  }
}
```

同为角度的分量可以有不同周期。一个文档内同一字段名共享定义，异义分量请分别命名。角度单位本身不决定周期。模型 `polarization@2` 在装配时给线偏振方位 phi 自动添加 180°，冲突声明会报错。`polarization@1` 仍使用展开角，除非文档显式给出周期。

**原始值始终保留。** 传播、增益、控制矩阵、机械行程和误差计算使用展开值。只有比较和周期投影采用周期语义。半波片的理想线偏振响应为 φ′ = 2θ − φ。机械轴 θ 即使有多个光学等效点，也只允许在真实行程内选值。若 θ ∈ [0°,20°] 且 φ = 0°，目标 φ′ = 179.5° 精确不可达。行程扩到 [−1°,20°] 时可取 θ = −0.25°。

### 残差与比较

给定实际值 a、目标 b、周期 P，统一取实际减目标。mod 返回非负余数。

```text
原始差       Δ = a − b
有符号残差   r = ((Δ + P/2) mod P) − P/2
最短距离     d = |r|
周期等式     d ≤ tol
```

r 的区间为 [−P/2,P/2)。恰好半周时两种等长方向统一取负。180° 周期下 +90° 和 −90° 都返回 −90°。非半周处反转比较顺序会反转残差的符号。Python 函数 [signed_delta 和 distance](hksop07/period_core.py) 接收整数或有理数。

```json
[
  {"use":"accept","lhs":"O.phi","cmp":"==","rhs":0,"tol":1},
  {"use":"target","lhs":["-","A.phi","B.phi"],"cmp":"==","rhs":0,"tol":1,"period":180},
  {"use":"domain","lhs":"O.phi","cmp":">=","rhs":0,"period":null}
]
```

- 第一条直接引用周期字段，自动使用它的周期。两侧若都是字段，则单位和周期应一致。与常数或同单位的因素比较可继承字段周期。输出矢量 v 中的数值核对断言同样按该字段比较。
- 第二条是复合表达式。凡含周期字段的复合比较须显式写 period，避免把角度差、角度倍数和展开坐标混淆。先合并所有同源贡献，再对整个表达式的差取模。直接字段的明确周期不能被另一正数覆盖。
- 第三条用 `period:null` 明确要求按展开值比较。周期本身没有天然的大小顺序，周期上的 `<=` 或 `>=` 会被拒绝。有向弧段可以用弧中心和半宽写成周期等式。需要对圈数或真实行程作限制时使用展开坐标。
- `"2*pi"` 或 `"2π"` 只用于 rad。`{"$pi":[n,d]}` 表示 nπ/d，n 为整数，d 为正整数。参考实现固定 π 为小数点后 50 位十进制常数，并在此数值基准上使用有理数运算。输入数值 6.283185 仍代表该有限小数。要求完全同源的整周相等时使用 `{"$pi":[2,1]}` 及 `"2*pi"`。也可用周期 1 的圈数表示精确比值。

### 周期集合与求解

对每个周期约束分别引入整数 k。所有输出共同使用原来的因素取值。

```text
|a − b − kP| ≤ tol
ceil((lo − tol)/P) ≤ k ≤ floor((hi + tol)/P)
```

[求解器](hksop07/solver_periodic.py) 在当前分支求展开残差的精确有界投影 [lo,hi]，只尝试有交集的整数副本。不同约束可以有不同 k，不能为同一旋钮分别取值。相邻的等效光学状态不会把机械行程连接起来。

1. domain、window 在同一组变量上求交，保留不连续的可行分支。窗口结论仍以定位条件为前提。目标只在名义工作域求共同见证。
2. accept 固定当前设定，对允许扰动的所有分支检验。它不裁剪预测域，也不会自动把旋钮改成建议值 witness。要验收新设定，请把见证写回相应因素的 value 再算一次。
3. 锁定区间 [179°,181°] 在 180° 周期下相对 0° 的残差为 [−1°,1°]，合格。区间 [−0.5°,179.5°] 两端的残差都是 −0.5°，但覆盖了整周，最坏距离 90°。只检查两个端点会错误放行。
4. 当 tol ≥ P/2 时，该比较在非空域恒成立。锁定域为空则验收为 unknown。可达目标不存在时为 fail。分支预算超限返回 unknown，不用采样或凸包冒充保证。

### 如何读结果

| 字段 | 含义 |
|---|---|
| `fields.*.value, wrapped_value` | 展开工作值及其 [0,P) 代表元。后者仅周期字段具有 |
| `reach_parts, locked_parts` | 展开坐标中可调与锁定的闭区间并集。`reach,locked` 仍提供最小至最大的外包区间，不能单独用来判断可达 |
| `reach_arcs, locked_arcs`（字段） | [0,P) 内的投影，lo 总含端点，hi_closed 声明右端是否包含 |
| `periodic[]` | 各周期条件在当前设定下的 signed_residual、distance、locked_arcs 和 worst_distance。这里的弧段表示有符号残差，范围为 [−P/2,P/2) |
| `accept[]` | 按原约束序号给出结果。lhs_minus_rhs 是展开差外包，residual_parts 是展开差并集。周期验收使用 worst_distance |
| `rank, reachable_dimension` | 展开响应的线性秩，以及受限可行分支中最大的连续可达维数。多个孤立设定仍为零维 |

## 2　增益属于映射中的一次引用

[ray1@2](hksop07/ray_gain.py) 的镜面响应使用下式。入射坐标符号 s 取 +1 或 −1。机械角以当前输出轴定义，增益为无量纲常数。

```text
x′ = s x
a′ = s a + 2 Σ gᵢ uᵢ
```

下列两个片段对应两面不同的镜子。

```json
{
  "MA":{"op":"mirror","in":["PA"],"out":["A"],
        "params":{"sign":1,"turn":[{"factor":"@u","gain":1},{"factor":"@e","gain":1}]}},
  "MB":{"op":"mirror","in":["PB"],"out":["B"],
        "params":{"sign":1,"turn":[{"factor":"@u","gain":-1},{"factor":"@e","gain":1}]}}
}
```

`sign` 只改变入射坐标项。`gain` 只改变对应因素的贡献。`"@u"`、`{"factor":"@u"}`、`{"factor":"@u","gain":1}` 等效。允许负数、零、小数和有理数。引用须为已声明的 urad 因素，禁止布尔值、字符串倍率、同一 turn 中的重复 ID 和未知键。倍率用在合成机械角上，反射倍数 2 由模型统一施加。

输入偏差为零时，A = 2u + 2e，B = −2u + 2e。因此控制响应为 [2,−2]ᵀ，扰动响应为 [2,2]ᵀ。两路只共享一个调节自由度。和角为 4e，差角为 4u。若 e 是驱动机构上游的共同偏差，通常也需按驱动传动比分别给出增益。若两镜独立漂移，应分别定义 eA 与 eB。身份与方向须服从实际机构。

同一因素可出现在多条轴的映射中。常数增益可以表达线性传动和局部轴间耦合。这里的镜面模型仍是单平面近轴模型。完整三维刚体运动、随位置变化的增益和一般非线性响应需独立模型。

## 3　复算与兼容性

```sh
python3 -B language/hksop_language.py compile language/examples/linkage.json --model ray1@2 > linked.json
python3 -B language/hksop_language.py solve linked.json
python3 -B language/hksop_language.py migrate language/examples/waveplate.json > upgraded.json
python3 -B language/hksop_language.py solve upgraded.json --model polarization@2
python3 -B language/test_hksop06.py
python3 -B language/test_hksop07.py
```

- 0.6 文件保留原来的数轴比较、模型版本和求解接口。migrate 将合法的 0.6 文档复制为 0.7 文档，不根据名称猜周期。需明确声明周期或选择新版模型。旧版 0.5 ray1 先按原来流程迁到 0.6。切换模型应从未展开的文档开始。
- 0.7 的 `check` 检查语法和显式定义，`compile` 绑定器件、模型与外部规范，生成可独立复算的 0.7 文档。`ir` 在仿射系数表内保留 period，周期约束标记为 periodic_eq。默认分析器为 `periodic@1`，强制使用纯仿射分析器处理周期量会报错。
- 本版沿用有界、静态、仿射表达式的能力范围。整数分支枚举预算为 4096 次，底层消元也有规模限制。完成分析退出码为 0，输入错误为 2，超出能力为 3。是否满足设计须读取 targets 和各项 accept。
