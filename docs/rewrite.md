# 用自定义规则搜索双路差动转向光路

在仓库根目录运行以下命令。示例仅依赖公开版自带的模型与 Python 标准库。

```sh
python3 -B harness.py api search examples/novel-rewrite.json
python3 -B -m unittest discover -s tests -p 'test_rewrite.py'
```

[输入文件](../examples/novel-rewrite.json) 给出 556 nm、10 mW 的单束入射光。目标是两路各 5 mW，标称角偏差分别为 +8 和 −8 µrad。锁定控制量后，要求两路角差始终为 16 µrad，角偏差之和的绝对值不超过 4 µrad。

## 自定义操作如何展开

`document` 的根映射 `System` 使用新操作 `UserDifferential`。它的唯一规则把根映射展开为 50 mm 自由空间和另一项新操作 `UserPair`。`UserPair` 有两种实现。每条规则都是完整的 HKSOP/0.7 子文档，按顺序连接输入与输出端口，继承父图约束。内部名称会加上父映射前缀。两项新操作只在请求中定义，搜索程序无需增加分支。

以各臂展开后的局部光轴为参考，设机械控制量为 u，共同机械漂移为 e，单位均为 µrad。控制行程为 [−4, 4]，锁后 e 在 [−1, 1] 内变化。反射镜的机械转角变化会引起两倍的光束角度变化。

| 规则下标 | 光路 | A.da | B.da | 结果 |
| --- | --- | --- | --- | --- |
| 0 | 先用一面镜转向，再等分 | 2(u + e) | 2(u + e) | 两路角差恒为零，标称目标无解 |
| 1 | 先等分，再用两面反向联动的镜转向 | 2(u + e) | 2(−u + e) | u = 4 时满足目标与锁后验收 |

第二条规则的控制增益为 [2, −2]，漂移增益为 [2, 2]。两面镜共用同一控制变量和同一漂移变量，控制矩阵的秩为 1。设置 u = 4 后，角差为 4u，和值为 4e。将和值容差改为 3.999 µrad 会使锁后验收失败。将行程上限改为 3.999 µrad 则连标称目标也无法达到。

分光器和镜面分别引用 [LBTEK BS1255-A](https://en.lbtek.com/product/432) 和 [LBTEK BDM1-A](https://lbtek.com/product/77)。计算采用理想无损等分，硬件标签用于追踪选型。反向联动、机械行程与漂移范围都是演示假设。真实透过损耗、联动误差、装配空间和机械稳定性需要单独验证。

## 读取结果并复算

```python
from pathlib import Path
from architecture.api import perform
from architecture.database import Design
from architecture.pipeline import core, evaluate

request = core.loads(Path("examples/novel-rewrite.json").read_text(encoding="utf-8"))
result = perform("search", request)
print(result["state"], [step["state"] for step in result["tried"]])
if result["state"] == "pass":
    design = Design.from_dict(result["selected"])
    report = design.view("analysis")
    print(report["robust"]["recheck"]["accept"])
    graph = core.loads(core.dumps(design.view("compiled")))
    for name, value in report["robust"]["witness"].items():
        graph["factors"][name]["value"] = value
    print(evaluate(graph)["outputs"])
```

正常顺序为 `expand → expand → fail → pass`。入选路径为 `[["System", 0], ["System__Pair", 1]]`。控制解为 `System__Pair__drive = 4`。两条验收式的残差区间分别为 [0, 0] 和 [−4, 4] µrad。`selected` 保留原始控制值 0，因而直接查看 `analysis.accept` 时角差验收失败。求解后应读取 `analysis.robust.recheck.accept`。仅复算单个工作点无法验证整个漂移区间。

## 搜索范围

- `targets` 只选择诊断矩阵的行。目标和验收条件由 `document.constraints`、输出断言或外部 `standards` 提供。只有标称目标时，通过的候选会标注 `nominal_targets_only`。有 `window` 时应查看 `conditional`。
- `budget` 取 1 到 4096 的整数，默认 128。展开、无效替换和终端求解都计入预算。本例预算为 3 时仅能检验第一种实现，结果为 `unknown`，且 `budget_exhausted` 为真。预算为 4 时刚好完成。若截断前已经得到有效解，仍可报告 `pass`，其成本只与已验证的候选比较。
- 搜索在通过的候选中优先选非分组映射较少者，同成本按搜索顺序选择。只有通过后才返回 `selected`。`fail` 表示给出的候选均已证明不可行。仍有未检验的分支或未解决的错误且没有通过者时返回 `unknown`。
- 规则不能直接覆盖 `group` 和 `expr`。示例在叶子映射中定义物理参数。若抽象操作自带参数，跨操作替换需要明确的参数绑定，当前搜索会保留未知状态。
- 非线性局部诊断、未证明的覆盖契约、未评估的额外 `requirements` 均不能单独产生通过结论。验收只覆盖已声明的约束和模型。搜索始终保留 `manufacturing_released = false`。
