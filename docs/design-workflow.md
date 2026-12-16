# 从要求到设计审阅 / Design workflow

[中文入口](../README.md) · [English quick start](../README.en.md) · [光学计算](physics.md) · [详细选型](selection.md)

## 1　输入可验收的目标

启动 `python3 harness.py studio`，从本机网页填写多路分光要求，或在终端传入 JSON。首次运行可用 [399 nm 五路](../examples/quickstart/399.json) 与 [780 nm 聚焦](../examples/quickstart/focus.json) 分别学习分光模板和自定义图。命令行与 Studio 共用求解器。安装到虚拟环境可用 `python3 -m pip install .`，之后在任意目录以 `hksop` 代替 `python3 harness.py`。

| 字段 | 单位和语义 |
| --- | --- |
| `wavelength_nm`, `power_mw` | 真空波长与光源功率，均为正数 |
| `diameter_mm`, `m2`, `height_mm` | 初始光斑直径、光束质量因子和板面以上光轴高度 |
| `efficiency`, `aperture_mm` | 每次 AOM 衍射的选级效率与有效口径。缺省效率为理想值 1 |
| `rf_range_mhz`, `focal_lengths_mm` | 单次驱动频率绝对值范围与候选猫眼焦距列表 |
| `input_dump_fraction`, `trunk_weight` | 入口弃光比例、主干末端分光权重。末端权重默认 1，全部输出分光时可设 0 |
| `pitch_mm`, `board_mm` | 孔距 12.5 或 25，板宽和板高取孔距整数倍。不指定板面时按候选外廓计算 |
| `branches` | 1 至 12 路。每路用 `mode` 指定 SP 单程、DP 双程、DIR 直通或 AUTO，用 `shift_mhz` 指定带正负号的最终频移 |
| `branches[].weight`, `branches[].min_power_mw` | 等效输出相对权重与该耦合头最低入射功率。求解器按每路衍射次数补偿输入分光比 |
| `goals` | 以终点 ID 为键，可约束功率上下限、偏振、波长、频移、位置与方向，以及有模式参数时的重叠和耦合功率 |
| `hardware` | 以器件 ID 为键，可覆盖 `model`、`size_mm` 三维包络、`aperture_mm`、`band_nm`、`rating_mw`。名称由用户提供，采购前仍要核实 |

自定义设计把 `graph`、`goals`、`pitch_mm`、`board_mm` 和 `hardware` 放在同一层。纯光图可以直接输入。已生成的 `graph.json` 仅含原理图，修改完整方案请从 `input.json` 开始。自定义图的终点和端口约定见 [OpticalGraph 规范](specs/optical-graph-v1.0-spec.md)。

## 2　比较候选

分光模板按频移与驱动范围枚举最多 32 个组合，各尝试三种布线间距和两种转向。保留满足光学目标、器件包络、安装孔、预留和板面约束的结果，按板面面积、器件数和总空气段长度排序。`project.json` 中的 `alternatives` 列出各次计算的结果和失败原因。无解表示当前搜索范围内没有合格候选。按失败原因核实输入、器件尺寸、可用面积和距离锁定条件，避免为了通过检查而降低真实实验要求。

独立排板器支持单源、平面直角、沿图展开的树形路径，可处理同段往返。空间折转、多源合束和闭合路径要分别评估。先用光图做光学分析，再按 [排板规范](specs/layer2-auto-layout-spec.md) 对照原生求解器适用范围。谐振腔可做[解析检查](physics.md)。任意三维布局和闭环都没有全自动求解保证。

## 3　解读和复核

```sh
python3 harness.py design examples/quickstart/399.json -o results/review
python3 harness.py verify results/review
```

- 打开 `index.html`，对照 `schematic.svg`、`trace.json` 和 `requirements.json` 查看每路终点、实际距离及未决条件。板面顶视图左下角为坐标原点。
- 对照 `selection.json`、`bom.csv`、`mounts.csv`、两张 `review-*.svg` 核对器件和预留孔。用 `assembly.md` 记录需实测或补充的步骤。请在包外另存注释。
- `verify` 逐文件比对清单中的 SHA-256，再从输入重建光图、方案、追迹和验收结果。仅复算浮点数允许相对或绝对误差 1e-12。清单用于完整性核对，不能证明作者身份。每次改动输入后请生成到新目录。退出码 1 表示候选无解，2 表示输入、环境或文件复核错误。
- 另加 `--cad` 可输出参考板和总装 STEP。另加 `--native ../HKSOP` 可对同一布局调用 Core 复查。在 `native/verification.json` 比较必需和实算连接，逐件处理 `pendingCAD`。这两项的安装见 [README](../README.md)。变更模型后需重新生成，`verify` 不会重新运行外部 CAD 内核。

## 4　从参考件进入工程复核

对公开的保偏分光示例，可通过[带复核记录的器件选型](selection.md)绑定机械套件。复杂 AOM 设计仍需补齐真实器件、零级光终止方式、波段、射频、偏振和调节范围证据。参考包固定保留 `manufacturing_released=false`。取得有权使用的 CAD 后，根据[真实几何复核](../plugins/hksop-step3-manufacture/skills/json-to-3d-verify/references/clearance.md)和[加工交付](../plugins/hksop-step3-manufacture/skills/export-packages/references/packages.md)另行建立严格证据。预演和合成测试夹具都不能放行加工。

## 从 1.5 升级与插件安装

旧版四个插件仍可单独使用。安装客户端与运行 Studio 相互独立。旧布局应保留原图、型号和目录版本，在新目录重算。原生板级脚本改用 `--hardware` 和 `--rationale` 传入机械条件和说明，文件名不会触发隐含决策。仅加载可信来源的 Python 图脚本，交换时优先使用 JSON。

```sh
python3 scripts/install_plugins.py --client codex
python3 scripts/install_plugins.py --client codex --apply
python3 scripts/install_plugins.py --client codex --update --apply
```

第一条只查看计划，新装用第二条，已装升级用第三条。另支持 `antigravity` 和 `dsh`。已有 Codex 本地市场可按需添加 `--sync-codex-cache` 同步版本缓存。安装器保护用户修改。构建与测试入口见[架构](architecture.md)，许可沿用 [LICENSE](../LICENSE)。

## English reference

Use the [five-output brief](../examples/quickstart/399.json) for laser splitting, or the [focus project](../examples/quickstart/focus.json) to specify a graph and named terminal goals. Keep the constraints alongside the graph in the project object. Specify signed final shifts, per-pass AOM efficiency, and lower power bounds at the receiving heads. The planar router searches a bounded set of candidates. Read the rejected alternatives in `project.json`, the predictions in `trace.json` and the open decisions in `selection.json`. Keep the original `input.json` for revisions. Replay the extracted package with `hksop verify <directory>`. The optional native check and reference STEP models leave unverified hardware pending. Use separate mechanical evidence for any production decision.
