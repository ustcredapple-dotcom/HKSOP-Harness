# 高级可选功能 · 按已核选型做详细器件布局

日常设计从 Harness 的独立入口开始。需要核对原生安装座、转向镜、孔位和光闸预留时，可额外安装公开 HKSOP Core，使用本页的详细布局接口。它读取本机 Core 目录，不需要整库 STEP。命令从 Harness 仓库根目录执行，示例假定 Core 在相邻目录。

## 查看近紫外光纤次选

[UVFC46-UMA1-R1](https://github.com/ustcredapple-dotcom/HKSOP/tree/main/library/standard/uvfc46-uma1-r1) 是 Tier 2 手调准直选项。369 nm 或 399 nm 单线、FC/APC、光高 62.5 mm、追迹及设计光斑直径均小于 4.8 mm 时，Studio 和命令行报告在对应光纤端口显示该选项。离线设计的 `selection.json` 中查看 `fiberAlternatives`。使用原生选型单时，查看 `mechanicalCandidates` 中各端口的 `alternatives`，此时会核对已安装目录。

原手动耦合头和固定准直器仍为各自首选。展示次选不会替换器件或写入主选 BOM。若使用此件，在 Core 中显式指定套件 ID，按[光口与底座基准](https://github.com/ustcredapple-dotcom/HKSOP/blob/main/library/standard/uvfc46-uma1-r1/README.md)重新排板。不同波长须分别调焦。反向耦合效率、保偏轴、消光比、工具行程和尾纤空间须另行验证。原厂图模与总装 STEP 未随公开目录分发。

## 先生成选型单

```bash
export HKSOP_ROOT="$(cd ../HKSOP && pwd)"
python3 -B "$HKSOP_ROOT/hksop.py" catalog build --design-only
python3 -B scripts/optical_graph_to_board.py examples/pm-fiber-1x3-532/graph.py \
  --func build_graph --profile public-manual --pitch 12.5 \
  --laser-aom-plan -o results/review
cp results/review/laser-aom-plan.json results/review/reviewed.json
```

`--profile public-manual` 表示明确选择公开手调支架。已有的电动需求不能借此改为手调。激光方案如已确认连续功率上界，可在生成选型单时传入 `--max-cw-mw`，单位 mW，涵盖调整过程中的最高功率。

逐条检查 `review`。在副本的 `approval.review` 各行填写 `evidence`，写清对应型号、规格书或实测记录以及满足条件的依据，例如 PBS 镀膜波段或保偏轴向、调焦行程与尾纤净空。仅在全部核实后将 `approval.confirmed` 改为布尔值 `true`。程序只校验证据字段齐全，不能鉴定内容或证明现场有货。回执保存完整副本，请控制敏感信息。

只允许编辑上述确认字段。程序会按图模型及 Core 的 `catalog.json`、`catalog-ai-slim.json`、`curation.json` 核对 SHA-256，再重新生成并比对所有候选、参数、孔距与预留要求。需求、图、器件目录或配置发生变化时须重新生成并审核。缺少可用套件、型号未登记、已知波段不合适等情况，填写确认也无法通过。

## 再排板并复核

```bash
python3 -B scripts/optical_graph_to_board.py examples/pm-fiber-1x3-532/graph.py \
  --func build_graph --profile public-manual --board 550x450 \
  --selection results/review/reviewed.json -o results/board
```

请使用新的或空的输出目录。孔距取自选型单，重复传入时必须一致。通过后查看以下文件。

- `reviewed-selection.json` 与 `selection-verification.json` 记录审核输入、实际套件、预留体与独立复核结果。两者须随原生设计包 `native-design.zip` 一起保留。
- `step5_hole_ledger.json`、`step6_board_layout.svg` 分别给出孔位台账与俯视图。`project.zzoptics.json`、`verification.json` 可用于核对 Core 的实际实例和验证状态。

当前可执行范围为平面保偏光纤输入、PBS 串联分光、各输出一片波片和两面转向镜接光纤耦合器的梳状布局。只接受直接落孔且无待建模器件的结果。激光、AOM 等方案可生成预审单，缺少已登记套件或不符合上述拓扑时会明确拒绝排板。

每个指定输出在波片前的末段预留沿光束 50 mm、横向 55 mm、高 95 mm 的光闸空间。四个独立空闲 M6 孔成 25 mm 正方形，对应区域与元件、底座、操作区、尾纤刚性段、其他光束及其他预留体复核，机罩边距 25 mm。复核使用名义尺寸与保守平面投影。预留体不等同于实装光闸，仍须核实实际孔型、高度、行程、布线和装配公差。通过结果保留 `manufacturing_released=false`。

## 普通详细布局

无需选型单时可用 `--hardware hardware.json` 指定以光图节点 ID 为键的机械条件，用 `--rationale brief.md` 传入 UTF-8 设计说明。下方示例适用于本页的 532 nm 图。

```json
{"H_STAGE2":{"actuation":"manual"}}
```

这些选项仅适用于普通布局，不与选型预审或已核选型混用。工具不会按文件名读取测试题的隐含决策。仅加载来源可信的 Python 图脚本，交换数据可用光图 JSON。

运行 CLI 回归可用 `python3 -B tests/selection_checks.py -v`。其中的合成审核文本仅用于临时夹具，不能作为器件审核依据。
