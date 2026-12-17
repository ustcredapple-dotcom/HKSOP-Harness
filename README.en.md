# HKSOP Harness

[简体中文](README.md) · [Showcase](https://ustcredapple-dotcom.github.io/HKSOP-Harness/?lang=en) · [Input and output](docs/design-workflow.md) · [Terms](LICENSE)

**Harness 3 uses HKSOP Language 0.7 to represent inputs, output goals and constraints.** An AI client can propose decompositions of an unknown mapping. The offline engines compare candidates, solve parameters, evaluate tolerances and return structured evidence. Python 3.11+ is sufficient for the core workflow.

[Architecture](docs/architecture.md) · [Components](components/README.md) · [Rewrite search](docs/rewrite.md) · [Revision history](docs/design-db.md)

```sh
python3 harness.py design examples/requirements-399.json -o results/fiber
python3 harness.py verify results/fiber
python3 harness.py design examples/novel-rewrite.json -o results/steer
python3 harness.py diagnose examples/locked-mirror.json --row head.dx
```

Open **Language 0.7** in Studio to edit the 399 nm three-output request. Inspect the local power-control rank, board drawing and unknowns. The second request defines a differential steering topology entirely in data. Review `tried` for the failed and successful candidates. Replay confirms reproducibility. Physical performance and manufacturing approval require independent evidence.

## First design

```sh
git clone --depth 1 https://github.com/ustcredapple-dotcom/HKSOP-Harness.git
cd HKSOP-Harness
python3 harness.py studio
```

Alternatively, [download the source](https://github.com/ustcredapple-dotcom/HKSOP-Harness/archive/refs/heads/main.zip), extract it and run the last command in that directory. On Windows use `py -3.12 harness.py studio` with Python 3.12. The editor listens only on the local loopback interface. Open the printed URL if your browser does not launch. Select **English** to switch languages.

Edit the source, RF range, outputs, power floors and board constraints. Enter the **final shift** for each output. A double-pass output of +160 MHz uses +80 MHz per pass. Generate the design and inspect the schematic, plan, rotatable assembly, diagnostics and output table. Download the review ZIP before closing Studio with Ctrl+C. Open the extracted `index.html` offline and keep `input.json` to edit the design again.

The five-arm 399 nm example uses three double passes and two single passes. With a 100 mW input, a 10% initial tap and 80% efficiency per diffraction, the equal-weight outputs reach about 10.99 mW each at the receiving heads. These are illustrative model inputs and predicted incident powers. Measure delivered power and polarization extinction separately.

## Command line

```sh
python3 harness.py doctor
python3 harness.py design examples/quickstart/399.json -o results/uv
python3 harness.py verify results/uv
python3 harness.py design examples/quickstart/focus.json -o results/focus
python3 harness.py design --request "556 nm 100 mW DP +160 MHz, SP -80 MHz, DIR 0 MHz" -o results/green
```

Use new or empty folders. The short request parser accepts the grammar above. Use JSON for specific constraints. More general topologies can use the [OpticalGraph API](docs/specs/optical-graph-v1.0-spec.md) or an agent to author a graph.

## Optional CAD and public component library

In a Python 3.12 virtual environment, install `python3 -m pip install ".[cad]"` for STEP generation and readback. The optional Core setup needs Git, Node.js 20+ and network access. It retrieves pinned public planning code and catalog records into a new directory.

```sh
python3 harness.py setup-core ../HKSOP
python3 harness.py design examples/quickstart/399.json --native ../HKSOP --cad -o results/uv-checked
python3 scripts/optical_graph_to_board.py examples/pm-fiber-1x3-532/graph.py --func build_graph --root ../HKSOP --profile public-manual --board 450x350 --pitch 12.5 -o results/pm532
```

Studio and `hksop design` produce **engineering reviews** with `manufacturing_released: false`. The CAD models represent dimensional envelopes. The optional native cross-check preserves provisional hardware as pending. Manufacturing requires registered supplier models, verified interfaces, actual alignment and optical parameters, and separate [clearance](plugins/hksop-step3-manufacture/skills/json-to-3d-verify/references/clearance.md) and [release](plugins/hksop-step3-manufacture/skills/export-packages/references/packages.md) evidence.

![HKSOP optical design example](docs/assets/cover-en.png)

[532 nm assembly](examples/pm-fiber-1x3-532/README.md) · [AI21-C](https://ustcredapple-dotcom.github.io/HKSOP-Harness/AI21.html) · [L50](https://ustcredapple-dotcom.github.io/HKSOP-Harness/L50.html) · [LX7](https://ustcredapple-dotcom.github.io/HKSOP-Harness/LX7.html) · [Architecture](docs/architecture.md) · [Compatibility](compatibility.json)

The repository is publicly accessible. See [LICENSE](LICENSE) for copyright and distribution terms.
