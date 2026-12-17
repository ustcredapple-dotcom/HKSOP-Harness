---
name: optics-graph-design
description: 根据实验目标建立 OpticalGraph，计算各端口的功率、偏振、频移、孔径及高斯光斑，交付可重放的原理图。
---

执行前遵守 [本插件常驻规则](../../rules/AGENTS.md)。宿主已经注入时不重复加载。

# 光路原理设计

先把需求写成 HKSOP/0.7 输入截面、输出截面与约束，未指定的中间结构留给未知映射。可用 Harness 3 的 hksop api query 查询物理操作，用 hksop api search 递归展开自定义规则。检查调节秩、工作点与锁定误差，失败时只替换相关子图并复算。向下游交接可追迹的 OpticalGraph 时保留设计版本和未决条件。仅安装本插件时可以直接构造后端光图。

阅读 [光学速查](references/optical-graph-cheatsheet.md)。把方案写成返回 OpticalGraph 的无参数函数。给可吸收的废光指定终端，使用同一条物理通道表达双通。分别核对正反向的频移与偏振。

激光头分光、AOM 移频或直通保偏输出先看 [分光与猫眼设计清单](references/laser-aom-optics.md)。可在新目录生成三路起点，再将其中 `graph.py` 改成项目参数。

```sh
python3 scripts/run_design.py --example laser-aom -o laser-design
python3 scripts/run_design.py --input laser-design/graph.py -o laser-design
```

在本技能目录使用下列入口。文件路径可使用绝对路径。

```sh
python3 scripts/optical_graph_render.py graph.py --func build_graph -o gallery.html --svg schematic.svg --json trace.json
```
