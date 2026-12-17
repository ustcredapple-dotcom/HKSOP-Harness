---
name: board-auto-layout
description: 将通过体检的图装入指定板型，安排 LS30 和手部净空，校验 M6 孔并生成原生工程。
---

执行前遵守 [本插件常驻规则](../../rules/AGENTS.md)。宿主已经注入时不重复加载。

# 二维面包板布局

收到 Harness 3 设计记录时先核对 source_rev，保留端口方向、指定间距、板面上限和可变传播距离。将排板后的真实光程回写候选并复算光学条件。只通过二维包络的候选仍需逐件核验安装孔与三维干涉。

先读 [接口与孔位](references/board-contract.md)。从 trace.json 恢复原始约束并重算有效性，按给定板型与高度策略求解。审阅每个原生待确认项。

激光头多路分光、AOM 或直通保偏板先读 [选型与排板清单](references/laser-aom-board.md)。用 `--laser-aom-plan` 单独输出候选、待核项和布局目标。已核实的平面保偏梳状分光可显式传入 --selection 绑定器件和预留孔。其他拓扑按清单逐件核对候选与实际排板的差异，保留未解决项。

```sh
python3 scripts/optical_graph_to_board.py trace.json --laser-aom-plan -o selection
```

通用排板在本技能目录使用下列入口。文件路径可使用绝对路径。

```sh
python3 scripts/optical_graph_to_board.py trace.json --board 450x350 --pitch 12.5 --height-policy auto -o board
```
