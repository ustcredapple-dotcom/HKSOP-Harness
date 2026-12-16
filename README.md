# HKSOP Harness

[English](README.en.md) · [在线展示](https://ustcredapple-dotcom.github.io/HKSOP-Harness/) · [光学模型](docs/physics.md) · [参数与交付](docs/design-workflow.md) · [使用条款](LICENSE)

用一份设计输入生成光路原理图、实际距离追迹、面包板布局、可旋转的三维审阅页、孔位与器件清单。**第一次使用只需要 Python 3.11 或更高版本。** 核心流程离线运行，不需要账号、API 密钥、AI 客户端或预装元件库。

## 从这里开始

下载并解压 [main 源码](https://github.com/ustcredapple-dotcom/HKSOP-Harness/archive/refs/heads/main.zip)，或在终端执行前两行。进入项目目录后启动 Studio。

```bash
git clone --depth 1 https://github.com/ustcredapple-dotcom/HKSOP-Harness.git
cd HKSOP-Harness
python3 harness.py studio
```

Windows 可用 `py -3.12 harness.py studio`。浏览器会打开本机页面。若没有自动打开，可访问终端打印的地址。服务只监听本机，按 Ctrl+C 退出。

1. 打开 399 nm 五路示例，调整光源、射频范围、支路、功率下限和可用板面。频移填写**最终输出频移**，双程 +160 MHz 对应 +80 MHz 单次频移。
2. 按「生成设计」，查看筛选结果、每路功率、偏振、频移、未决项及平面和三维视图。可切换语言、缩放、旋转和点选。
3. 下载审阅 ZIP，解压后打开 `index.html`。保留 `input.json`，下次可重新导入。关闭 Studio 前请下载需要的文件。

示例参数是演示值。100 mW 输入、10% 入口分流、每次 80% 衍射效率时，三条双程和两条单程按等输出分配，模型给出各约 **10.99 mW** 的耦合头入射功率。光纤远端功率和实际消光比需要测量。

## 批处理与复核

```bash
python3 harness.py doctor
python3 harness.py design examples/quickstart/399.json -o results/uv
python3 harness.py verify results/uv
python3 harness.py design examples/quickstart/focus.json -o results/focus
python3 harness.py design --request "556 nm 100 mW 双程 +160 MHz，单程 -80 MHz，直通 0 MHz" -o results/green
```

使用新建或空的输出目录。短句输入支持上例的固定格式。新方案可用 [JSON](examples/quickstart/399.json) 或通过 [OpticalGraph](docs/specs/optical-graph-v1.0-spec.md) 表达。任意文字实验目标可交给已装插件的 AI 客户端建图。复杂多源、空间折转和闭合支路请参阅[高级工作流](docs/design-workflow.md)。

## 需要 STEP 或实物库时

- **参考 STEP** 可用 Python 3.12 虚拟环境，执行 `python3 -m pip install ".[cad]"`，然后在设计命令中增加 `--cad`。程序校核实体、通光、板孔并回读 STEP。几何按设计包络生成。
- **公开原生引擎** 需要 Git、Node.js 20+ 和网络。执行 `python3 harness.py setup-core ../HKSOP` 获取锁定版本的计算代码与公开套件记录。已有目录不会被覆盖。普通离线设计可跳过。
- **真实器件** 用显式手动配置核对公开库中的具体套件。需要制造时，逐件核实授权 CAD、型号、安装基准、损耗、运动空间和全部光束，再运行[严格三维审查](plugins/hksop-step3-manufacture/skills/json-to-3d-verify/references/clearance.md)和[交付检查](plugins/hksop-step3-manufacture/skills/export-packages/references/packages.md)。

```bash
python3 harness.py design examples/quickstart/399.json --native ../HKSOP --cad -o results/uv-checked
python3 scripts/optical_graph_to_board.py examples/pm-fiber-1x3-532/graph.py --func build_graph --root ../HKSOP --profile public-manual --board 450x350 --pitch 12.5 -o results/pm532
```

**交付边界**　Studio 和 `hksop design` 输出设计审阅版，保留 `manufacturing_released: false`。参考件不会自动获得采购型号。示例设计通过只代表声明的模型与约束通过。真实机构和未给出参数必须单独验收。

![HKSOP 光学设计示例](docs/assets/cover-zh.png)

[532 nm 实模案例](examples/pm-fiber-1x3-532/README.md) · [AI21-C](https://ustcredapple-dotcom.github.io/HKSOP-Harness/AI21.html) · [L50](https://ustcredapple-dotcom.github.io/HKSOP-Harness/L50.html) · [LX7](https://ustcredapple-dotcom.github.io/HKSOP-Harness/LX7.html)

现有用户请看[插件部署、版本兼容与升级](docs/design-workflow.md)及[架构](docs/architecture.md)。仓库公开可访问，版权和分发范围见 [LICENSE](LICENSE)。
