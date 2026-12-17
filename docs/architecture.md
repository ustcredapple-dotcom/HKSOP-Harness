# HKSOP Harness 3 · 从需求到可复算设计

**唯一的设计目标**是寻找映射 F，使输出满足 Vout = F(Vin) 和约束 C。用户可把已确定的拓扑、型号、间距和方向直接写成约束，其余决策留给 AI。在 [Language 0.7](../language/HKSOP-0.7.md) 里描述端口、物理量、控制量、扰动、关联和验收条件。[Library](../components/README.md) 提供可追溯的器件记录。Harness 提供计算、搜索、检查和交付工具。AI 在调用端运行。

## 设计循环

1. 把每个截面写成矢量。区分光纤内和耦合前功率、工程约束和假设。初始图可以只有一个 `op: unknown`。没有提供的规格应标成待定。
2. 用 `api query` 按分量查操作，`api select` 按波长和过滤条件查器件。AI 可以写全新的复合映射，展开未知节点、共享实物控制量或尝试不同连接。无需修改搜索器的 Python 代码。
3. 用 `api search` 探索有限规则集合，或使用 `api replace`、`api merge` 逐步编辑。对已支持的被动多路分光约束可以用 `api propose` 自动生成子图、波片角、光阱、候选器件和布局。AI 负责提出未覆盖的物理结构和规则。搜索仅能比较已提供的备选。
4. 对候选编译和正向追迹，反向求可行设定，再核对各项约束。将自由度、噪声贡献和冲突回传给 AI。功率达标和功率可独立调节是两个单独条件。
5. 把端口方位、路径、实际传播距离和器件包络交给布局器。改动位置会改变光程，重新计算光学结果和误差。在同一修订上记录器件候选、空间校核和工程资料。
6. 若缺少真实参数或验证器，结果保留 `unknown`。AI 可调整子图或补入有来源的数据。只有对应的物理与工程条件都得到证明，才能把设计作为搭建依据。

## 程序接口

`python3 harness.py` 和安装后的 `hksop` 使用同一入口。命令 `api ACTION request.json` 对应 `architecture.api.perform(ACTION, request)`，默认输出 JSON。使用 `-o` 保存到新文件。下面的键名可直接用于请求。

| 操作 | 输入与回执 |
| --- | --- |
| `query`、`select` | 前者例如 `{"field":"da","wavelength_nm":399}`。后者例如 `{"kind":"mirror","wavelength_nm":399,"filters":{"diameter_mm":25.4}}`。筛选记录含厂家链接 |
| `create` | `document` 和可选的 `requirements` 生成 [HKSOP-Design/1](design-db.md)。用 `design` 字段传回整条记录 |
| `replace`、`merge`、`rollback` | 分别给出 `map_id, subdocument`、`ids, name`、`rev`。并发编辑传 `expected_rev`。局部替换通过 `bindings` 共享因素。合并建立组合边界，实际共用器件需要新的等效子图并复核 |
| `search` | `document, rules`，可选 `budget`。返回选择路径、失败原因和可行见证。见[新拓扑](rewrite.md) |
| `inspect` | `design` 加可选的 `models, catalogs, standards, targets`，返回同一版本的编译和诊断结果 |
| `layout` | [二维搜索](placement.md)处理有界的位置、端口、角度和距离选择。返回碰撞、缺口或可行的二维坐标 |
| `propose` | [一分多需求](synthesis.md)输入 `document, requirements`。输出名义解、失败尝试、角度、控制秩、功率去向和工程未决状态 |
| `backend` | 把可表示的 `design` 送给 [OpticalGraph](backend.md) 重新追迹。超出可翻译子集的条件会标记待核实 |

## 可复算的工程记录

[设计数据库](design-db.md)以文档和原始需求计算修订号。修改图后旧版派生结果立即失效。案例、模型和标准分别存放，只有显式选择的模型、器件实例和规范才能进入编译。用 `language/standards` 中的规则时需核对其适用范围。[物理模型](models.md)给出 Stokes、近轴传播、频移和功率的约定。

```sh
python3 harness.py check examples/locked-mirror.json
python3 harness.py trace examples/locked-mirror.json
python3 harness.py solve components/steering.json --model ray1@2 --components components/steering-components.json
python3 harness.py api search examples/novel-rewrite.json -o found.json
python3 harness.py issue found.json -o review-found
python3 harness.py verify review-found
```

`diagnose` 分开报告当前工作点、共同设定、联合秩和噪声区间。仿射模型支持同一设定下的稳健检查。[非线性分析](analysis.md)只在工作点做局部计算。预算用尽和不支持的算子不能推出全局无解。命令成功仅说明完成了该操作，应查看返回的状态和范围。审阅包的哈希用于检测更改，不认证作者身份。

[导入工具](migrate.md)可逆保留旧项目。对 `workspace ROOT -o imported` 的结果执行 `screen imported -o candidates.json` 可以逐个追迹节点筛选 LBTEK、追溯空缺原因并保留 Kungshu 原件标识。未获证实的近邻中心波长仅供询价。目录记录不能替代实物通光和装配检验。

## 现有工程入口

旧式光路简报继续由 OpticalGraph 生成候选。新流程用 0.7 模型对所选衍射级次的功率、波长和频移做交叉检查，输出 `design.json`、`optical.hksop.json` 和 `components.json`，连同几何、追迹和选型一起回放。任意 0.7 表达式图并不天然具有实体几何。三维和制造流程只接受具备相应装配资料的工程。见[现有工具使用说明](design-workflow.md)。

## 单源与独立安装 / Authoring and distribution

本仓库选择方案 B，保留 `.agents/plugins/marketplace.json` 的 `./plugins/<name>` 零构建入口。改为纯 `dist/` 入口会要求现有 Codex 市场用户在首次加载前运行构建，因此本次不改变该契约。作者源为 `src/optical_graph`、`src/optical_layout` 和 `scripts/` 的两个设计入口。Step 1 使用光路引擎；Step 2 需复算光路，故使用光路与排板引擎；入库与三维仅分发各自所需的本体定位器。所有受控分发路径逐文件登记在 `scripts/sync_plugins.py::distribution_map()`，禁止额外副本或内容漂移。

**Strategy B preserves zero-build loading from `./plugins/<name>`.** Step 1 needs the graph engine; Step 2 must replay that graph and needs both engines. Intake and 3D receive only the core resolver they actually use. The explicit distribution map is the complete allowlist, with byte-for-byte source checks. This is deliberate runtime distribution, not permission to add arbitrary copies.

Each `plugin.json` owns that plugin's identity, description and prompts; `.codex-plugin/plugin.json` is derived. `packaging/release.json` owns the release version, synchronized into four plugin manifests, four DSH package manifests, `pyproject.toml` and `compatibility.json`. The core catalog remains a separately pinned compatibility input.

~~~sh
python3 scripts/sync_plugins.py --apply
python3 scripts/sync_plugins.py --check
python3 scripts/build_dist.py
~~~

Git 中不再保存 `dsh-plugins/`。`packaging/dsh/` 仅保留每个宿主的四个包装文件：清单、Cordis 补丁、注册入口和说明。`build_dist.py` 从原生插件装配其 `skills`、`rules`、`assets` 及必要 `shared`，写入被忽略的 `dist/dsh-plugins/`。安装器自动完成构建；dry-run 只在临时目录构建，不写客户端目录。生成包与原生包逐字节核对并分别扫描隔离边界。开发用软链接安装仍可显式选择，但 Git 跟踪的文件与插件载荷不得包含软链接。

DSH templates are not installable payloads. The installer builds the four complete Cordis packages on demand. Dry-runs use temporary assembly; copy and explicit developer-link modes use the generated distribution. Local edits and foreign receipts remain protected, including the Codex versioned cache.

DSH 桌面配置可将生成包作为本地 `link:` 依赖加载，在“插件 → 已安装”中分别启停。普通工作区的新对话中，用 `/` 加技能名调用。每份 `cordis.patch.yml` 仅声明自身；账号、模型和路由由宿主管理。

In DSH, add generated packages as local `link:` dependencies in the desktop configuration and enable each under Plugins → Installed. Invoke a skill with `/` plus its name in a new workspace chat. Each Cordis patch declares only its own plugin; accounts, models and routing remain host-managed.

## 规则与资料 / Instructions and references

各插件的 `rules/AGENTS.md` 保存常驻约束。六个 `SKILL.md` 只保留触发条件、执行流程、脚本、交付和检查入口，并指向本插件规则；宿主已注入时不重复读取。DSH 注册入口仍将技能与本阶段规则组合一次，验收会真实加载入口，检查六份最终提示词，不依赖字符串搜到注册函数就判通过。

定制件的 `shared/` 只保留一份俯视渲染、一份风格规范和一份验收复用规则。底板标识、完整加工包和激光打标规范归 Step 3；定制件仅保留四行接口边界。两个同名漂移文档已合并，经比较差异都是失效或缺失链接，工程条款完整保留并恢复指向权威文件。官方 Logo、彩色符号、字体声明及品牌清单均复用 Step 3 原资产。

`docs/library-policy.md` 是保留策略的唯一作者源；为离线独立安装，在 custom-part 和 manufacture 各派生一份按需读取的政策文件，九份原指南不再复写该长段。两阶段都需要的 2D 制图详规以 Step 3 的 `drawing-standard.md` 为作者源，custom-part 仅保留一份受控分发。历史项目位置、旧型号基线、网页交互与总册维护资料移到 `docs/heritage-archive/`，不进入安装包。当前设计依据保留在各技能的 `references/design-guides/`；不以“历史”标签删除仍有效的工程知识。

Standing instructions are loaded once per plugin. Current, task-specific references remain available on demand. Human-only project snapshots and optional web/atlas procedures stay outside installed packages. Shared retention and drawing policies have explicit authoring sources and the minimum controlled copies needed for offline independence.

## 门禁 / Gates

`test_repo_hygiene.py` 保留暂存区与工作文件双扫描、隐私/凭据检查、每个文件小于 2,000,000 字节、无软链接、隔离、定位器与 Cordis 契约。新增规则/技能长段交集、未登记同字节副本、同名语义冲突及 DSH 运行期提示词重复检查。内嵌资源先解码再检查，正文继续检查，不能把 Base64 编码当作隐私豁免。`packaging/semantic-names.json` 只列出确有不同职责的入口文件，按准确路径登记；增加同名文件必须重新说明其用途。

`packaging_regression.py` includes negative fixtures for duplicate files, semantic drift, repeated prompts, unowned build targets, symlinks and modified Codex caches, plus every installed Markdown reference. `showcase_acceptance.py` checks both translations, original embedded assets, brand identity, cover hashes and exact export dimensions. Existing optical, PM, board and native CAD tests retain their assertions.

The full integration test requires the compatible core, Node and a Python interpreter with OCP and NumPy. CAD results are digital verification, not physical power, PER, machining or first-article acceptance.

设计规范 / Specifications: [OpticalGraph](specs/optical-graph-v1.0-spec.md) · [Board layout](specs/layer2-auto-layout-spec.md) · [Plugin boundaries](specs/hksop-4-plugins-spec.md).
