# 从端口约束到二维布局

[布局模块](../architecture/placement.py) 接受任意显式光路拓扑，也提供一套串接分束模板。只需 Python 标准库。结果用于比较方案，未验证三维装配、镜架行程、实际通光、板孔和制造条件。函数不会修改输入。

## 光纤输出阵列

从项目根目录运行下列代码。模板将最后两个耦合头的**机械中心距**固定为 100 mm，末段光束均指向 +x。每路的两面折镜可以通过 `steering=False` 省略。选择 `steering=None` 时，先试直行，再试双镜。两面折镜只代表布局中预留了两个折转位置，独立调节能力须由物理模型另查。

```python
from pathlib import Path
from architecture.placement import fanout_layout, svg

r = fanout_layout(3, board_mm=[450, 350], spacing_mm=100,
                  independent=True, steering=True, direction="+x",
                  output_positions_mm=[[380, 90], [380, 190], [380, 290]])
print(r["state"], r["issues"], r["outputs"])
if r["state"] == "pass":
    Path("review.svg").write_text(svg(r), encoding="utf-8")
```

| 输入 | 几何含义 |
|---|---|
| `n` | 正整数。单路仅用终折镜，多路用 n−1 级波片与 PBS。板面跨度不足时会给原因。 |
| `board_mm` | 给定可用矩形，返回 `dimensions` 为该矩形的宽度和高度。 |
| `direction` | `+x`、`-x`、`+y`、`-y` 或同义单位向量。向 y 出射时对调两轴。 |
| `spacing_mm` | 最后两口中心的欧氏距离。其余口按可用空间排布，未指定时优先试相同间隔。 |
| `output_positions_mm` | 可选的全体输出坐标，按 F1 到 Fn 排列。模板要求沿主干顺序排列。更复杂拓扑用通用接口。 |
| `sizes` | ID 或类型到 [宽, 高] 的字典，按 +x 出射时的尺寸填写。按 ID 优先。 |
| `gap_mm`、`margin_mm`、`radius_mm` | 包络间距、板边留量、光线半径，默认 3、5、1 mm，均为方案假设。 |
| `budget` | 最多评估的布置方案数，默认 4096。 |

输入 IN 沿主干经过 H1、P1 等波片与分束立方。透射光继续，反射光形成支路，末路经过 TURN 转为同向。`independent=True` 在每路加入 Gi，代表局部半波片与 PBS，透射端通往 Fi，反射端到 Di 光阱。Gi 按一个整体矩形处理，内部距离和通光未验证。Mi a、Mi b 两面折镜的实际 ID 写作 `M1a`、`M1b` 等。必要时相邻支路的折镜沿出射轴错开。

几何模板的紧凑示例包络依次为 source 24×24、hwp 20×18、pbs 30×30、mirror 22×22、coupler 28×22、gate 52×26、dump 16×16 mm。它们不对应具体厂商外形。自动综合器可用更大的 `sizes` 覆盖这些值。实际设计应输入安装后包络，并预留调节、尾纤和线缆空间。

## 任意拓扑

```python
from architecture.placement import layout

spec = {
    "board_mm": [180, 160], "gap_mm": 2, "margin_mm": 3,
    "nodes": [
        {"id": "L", "kind": "source", "center_mm": [20, 20], "size_mm": [12, 12],
         "ports": {"out": {"offset_mm": [6, 0], "angle_deg": 0}}},
        {"id": "M", "kind": "mirror", "turn_deg": 90, "size_mm": [12, 12]},
        {"id": "F", "kind": "coupler", "center_mm": [106, 120],
         "size_mm": [12, 12], "in_angle_deg": 90}
    ],
    "edges": [
        {"from": "L.out", "to": "M", "lengths_mm": [10, 50, 80]},
        {"from": "M", "to": "F", "length_mm": 100, "radius_mm": 1}
    ],
    "distances": [{"from": "M", "to": "F", "axis": "y", "distance_mm": 100}]
}
result = layout(spec)
assert result["state"] == "pass"
assert result["routes"][0]["points_mm"][1] == [106, 20]
```

- 每个连通分量至少给一个 `center_mm` 或有限的 `positions_mm` 候选列表。其余位置可由相邻端口反推。无连线的固定矩形可作禁布区。
- 以板面左下角为原点，角度从 +x 逆时针计。端口的 `offset_mm` 从器件中心沿全局坐标偏移，`angle_deg` 是传播方向，接收端也沿来光传播方向填写。省略端口名时取中心。每条边均为直线，所有折转必须有节点。
- 分支可给不同的端口方向，简单器件可指定 `in_angle_deg`、`out_angle_deg` 或有符号 `turn_deg`。节点类型供标记，不自动添加光学响应、分光规则或方向限制。
- 边可指定单值 `angle_deg` 或候选 `angles_deg`，以及 `length_mm` 或 `lengths_mm`。长度按端口点之间的直线距离计。可设 `min_mm` 和 `max_mm`。推导缺省位置时，方向先试四个轴向，长度按 `step_mm` 抽样，默认为 12.5 mm。两端已固定时直接核对实际角度和长度。
- `distances` 检查机械中心间距，给定 `axis` 为 x 或 y 时采用绝对投影，否则采用欧氏距离。支持非负 `tol_mm`。模型数值比较余量为 10⁻⁷ mm 或度。
- 检查矩形包络间隙、板边、非端点器件对光路的遮挡和光束越界。遮挡按光线半径向各侧扩张矩形，角点检查偏保守。允许自由空间中的光线彼此穿越。未核多束相互作用、镜面法向和端点器件内部遮挡。

## 状态与复核

`pass` 给出一份通过所述几何条件的布局。`fail` 表示发现直接矛盾，或声明的有限候选域已穷尽。分束模板的结论只适用于其串接方案。`unknown` 表示试探范围、预算或实现能力不足，不能断言全局无解。输入格式错误直接报错。每条 `routes` 记录端点、传播角、长度和半径。SVG 的器件及光路悬停提示可与结果坐标复核。所有状态都保留 `manufacturing_released=false`。

```sh
python3 -B -m unittest discover -s tests -p test_placement.py
```
