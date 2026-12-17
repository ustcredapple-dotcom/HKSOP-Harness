# HKSOP 0.6

**光路设计语言与独立参考实现** · 2026-12-17 · 文档标识 `HKSOP/0.6`

一句需求就可以开始。声明输入、必要的中间条件和输出。设计逐渐具体后，再选择模型、实物和工程规范，用同一个计算问题核对目标。语言版本与 Harness 软件版本分别维护。

[核心规则](HKSOP-Core-0.6.md) · [三路共享旋钮](examples/three-branches.json) · [器件库](components/steering-demo.json) · [工程规范](standards/) · [验收测试](test_hksop06.py)

## 一、五个部分可以独立更换

```text
                      核心文档 V / F / C
                              │
       实物库 ───────→ 绑定因素与参数
                              │
       物理模型 ─────→ 展开分量表达式
                              │
       工程规范 ─────→ 追加带来源的 C
                              │
                  独立可读的 HKSOP 表达式图
                         ╱           ╲
                  仿射分析器       其他分析器
```

| 部分 | 唯一职责 | 可替换接口 |
|---|---|---|
| [核心语言](hksop06/lang_core.py) | 规定语法、ID、单位、拓扑、表达式和量词 | `validate(document)` 只依赖 Python 标准库 |
| 物理模型 | 由明确的输入和参数生成输出式 | 每个模型导出 `ID, UNITS, OPS`，不读取器件库或限位 |
| [器件库](hksop06/component_bind.py) | 为真实实例分配因素、参数和来源 | `bind(document, catalog)`，不计算光学响应 |
| [工程规范](hksop06/policy_rules.py) | 把定位、装调和验收规则展开为约束 | `expand(document, policy)`，不改变光的传播或旋钮行程 |
| [求解器](hksop06/solver_affine.py) | 求联合域、可达性、误差、可调维数和验收结论 | `solve(ir)` 不依赖光学字段、模型或规范 |

[装配程序](hksop06/compose_case.py)统一调用可选部分。输入文档不被修改。物理模型与工程规范互不调用。工程规范在求解前进入问题，验收条款只在预测之后判定。没有加载的工程规范不会产生任何隐含约束。

**两个容易混淆的例子**

- 镜架能转多少由实物给定，镜面转动如何影响光由模型给定，使用哪两路的方向差作为验收值由需求给定。一个上游旋钮即使影响三路，仍只有一个变量 ID。
- 自由传播只改变位置与方向之间的关系。用光高尺实施定位后，把允许的截面位置写成窗口。换一套定位规范不用改传播公式。选择一份工程规范后，其中的强制规则逐项执行。

## 二、在 Harness 目录直接运行

使用 Python 3.11 或更高版本，离线运行，无第三方依赖。保留 `language/` 的内部目录结构也可单独使用。以下命令在仓库根目录运行。

```sh
python3 -B language/hksop_language.py check language/examples/gain.json
python3 -B language/hksop_language.py solve language/examples/gain.json
python3 -B language/test_hksop06.py
```

第一个例子只有 `Y.s = 3 × X.s`，输入旋钮 u ∈ [−1,1]，目标 Y.s = 2。无须加载光学模型就得到输出范围 [−3,3]，设定值 2/3。

| 命令 | 返回结果 |
|---|---|
| `check` | 结构校验及拓扑序。外部模型可以未绑定，不能由此认定物理合格 |
| `compile` | 用显式选定的库生成独立表达式文档，保留 ID、公式和约束来源 |
| `ir` | 用 [仿射适配器](hksop06/affine_adapter.py)生成不含器件操作的有理数系数表 |
| `solve` | 默认使用 `affine@1` 求解，输出矩阵、范围、判据和见证 |
| `migrate` | 将支持的旧文档转换为可独立复算的 0.6 表达式图 |

`compile`、`ir` 和 `solve` 接受可重复的 `--model`、`--components` 和 `--standard`。命令从只读输入生成标准输出。保存中间结果时请使用不同的文件名。正常完成退出码 0，包括正确证明无解。格式或绑定错误退出码 2，能力不足为 3。请读取具体状态字段。

## 三、同一份设计，三个独立的选择

### 1　换实物

```sh
python3 -B language/hksop_language.py solve language/examples/three-branches.json --model ray1@1 --components language/components/steering-demo.json
```

[设计](examples/three-branches.json)只给映射、几何和目标。[器件文件](components/steering-demo.json)给出四个示例镜架和各自的设定、残差。数值用于演示。三路各自有两个可调方向，联合只有四个。冻结另外两路的位置和方向，任一路只剩一个可调方向。

三个方向均须保持为零时，三路横向位置依次是 0.16u0、−0.24u0、0.32u0。单位为 µm，旋钮以 µrad 计。原目标分别需要 u0 = 2、3、2。故 `targets=fail`。若只把 B 的目标由 −0.72 改为 −0.48，共同见证为 (2,−2,2,−2)。位置可达后仍需检查锁定误差。A 与 B 的方向和、差的误差分别为 ±4 和 ±16 µrad，后者超过 ±5 µrad。若只换共用镜架，使锁后残差半宽降至 0.25 µrad，差角最坏值才降到 5 µrad。

器件包标识为 `HKSOP-Components/1`。`types` 下每个模板定义 `factors` 和 `params`。`instances` 的每个实物通过 `type` 选模板，通过 `maps` 指向使用它的操作，通过 `bind` 将每个本地槽位改为全局 ID。模板参数中的 `@槽位` 随之改名。相同型号的不同实物要分配不同 ID。同一实物再次经过时应在同一个实例的 maps 中列出多个操作。禁止覆盖已有参数或重复定义因素。共用环境量也可在核心文档中仅定义一次并从多个显式表达式引用。

### 2　换定位标准

```sh
python3 -B language/hksop_language.py solve language/examples/shared-window.json --model ray1@1
python3 -B language/hksop_language.py solve language/examples/shared-window.json --model ray1@1 --standard language/standards/board-1mm.json
python3 -B language/hksop_language.py solve language/examples/shared-window.json --model ray1@1 --standard language/standards/board-0.9mm.json
```

两路分别满足 xA = 800 + 100t、xB = 800 − 100t。这里 t 用 mrad，程序以 µrad 输入。原始机械行程始终为 ±10 mrad。

| 额外规则 | 同时满足定位的 t | 各路位置投影 |
|---|---:|---:|
| 无 | ±10 mrad | [−200,1800] µm |
| 每级 ±1 mm | ±2 mrad | [600,1000] µm |
| 每级 ±0.9 mm | ±1 mrad | [700,900] µm |
| 测试中改为 ±0.75 mm | 空集 | 空集 |

两路之和恒为 1600 µm，因此都取 600 µm 的联合目标无解。表中的区间不能任意拼接。

规范包标识为 `HKSOP-Standard/1`。`rules` 中每项把 `scope` 列出的截面与 `fields` 的每个字段组合，生成一条带 `source` 的普通约束。`unit` 必须与字段相符，`rhs` 是数值，`tol` 默认 0。`use` 可选 window、target、accept。跨截面差值等复合条件直接写入核心文档 C。每个包用唯一、带版本的 id。正式项目发布时保留所选文件和版本，调整数值应另定版本。

**沿板定位的约定**　[单平面](standards/board-1mm.json)只检查 dx。[双轴](standards/board-xy-1mm.json)同时要求 dx、dh 两个字段。两者均在每个选定截面执行。`scope:"*"` 只适合整张图均适用的情形。混合路径应把 scope 写成沿板且实际采用基准的全部截面 ID，含每级传播末端，排除斜向、光纤、机械姿态等无关矢量。若未建模光高，禁止声明双轴通过。缺少所需分量会报错。评估时的窗口是条件，单次定位不能证明长期保持。手摆起点的误差、角度界和其他装配数据须另有依据。

### 3　换物理模型

```sh
python3 -B language/hksop_language.py solve language/examples/mixed-propagation.json --model ray1@1 --model gaussian@1
python3 -B language/hksop_language.py solve language/examples/waveplate.json --model polarization@1
```

| 模型 | 操作和参数 | 表达式与适用范围 |
|---|---|---|
| [ray1@1](hksop06/optics_ray.py) | `space(length)` | 近轴，x 用 µm，a 用 µrad，距离 L 用非负 mm。x′ = x + L a / 1000，a′ = a |
| 同上 | `mirror(turn,sign)` | x′ = s x，a′ = s a + 2 Σturn。sign 默认为 +1，turn 是不重复的机械角因素引用数组，正向按输出轴定义 |
| 同上 | `split(signs)` | 每端分别乘 +1 或 −1，按 out 顺序。只分配指向，不复制功率 |
| 同上 | `lens(focal)`、`identity` | 薄透镜 a′ = a − 1000 x/f，f 为非零带符号 mm。恒等映射原样传递两个分量 |
| [gaussian@1](hksop06/optics_gaussian.py) | `q_space(length)` | 均匀介质下 qRe′ = qRe + L，qIm′ = qIm。沿用相同的 q 约定，单位 mm |
| [polarization@1](hksop06/optics_polarization.py) | `hwp(axis)` | 理想线偏振、相同基底，phi′ = 2 axis − phi，单位 °，axis 为数值或因素引用，角度不折回 |

`space+q_space` 让两个模型在同一映射读同一输入和同一 length，各写不同的字段。一次传播 100 mm，位置增加 1 µm，q 从 2+3i 变到 102+3i mm。共享字段不得冲突。内置同截面模型禁止静默丢掉其他分量，必要时用显式 expr 表达转换或降维。

以上实现只覆盖所列操作。不由此推断一般偏振、相干叠加、真实功率损耗、纤芯耦合效率、三维装配或实物标定。

## 四、换求解器与复算

```sh
python3 -B language/hksop_language.py compile language/examples/three-branches.json --model ray1@1 --components language/components/steering-demo.json > compiled.json
python3 -B language/hksop_language.py solve compiled.json
python3 -B language/hksop_language.py ir compiled.json > affine.json
```

`compiled.json` 是标准 HKSOP 表达式文档。复算不必加载原库。想更换模型或规范时，从原始文档重新装配。`affine.json` 是数值求解接口，复合图已展开。编译器只做确定性的名称与表达式展开，不选择旋钮设定。

- **新增模型**　在 Python 中提供对象，含唯一版本 ID、字段单位字典 UNITS 和操作字典 OPS。函数 `OPS[op](mapping)` 返回 `{"输出ID.字段":表达式}`，不使用全局状态。在 `compose(document, models=[对象])` 注入。命令行只加载已登记模型，不执行文档指向的任意代码。
- **新增规范或器件**　另给 JSON 即可。Python 装配参数是 `catalogs=[…], standards=[…]`。核心函数不读取文件。重名、重复加载、越级引用和单位不符均报错。
- **新增分析器**　一般非线性求解器可直接读取编译后的表达式图。仿射分析器可从 `lower(document)` 接收 `factors, fields, outputs, constraints`。每个数值式为 `{unit, coeff}`，coeff 空键是常数项，其余键是全局因素 ID，省略项为零。约束两侧同形。outputs 从每个输出 ID 指向有序字段名列表。程序内数值为整数或 Fraction，文件用核心的精确 JSON 编码。
- **工作点与行程**　`fields.value` 是当前设定的名义值，`reach` 是冻结非控制量后的可调投影，`locked` 是冻结设定后的实际预测区间。相对名义值的扰动区间应减 value。相对目标的残差取 lhs − rhs。验收在当前设定执行，不会自动采用 `witness`。验证见证时应将其作为新设定复算。
- **自由度**　`rows` 按根 out 和生成的字段顺序，`controls` 与 `noise` 分别按 ID 的 ASCII 顺序。J、E 共用输出行。`rank` 给出未加工程限制的 J 的秩。固定其他输出行 H 时，所求行 T 的剩余维数为 rank([H;T]) − rank(H)。`reachable_dimension` 进一步扣除域和窗口令其处处固定的方向，计算联合可达集的仿射包维数。空集返回 null。该维数不能保证边界点仍能向两个方向调节。
- **可达与验收**　先检查 `nominal_domain` 和 `locked_domain`。联合目标用同一组旋钮求解。所有位置窗口在同一变量空间求交，禁止逐路截断。本实现用有理数消元判断可行性并对闭有界域求投影。遇到空的锁定域，验收为 unknown，不能因无样本而通过。`conditional` 指示是否使用了 window。结果只适用于所声明的物理域。
- **能力边界**　仿射实现支持已绑定的连续 control、noise 和固定数值。固定因素可作常数乘数。可变因素相乘、非线性函数、离散档位、未知输入值、反馈稳定性、全范围覆盖契约与过大的消元问题不作合格推断。对要求额外模型的任务返回 unknown，错误输入返回 invalid。

## 五、从 0.5 迁移

保留 [历史规范](https://github.com/ustcredapple-dotcom/HKSOP-Harness/blob/fbce824f808aa0f29184bb090df2a81fc8de6d51/language/ODL-0.5.md) 供查阅。唯一的旧格式入口是 [legacy05](hksop06/legacy05.py)。只自动迁移可无歧义复算的旧版 ray1 文档。其他旧格式须重新绑定参数、表达式和量词。不要只改文件头。

```sh
python3 -B language/hksop_language.py migrate old-ray1.json > migrated.json
python3 -B language/hksop_language.py solve migrated.json
```

旧文档里每个 `board:true` 均转换为指定截面上的原窗口，旧配置丢失或被改值时停止。0.6 核心不支持 board 键。新项目通过选择工程规范决定定位要求，既有项目的复算文件保留已展开的窗口。本模块独立运行，不改变 Harness 其他命令或既有设计结果。
