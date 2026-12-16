<div align="center">

<p><strong>简体中文</strong> &nbsp;|&nbsp; <a href="README.en.md">English ↗</a> &nbsp;·&nbsp; <a href="https://ustcredapple-dotcom.github.io/HKSOP-Harness/?lang=zh">交互式封面 ↗</a></p>

<img src="docs/assets/cover-zh.png" alt="HKSOP Harness — 从可执行光路图到三维可加工光机总装" width="100%" />

<p>光路原理 → 二维排板 → 三维核验与制造<br><small>定制件按需介入，入库后返回排板复验</small></p>

<p><a href="#从-532-nm-光纤一分三开始">532 nm 数字设计示例</a> · <a href="https://ustcredapple-dotcom.github.io/HKSOP-Harness/AI21.html">AI21 交互装配</a> · <a href="https://ustcredapple-dotcom.github.io/HKSOP-Harness/L50.html">L50 横装俯仰</a> · <a href="https://ustcredapple-dotcom.github.io/HKSOP-Harness/LX7.html">LX7 位置微调</a> · <a href="#安装到客户端">三端插件安装</a> · <a href="https://github.com/ustcredapple-dotcom/HKSOP">HKSOP 本体</a> · <a href="compatibility.json">兼容清单 v1.5.0</a> · <a href="LICENSE">版权保留</a></p>

</div>

# HKSOP Harness

用一张可执行的光路图，计算端口功率与偏振，生成二维排板和原生 HKSOP 工程，再对真实三维总装做净空检查，导出加工包和装配采购包。四个插件可单独使用，步骤之间通过文件交接。

| 步骤 | 插件 | 交付 |
|---|---|---|
| 1 · 光路原理 | hksop-step1-optics | 原理图、端口追迹、光斑和诊断 |
| 2 · 排板 | hksop-step2-board | 板型、滑台、手位、孔位、原生工程与定制需求 |
| 定制支线 | hksop-custom-part | 转接件任务、加工资料、受控的器件入库 |
| 3 · 三维与制造 | hksop-step3-manufacture | 实体 STEP、光束净空、BOM 和两个交付包 |

## 从 532 nm 光纤一分三开始

下列命令从仓库根目录运行。第一层只需 Python 3.11 或更新版本。

~~~sh
python3 scripts/optical_graph_render.py examples/pm-fiber-1x3-532/graph.py --func build_graph -o results/pm532/gallery.html --svg results/pm532/schematic.svg --json results/pm532/trace.json
python3 tests/optical_graph_acceptance.py
python3 tests/pm_optics_checks.py
~~~

![532 nm 保偏光纤一进三出的光路图](examples/pm-fiber-1x3-532/schematic.svg)

R2 采用东侧输入、南侧三路等距输出。四组双波片用于输入与输出偏振补偿，级间一片 HWP 用于调平。

![450 × 300 mm R2 三维总装](examples/pm-fiber-1x3-532/assembly-preview.png)

R2 底板为 450 × 300 × 12.5 mm，M6 孔距 12.5 mm，光高 62.5 mm，三路输出间距 112.5 mm。21 段光束的三维最小净空下界为 2.727 mm，设计后截距 5.677 mm，中点至两个机械终点各余 0.50 mm。三维图来自已校核的装配模型。无损模型下 3 mW 输入对应每路 1 mW。实际远端功率和 PER 需在 532 nm 下装调测量。[示例与几何来源](examples/pm-fiber-1x3-532/README.md)

## 激光分光、AOM 移频与直通保偏输出

先用第一条命令生成[可编辑的三路示例](plugins/hksop-step1-optics/skills/optics-graph-design/scripts/examples/laser_aom.py)。556 nm、100 mW 的无损模型给出单程 −80 MHz、直通 0 MHz、双程 +160 MHz，三路各 22.5 mW。修改生成的 `graph.py` 后用 `--input results/laser/graph.py` 替换 `--example laser-aom` 重算。确认光路后，用已配置的 HKSOP 本体执行第二条命令。

~~~sh
python3 plugins/hksop-step1-optics/skills/optics-graph-design/scripts/run_design.py --example laser-aom -o results/laser
python3 scripts/optical_graph_to_board.py results/laser/trace.json --laser-aom-plan --root "$HKSOP_ROOT" -o results/selection
~~~

`laser-aom-plan.json` 按当前目录列出机械候选、光闸位置和缺口。只有已确认连续光上限时才传 `--max-cw-mw`。选型预审独立于通用排板，不生成排板或采购放行。实际光学件要按波段、最大入射和口径复核。

[建图与锁距](plugins/hksop-step1-optics/skills/optics-graph-design/references/laser-aom-optics.md) · [选型与排板](plugins/hksop-step2-board/skills/board-auto-layout/references/laser-aom-board.md) · [实模与离线预览](plugins/hksop-step3-manufacture/skills/json-to-3d-verify/references/laser-board-review.md)

## AI21 双片角度微调块

[打开三维装配](https://ustcredapple-dotcom.github.io/HKSOP-Harness/AI21.html) · [下载离线 HTML](https://github.com/ustcredapple-dotcom/HKSOP-Harness/raw/refs/heads/main/docs/AI21.html) · [21 档选孔表](examples/ai21/ai21-positions.csv) · [定制件输入](examples/ai21/ai21-wishes.json)

选择“看贯穿”，可见 UMA1 的中心 M4×30 穿过两片 Ø4.30 光孔，拧入万能柱中心。两颗 M4×14 分别锁在上片偏心螺孔和柱顶偏心螺孔。拖动“分解”可查看分度销和定心凸台。

在“读刻度”里把 +5° 切到 +6°，观察配孔从上下片各 +5 号变为下片 −4 号、上片 −5 号。俯视逆时针为正，转角为下片孔号 × 11° 减上片孔号 × 10°。柱脚保持固定，实际换档需拆下上件并重插分度销。R2-M1 的调节范围为 ±10°，1° 为设计步距，实物精度待测。

## L50 横装连续俯仰

[打开三维装配](https://ustcredapple-dotcom.github.io/HKSOP-Harness/L50.html) · [下载离线 HTML](https://github.com/ustcredapple-dotcom/HKSOP-Harness/raw/refs/heads/main/docs/L50.html) · [201 点校核表](examples/l50/l50-motion.csv) · [定制件输入](examples/l50/l50-wishes.json)

把俯仰角从 **+3.5°** 改到 **−10°**，观察镜面法线和橙色十字。L50 将 AI21-C 转轴水平放置，UMA1 和 S5 随活动片旋转。理想同轴时，前反射面中心保持在柱轴上方 62.5 mm。点击「调角」查看 M3 暂锁和弧槽 M4 锁紧，再点「上刻度」或「下刻度」读数。每格 1°，±10° 内可连续预设。实物重新调角需依次卸下 S5 和 UMA1，两片微调块可保持套合。

网页以简化外形表示商用镜架。表中数据取自完整 CAD，采样间隔 0.1°，末两列假设侧顶使活动片单侧偏心 30 μm。定位精度和带载锁紧漂移尚待实测。

## LX7 一维位置微调块

[打开三维装配](https://ustcredapple-dotcom.github.io/HKSOP-Harness/LX7.html) · [下载离线 HTML](https://github.com/ustcredapple-dotcom/HKSOP-Harness/raw/refs/heads/main/docs/LX7.html) · [12.5 mm 选格表](examples/lx7/lx7-grid.csv) · [定制件输入](examples/lx7/lx7-wishes.json)

点「按位置选格」，输入 **8 mm**。将柱移到 12.5 mm 的相邻格，转柱和底座 180°，保持 UMA1 朝向，再反向进给 4.5 mm。LX7 单向行程 0–7 mm，两种装法在 5.5–7 mm 之间重叠。换格前需先卸滑块和底座，露出柱脚螺钉。

同格调节时，先退让位端，再用另一端的 M3 推进。轻拧侧面 M3 预锁，复读刻度后交替拧紧两颗长槽 M4。R0 为数字样机，每格 0.25 mm，回差与锁紧偏移仍待实测。

## 对接 HKSOP 本体

本仓库负责设计、验收与插件交接。本体负责原生引擎、元件目录及其授权资产。已联调的目录版本为 **hksop-20261215T071753Z-b42787b8**。上游 main 的已核对版本在 library/catalog-meta.json 中标记为 2026-11-12.standard-restored-no-r8。排板和三维使用兼容清单指定的已生成目录；仅克隆该上游提交还需准备匹配的整理版元件库。[HKSOP 本体](https://github.com/ustcredapple-dotcom/HKSOP) · [兼容版本、文件要求与 SHA-256](compatibility.json)

可在命令行指定 --root，也可设置 HKSOP_ROOT，或把兼容的 HKSOP / HKSOP-refactored 与此仓库并列放置。Node 按 HKSOP_NODE、本体 config/local-environment.json、DeepSeek Harness 自带解释器、系统 PATH 的顺序验证实际可执行性。

~~~sh
export HKSOP_ROOT=/path/to/HKSOP
python3 scripts/optical_graph_to_board.py results/pm532/trace.json --root "$HKSOP_ROOT" --board 450x300 --pitch 12.5 --height-policy fixed -o results/board
python3 plugins/hksop-custom-part/skills/custom-part-cad/scripts/parse_wishes.py results/board/custom-wishes.json -o results/cad-tasks.json
python3 tests/layer2_acceptance.py
python3 tests/pm_layout_checks.py
~~~

三维复验使用安装有 OpenCascade Python 绑定 OCP 和 NumPy 的解释器。用 --vendor 读取自行取得的四种指定型号 STEP，或用 --fetch 从固定的原厂地址获取并核对哈希。将私有几何目录置于仓库之外。已准备好的几何可直接由 HKSOP_FOCUS_ASSETS 指定。

~~~sh
export HKSOP_CAD_PYTHON=/path/to/cad-python
export HKSOP_FOCUS_ASSETS="$HOME/.cache/hksop-harness/pm532"
"$HKSOP_CAD_PYTHON" scripts/prepare_focus_assets.py --root "$HKSOP_ROOT" --vendor /path/to/licensed-models -o "$HKSOP_FOCUS_ASSETS"
VERIFY=plugins/hksop-step3-manufacture/skills/json-to-3d-verify/scripts
python3 "$VERIFY/prepare_geometry.py" results/board/project.zzoptics.json --root "$HKSOP_ROOT" --ledger results/board/step5_hole_ledger.json -o results/geometry
"$HKSOP_CAD_PYTHON" "$VERIFY/check_3d_beam_clearance.py" results/board/project.zzoptics.json --geometry results/geometry/geometry.json --assembly results/release/assembly.step --board-step results/release/board.step -o results/release/beam_clearance_3d.json
python3 tests/plugins_acceptance.py
~~~

完整接力测试包含两个实际 ZIP 的 CRC 和冻结文件校验。需要新建加工包时，使用导出插件的冻结清单接口。[三维复核](plugins/hksop-step3-manufacture/skills/json-to-3d-verify/SKILL.md) · [交付包接口](plugins/hksop-step3-manufacture/skills/export-packages/SKILL.md)

## 安装到客户端

默认操作只显示安装计划。加入 --apply 会复制四个独立插件。以下三条分别对应三个客户端，根据要使用的客户端执行相应一条。

~~~sh
python3 scripts/install_plugins.py --client antigravity --apply
python3 scripts/install_plugins.py --client codex --apply
python3 scripts/install_plugins.py --client dsh --apply
~~~

| 客户端 | 默认目录 | 如何启用 |
|---|---|---|
| Antigravity | ~/.gemini/config/plugins | 在客户端的插件界面启用所需步骤 |
| Codex | ~/.codex/local-marketplaces/hksop/plugins | 已登记 hksop-local 的环境沿用原入口，更新时可追加 `--sync-codex-cache` 同步 `~/.codex/plugins/cache/hksop-local` 并备份旧版缓存。首次使用可在 Codex 添加本仓库的本地市场，再选装四个插件；市场清单位于 .agents/plugins/marketplace.json |
| DeepSeek Harness | ~/.dsh/local-plugins | 在桌面插件管理中选择对应本地 Cordis 包，可逐项启停 |

指定 --target 可将实体文件安装到项目目录。--update --apply 会核对来源后升级已安装的副本或链接；本地改动引起的哈希差异会阻止替换。显式使用 --mode symlink 可改为指向源码的链接。客户端账号、启用列表及全局配置由宿主管理。

## 测试与维护

~~~sh
python3 tests/test_repo_hygiene.py
python3 tests/optical_graph_acceptance.py
python3 tests/pm_optics_checks.py
python3 tests/laser_aom_optics.py
python3 tests/laser_aom_selection.py
python3 tests/plugins_acceptance.py --offline
python3 tests/packaging_regression.py
python3 tests/showcase_acceptance.py
~~~

离线验收在临时目录验证双端清单、四个 Cordis 包、阶段隔离、第 1 棒接力及三端安装升级。完整验收还会运行 HKSOP 原生 verify 和三维终检；如有 HKSOP_VENDOR_DIR 指定的合法本地原厂文件，完整测试会逐件核对哈希，在临时工作区重建调焦头。迁移已有安装时也支持与本体并列的旧版 HKSOP harness 中的原厂文件。其余环境可使用预置的调焦头，或从原厂下载；原厂限制自动下载时使用 --vendor。引擎作者源保留在 `src/` 与 `scripts/`，原生插件保留独立运行所需的受控副本，克隆后即可通过现有本地市场加载。DSH 仓内仅留 16 个宿主包装文件，安装器自动组装 `dist/dsh-plugins/`；不要直接复制 `packaging/dsh/` 作为插件。版本由 `packaging/release.json` 统一管理。源文件修改后运行 `python3 scripts/sync_plugins.py --apply`，再运行 `--check` 和验收。[架构与规范](docs/architecture.md) · [使用与分发条款](LICENSE)

## 双语展示页与维护

[打开交互式展示](https://ustcredapple-dotcom.github.io/HKSOP-Harness/?lang=zh)，或下载 `docs/index.html` 单文件后离线打开。图标、原理图、总装图和字体均已内联，无需联网加载资源。语言按钮同时更新页面、查询参数和本地偏好；支持原理图、三维总装及卷帘对比。GitHub README 使用 PNG 首图，不依赖 SVG 外链加载。

页面文案在 `docs/showcase.i18n.json`，布局在 `docs/showcase.template.html`。`python3 scripts/build_showcase.py` 重建独立页面；静态封面的矢量生成、PNG 导出、来源及检查方法见 [展示页维护](docs/showcase-maintenance.md)。字体按 SIL OFL 1.1 使用；仓库整体未授予开源许可。四插件边界、单源策略、受控副本与防漂移门禁见 [架构说明](docs/architecture.md) 和 [本次治理记录](docs/refactoring-1.3.0.md)。
