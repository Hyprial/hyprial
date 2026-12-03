# 用 LibCST 迁移目标模块结构

**建议先做第 0 步的边界检查，再批准第 1 步的 PAC 搬迁。** 现有工具可以预演文件、资源和引用的确定性变换。PAC 试点实际移动了虚拟工作区中的 86 个文件，83 个内容哈希相同。仅产品与测试就有 859 个静态 import 站点引用旧包；决定哪些符号进入 PAC 公共面，才决定这些站点应改到哪里。目录移动量与公共面改造量应分别估算。

本文是待审设计。读码与扫描基线为 `bc09f694ffbb4c9b17dc5f4df53830ec7c456742`。[目标结构 §3、§4、§6、§8](module-structure-target-2026-12-03.md) 定义落点与顺序，[架构决议](architecture-boundaries-2026-12-03.md) 定义接口约束。本文以[术语表](../../GLOSSARY.md)及 12 月裁决为准。PAC 持有任务图，messaging 持有 conversation，Cell 声明包括 agent、org 和拟新增的 user。

## 1. 可以直接调用的工具

**读码确认。** `scripts/refactor/run.py` 在 tracked 输入上按 `S1` 至 `S6` 的顺序模拟规则，在同一阶段内按数组顺序执行。`plan` 写出各规则计数、目标路径、输出哈希和逐路径 unified diff。`apply` 要求所选规则为 approved，核对 HEAD、相关路径改动、输入钉值和 token。`verify` 读取执行状态并按 manifest 运行检查，`status` 查看 checkpoint。旧 C0 证据及其 74 个站点属 10 月基线；本次只使用当前树的实测数。[工具说明](../../scripts/refactor/README.md) · [待决清单](../../scripts/refactor/PENDING-DECISIONS.md) · [原工具设计](refactor-c0-and-tooling-2026-10-01.md)

| 已实现 | 能预演的工作和审查边界 |
|---|---|
| `import_module`、`import_symbol` | LibCST 解析绝对、相对、带 alias 的 import 与限定名使用；模块规则可匹配整个前缀。混合导入按符号拆。计数包括改写的语句和模块对象链；歧义、遮蔽等拒绝项逐站点核查。只有所有消费者均有相同目标权限时才适合整包改前缀。 |
| `layout_move` | 文件与资源成组移入虚拟树，重算移动文件的相对 import 以指向原依赖；同批移动的依赖仍需重定向到新身份。`sync_imports`、`reference_updates`、`manifest_updates` 都需要显式输入。逐文件 `sha256` 与目标唯一性在生成时预检。 |
| `symbol_extract`、`class_member_extract`、`facade_export` | 已审定的顶层定义、依赖清单、方法的 `self` 访问分类及 wiring 可机械抽取。按审定列表输出 lazy facade；已有手写 facade 要审查其注册顺序、缓存和导入副作用。 |
| `reference_rule` | Python 精确字符串、`parents[N]`、JSON 字段和清单路径、TOML 字符串键值、固定 `text_span` 可逐项计数。字符串相同但所指不同、拼接表达式、生成物回写都需要单独处理。 |

具体实现见 [imports](../../scripts/refactor/transforms/imports.py)、[layout](../../scripts/refactor/transforms/layout.py)、[references](../../scripts/refactor/transforms/references.py) 和 [scope_policy](../../scripts/refactor/transforms/scope_policy.py)。根 `pyproject.toml`、`AGENTS.md`、`GLOSSARY.md`、`.github/` 受保护，根 `gui/` 不在默认可写表。由对应维护者在同一 PR 修改受保护的活动输入；WORM 证据保留原字节。

## 2. 十步如何施工

下表是**提议**。每行是一项架构步骤，可以有数个可独立回退的 PR。工具阶段编号可在每份独立 manifest 中复用，例如第 1 步的布局使用 `S2`。表中“需补”包括新变换、生成输入或验证能力；仅在现有规则无法表达时才扩展引擎。

| §8 步骤 | 可直接自动化 | 需补的变换或检查 | 必须人工决定与验收 |
|---|---|---|---|
| 0 骨架 | 生成已审定的公共导出与包映射，预演入口引用 | 支持嵌套模块身份、显式允许边、过渡期旧包归属、规则生成和反例测试（§4） | 确定公共契约位置、CLI 同名包切换、GUI 进程边界。此时同时检查旧树和已登记的新树。 |
| 1 PAC | `daemon/impl/pac`、`biz/impl/{routine,workflow}` 的文件与资源搬迁；按消费符号改 import、lazy 表和测试钩子 | 生成内外消费者的不同目标、补资源 owner 和规则 M2/M5；将旧包名也纳入检查 | `pac/contracts/workflow.py` 的 `resolve(tier)`、`validate_model_selection`、`ModelProviderError` 涉及 tier 默认值与错误映射。由 app 注入中性的选择/校验能力，保留 workflow 输入与异常语义；`routine/execution/pac_dispatch.py` 对 daemon 公共面的图操作按 PAC 真实所有权收回。 |
| 2 engine | 移 `kernel/impl/actor_runtime`，更新已审定导出和使用者 | 重定位 `NATIVE_MODULE_IMPORTERS` 唯一合法 importer、wheel/build 和 CI 路径，核验 ABI 载入 | 核对 kernel 消费方并消除向 engine 的反向依赖；审定激活、mailbox、监督的公共面，保留 native 后端可装载性。 |
| 3 messaging | 移 inbox、delivery、conversations、dispatch、user_delivery 中单一归属文件与 fixture | 按新旧路径等价迁移现有 inbox/投递隔离规则和 authority 清单，检查记录与队列分工 | conversation 线确认目录窗口；验收 daemon 的持久投递、恢复与归属键行为，解开对组织存储实现的引用。 |
| 4 edge/api | 移 request_catalog、IPC、MCP、`shell/impl/{request_http,http_contract}` 的实现和明确入口 | 重定向生成器与 CI 输入，重生 OpenAPI 并比较公开投影；另设 M8/A8 契约检查 | #60、#70、A8 线先合或同批协调。审定 MethodSpec 的共享类型和宿主责任；纯搬迁保持请求及错误语义。 |
| 5 cells | 已确定的 cells/org/identity 文件与服务授权符号可移，已分清依赖的方法可抽取 | 拆 OrgFS 领域规则与 `storage/replicated_spaces`，抽 Storage Port；按文件或符号拆 `cells/runtime` 的持久化与承载 | 消化 #97、#84–#86 后审定 user/org 的声明、稳定 ID、授权方写权与恢复。新增 kind、数据变更单独做先红后绿的行为切片；OrgFS → Zenoh → Tailcat 依赖方向保持。 |
| 6 harness runtime/adapters | 叶子 adapter、会话资源与已审定的接口类型可移 | 对 `harnesses/runtime/ports.py` 的 `CellDispatchEnvelope` 等反向依赖提取契约；为 M3/M4 加反例 | 等 #112 S9 后锁定模块；审定 Harness Port 的 I/O、关闭、重连与失败责任，实测对应 harness 生命周期。 |
| 7 agent runtime/provider | 移纯模型绑定和 provider 管理文件，改工厂及导出位置 | 拆模型绑定解析与具体适配器选择/装配，检查 SDK 和动态管理入口 | 与 Magpie 线确认所有权；Agent Cell 经 Agent Runtime，后者经 Provider Port。不得把凭据或原生路径搬进领域契约。 |
| 8 顶层 cli/gui | 迁移客户端模块、包数据、`-m` 与 launcher 调用方 | 切换 CLI 包身份、资源定位及 wheel 入口；检查 M1 与安装态启动 | 第 4 步后裁定 Q1/Q2。`shell/impl/gui/host/local/__init__.py` 在进程内实例化 `RequestHttpServer`；维持 M1 时先完成经 IPC 的交互边界，再移包。 |
| 9 撤旧壳 | 扫旧模块、`_FACADE_EXPORTS`、入口与路径残留；核对导出和资源清单 | 当前没有通用删除规则。按已审定清单删除旧 facade、空壳及旧门禁表项，并运行安装态 import/命令/资源检查 | 完成 `biz/service`、hooks、packaging 等未决归属；同步布局纪律及术语锚点。旧实现、运行时别名和旧路径计数均须逐项销账。 |

## 3. import 图之外的实测清单

**读码与测量。** 在上述 HEAD 用 `git ls-files -z` 枚举输入，用 Python 3.12 `ast.parse` 读取 `src/hyprial/`、`tests/` 的 `.py`，未 import 产品。下表“旧域”是 `kernel|identity|daemon|biz|shell`；“试点”是三个旧 PAC 根及其后代。单位是站点、常量节点、配置项或匹配行，各行可重叠。

| 输入和计数口径 | 实测（旧域或注明范围 / 其中试点） | 处理 |
|---|---:|---|
| `import_module`、`__import__`，按调用末名，第一位置参数 | 118 个调用（所有目标）；83 个字符串常量、35 个其他；字面量直接以三个旧包为目标的 0 个 | 对照 `check_module_boundaries.py::Audit.dynamic_imports` 识别导入别名、相对名和受支持的 lazy 表；变量、关键字或插件目标需跟到生产者。这里包括 `__import__("json")`。 |
| 精确点分的旧域字符串，含可能的属性后缀 | 1,437 / 56 个常量 | `biz/interface.py` 的 `_FACADE_EXPORTS` 与 `TYPE_CHECKING` 导入各自更新。资源包名亦在内。 |
| 测试 `patch` 或 `*.patch` / `setattr` 或 `*.setattr`，首参为上述点分常量 | `patch` 1 / 0，`setattr` 143 / 1 | `tests/daemon/org/network/test_org_network_ipc.py` 的 `_build_service`；`tests/integration/pac/expansion/test_effect_races.py` 的 `resolve_base`。改到**使用者查找绑定的位置**。对象形式、常量变量、`patch.object` 和别名须由另一路索引复核。 |
| 根 `pyproject.toml` | `[project.scripts]` 1 项，`hyprial = "hyprial.cli:main"`；另有 1 个 custom build hook `src/hyprial/gui_build_hook.py`；均与试点无直接绑定 | 解析 TOML，并检查 `[tool.hatch.build.targets.wheel]` 与 uv 缓存输入。从干净 wheel 启动入口和读取资源。 |
| `contract/**` 非二进制文本 | 365 / 18 行 | 包含 runner 的真 import、`contract/e2e/scenarios.json` 的 glob，以及生成的 OpenAPI 中 6 行 `daemon.impl.pac.contracts.workflow.launch` 说明；按来源分别处理。 |
| `scripts/ci/**`、`.github/workflows/**`（另列边界脚本） | 1,142 / 4 行 | 含 `ci-plan.mjs` 和 `unbounded-waits-baseline.json`。按路径、glob、allowlist、生成输入逐项分类；比较同一切片迁移前后所选 CI 套件。 |
| `scripts/ci/check_module_boundaries.py` | 9 / 0 行；源码显式构造 8 个 `IntraRule` 行 | 规则还通过 `DAEMON_IMPL`、`STATIC_KERNEL_SIBLINGS`、`DIRTY_DELIVERY` 拼接路径；0 个文本命中不代表门禁无需改。另核查 `check_windows_portability.py` 的 W020 和 `tests/{actor_boundary,inbox_authority,supervision}_exemptions.json` 的记录。 |
| 根目录与 `docs/**` 的 Markdown（排除 `docs/notes`、`docs/evidence`） | 4,795 / 150 行 | 审核活动索引、指南与术语锚点；设计中的“现状/旧位置”保留历史语义。WORM 只追加证据。 |

**复算口径。** 点分常量按 `hyprial\.(kernel|identity|daemon|biz|shell)(\.\w+)*` 整串匹配。文本两列独立计数，各自每个文件每行至多一次。旧域模式为 `hyprial[./](kernel|identity|daemon|biz|shell)\b|(kernel|identity|daemon|biz|shell)/impl\b`；试点模式为 `(?:hyprial[./])?(?:daemon[./]impl[./]pac|biz[./]impl[./](?:routine|workflow))\b`。因此第二列可命中省略 `hyprial` 的点分名称。含 NUL 的文件不计。以上是候选数；拼接路径、相对 Markdown 链接、`Path(__file__)`、进程 argv `-m`、插件注册和已持久化的启动命令仍需按生产者与读取者成对核对。

对静态 import 另计语句：`from` 先按所在包解析相对层级，再逐 alias 拼出候选子模块；一次语句即使匹配多个名字也只算一次。试点内部 **212** 处、试点外产品 **106** 处、测试 **541** 处。契约 runner 和脚本另查。**推断**：若在所有消费者上直接把 `hyprial.daemon.impl.pac` 替换成 `hyprial.core.domain.pac.impl`，生成的跨域引用仍会穿透私有实现。公共面决定之前，只批准实测的布局预览用途。

## 4. 同一份映射生成 manifest 与门禁

**提议。** 以 §6 每一行作为来源，先做可审查的映射清单。Markdown 中的缩写、并列项和“以 app 为主”只用于定位候选。清单每条含 `step`、基线、来源段落、精确旧路径/符号、目标所有者、目标实现路径、公开符号及其调用方、涉及的 M 规则、资源/字符串/生成物、焦点断言。中置信和一对多的行要拆到文件或 qualified name；记录负责裁定的人与未决项。没有归属的记录留作待决，不进入可执行 manifest。

1. 用同一 HEAD 的 tracked 文件和内容 SHA 展开旧路径，最长路径优先；核对每个输入恰有一个处置、每个目标唯一（含大小写折叠）、父子覆盖无冲突。对 §6 未提及的输入也要登记保留/待决。将消费者分为本域实现、跨域公共符号、测试替身、资源/生成/文档和人工修改；按新归属解析相对导入。
2. 对每一步生成单独的 schema v1 manifest。按需以 `S1` 表达已审定的解耦与导出，`S2` 表达逐文件 `layout_move` 和显式消费方规则。对 scope 不同的消费者需要逐站点或路径受限的 import 规则；现有 `imports.apply_rule` 遍历可写 Python 文件，`source_path` 钉值不能把全局模块替换限制到一个调用方。补作用域选择器及反例，或用能按公共符号唯一定位的现有规则。为每个引用操作登记 `old/new/count`，从真实 `plan` 核对拒绝和匹配数。
3. 从同一份清单派生“路径 → 逻辑模块”和“源模块 → 可依赖公共面”两张表。新包按最长段前缀归属；未搬的旧路径仍映射到已知概念。保持 `Audit.collect/edge` 现有未映射、私有面、lazy provider、native 与 data-area 检查。按每一步**同时**输出注册表变更、规则行、现存违规身份映射及测试输入，随业务移动合入。只迁移既有豁免的路径，保留原因和 witness；对比基线新增边或中途消失的源包导致规则空跑都失败。
4. M 规则的允许面由架构决议固定。生成器只展开其源与目标，不从当前 import 推导许可。示例：步骤 1 输出 `IntraRule("M2/pac-edge", ("hyprial.core.domain.pac",), ("hyprial.core.edge",))`，另将旧 `daemon.impl.harnesses` 等按其目标归属纳入禁边；fixture 必须能使 `pac/contracts/workflow.py` 现有 provider 引用变红。直接和传递加载、父包 `__init__`、lazy 出口应分别验证。

| 规则 | 生成或配套的检查；每行给出应失败的例子 |
|---|---|
| M1 | cli/gui → 只许 kernel 和可独立加载的 Daemon Request 契约；`cli → core.edge.api` 失败。旧入口按真实所有者映射，正常 IPC 调用通过。 |
| M2 | domain 的跨圈依赖仅到审定 runtime/engine 公共面与 kernel；拒绝 domain → edge/app、runtime 私有面和具体 SDK。Cell 直接取 Provider/Harness Port 的例子也应失败。当前 `Audit.edge` 对外部 import 早返回，SDK 禁用需要单独检查。 |
| M3 | runtime → domain 实现失败（含 `TYPE_CHECKING`）；Port 的数据类型归 `runtime/ports`。用 `CellDispatchEnvelope` 的旧依赖作反例。 |
| M4 | adapter 对外只许 runtime/ports、kernel 和本适配器所需外部基础设施；跨入 domain 或运行时实现失败。在本模块内导入自己的实现可通过。 |
| M5 | PAC 仅经公开地址、消息与允许的能力协作；引入 `cells.impl`，或从 facade 转出私有 store，均失败。 |
| M6 | 按 owner 拒绝跨领域 store / repository import；另列 DB/表/文档键读写站点，反例为 PAC 直接打开 Cell 数据库、storage adapter 按 `kind` 解释领域参数。间接 I/O 用隔离存储和调用记录验证。 |
| M7 | 用实现注册/工厂符号清单检查选择点，允许 `core/app` 做组装，拒绝 domain 中选择并构造 provider adapter；配套启动测试验证注入。适配器自身的内部构造不构成跨域选择。 |

M6/M7 的字符串、运行时数据流与构造位置不能单靠 `IntraRule` 证明。M8 单独比较 `edge/api` 生成的契约、错误和 schema，配合 A8 消费者测试。规则代码建议从现有检查器拆出独立数据模块，保留同一个 CI 入口。每条规则至少有允许例、拒绝例和旧/新别名混用的例子；待审基线按 `(rule, source, target, witness)` 的具体差异比对，不能只比总数。旧规则的反例同样必须继续失败。[现行检查器](../../scripts/ci/check_module_boundaries.py) · [现有边界测试](../../tests/tooling/architecture/boundaries/)

## 5. 一次迁移 PR 的执行与回退

1. **固定起点。** 从目标分支新 HEAD 建独立工作树，记录工具、manifest、基线和输入哈希。先跑 `uv run --no-project --python 3.12 python scripts/ci/check_structural_limits.py` 及同前缀的 `scripts/ci/check_module_boundaries.py`。生成当前引用证据，把 `evidence.references_path` 指向该报告；审查拼接与未决项。`_uncovered_references` 按子串与已触及文件过滤，最多列 500 条；另按站点核销。
2. **先预览，后批准。** 用附录命令在新外部目录输出 draft diff。审查实际移动、逐规则计数、新旧公共导出、M 规则变更、运行时资源和人工修改清单。负责人或指定审查者批准具体版本后将相应规则改为 `approved`，在实际执行的隔离树重跑 `plan` 并比较 diff。采用新 `plan.json` 的 token；它绑定 manifest 内容、工具、基线和工作树绝对路径。
3. **执行并核验。** 用 `uv run --project scripts/refactor --python 3.12 python -m scripts.refactor.run apply --manifest "$M" --root . --stage S2 --confirm "$TOKEN"` 执行已审阶段，再以同一入口 `verify --manifest "$M" --root . --stage S2 --run-commands`。按实际阶段替换 `S2`。manifest 的 `verification` 登记必需检查。检查 `.refactor-state` 的输入/输出和 `verified_at`，比较预览与实际工作树（含未跟踪目标）。受保护的配置、生成物、门禁等配套 diff 同 PR 审核；若须改变已钉住的输出，修正规则重新预演。禁止把仅执行了 apply 当作 verify 通过。[执行器](../../scripts/refactor/run.py) · [验收器](../../scripts/refactor/verify.py)
4. **验收整批改动。** 再跑两道结构与边界门；含代码目录最多 7 个直接文件（含同目录数据），代码文件最多 1,000 行。先跑切片焦点，如 `uv run pytest tests/daemon/pac tests/biz/routines tests/integration/pac tests/tooling/architecture/boundaries`；工具扩展加 `tests/tooling/refactor` 焦点回归，行为或门禁改动保存先失败再通过的证据。改 `src/hyprial/` 的实施 PR 在隔离测试环境追加 `uv run --with libcst==1.9.0 pytest tests/`、`uv run ruff check .`。按影响运行 `./contract/run-all.sh --isolated-only`、wheel 安装态资源/入口、CI 选套件测试及真实场景；分别记录 PASS / FAIL / BLOCKED。产品数据、公开字段或生命周期发生变化时独立说明契约与升级影响。
5. **按目录排期。** 切片负责人列出源、目标、反向消费者和共享门禁文件，与在途线核对交集并约定从最后一次 rebase 到合入的短冻结窗口。PAC 先行也要核对间接消费者。steps 4/5/6/7 分别等 API、模型连接/Magpie、#112 S9、Magpie 的具体落点稳定。在途线可继续开发非交集；共用的 gate/清单由该切片整合。按上述步骤号表达先后，不假定相关 PR 已合入。
6. **基线变化与回退。** 用 `git diff --name-status OLD..NEW` 与映射源/目标/消费者求交，在新 HEAD 重算输入、映射、计数、门禁和预览，比对旧审批的语义差异；有差异重新审。工具没有 manifest rebase 命令。避免手工合并生成的 diff。写入中断时保留失败树和 `last-failure.json`（逐文件 replace 可能已写一部分），从同一干净基线重放。已合入的独立切片用 `git revert` 连同门禁与消费者一并回退，依赖它的后继先逆序回退。数据格式变化另出有恢复方案的 PR；单纯回退路径不能恢复持久化语义。

## 6. 对上游文档的修正建议及待裁定项

- **步骤 0 与 8 共用 `hyprial.cli` 身份。** 现有 `src/hyprial/cli.py` 提供 `hyprial.cli:main`；若步骤 0 新建同名包，可能遮蔽入口，边界扫描也会报告 duplicate-module。建议在一次切换中把 `main` 及 `-m` 行为接到新包，再移除同名模块；或者步骤 0 只登记计划身份，推迟物理建包。请裁定采用哪一步切换，以及 Q1/Q2 对 GUI 的选择。
- **§4 的规则行需要检查器先支持。** 现有 `DOMAINS/RANK`、`PUBLIC_FACES` 和 `Audit.collect` 固定了五域及第一层 `impl`，同一域可提前返回；`check_module_boundaries.py` 已有 995 行。请将嵌套模块解析、M6/M7 的补充检查及保留旧规则列为步骤 0 的交付。M2 的圈间限制须与 M5 审定的圈内接口显式区分。
- **§6 的概念映射需给出过渡期所有者。** 建议将 PAC 的 `resolve(tier)` 与模型选择校验单列决定，批准所依赖的中性接口及错误映射，再生成跨模块导出清单。请把 §8 未单列的 `edge/services`、transport、`core/app` 装配、`biz/service` 等逐项指定实施切片；在这些归属完成前，步骤 9 无法撤掉全部旧壳。

## 附录：第 1 步真实 plan

[草稿 manifest（含 86 个文件的 SHA-256）](../notes/ast-migration-2026-12-03/pac-draft.json)。物理布局提议为 `src/hyprial/core/domain/pac/impl/` 接收旧 PAC 内容，`impl/routine/`、`impl/workflow/` 分别接收 `biz/impl` 的两个子树；保留 PAC 原有 `workflows/` 与编译前端 `workflow/` 的不同身份。`validate_manifest.py` 按 `len(moves)` 检查 `expected_matches`，`layout.py` 记录展开后的文件数；逐文件枚举使两者口径一致。两个 draft 规则分别验证布局与页面资源查找。

**复现。** 在上述基线的洁净工作树运行，`M` 指向从本设计 PR 单独取出的 manifest（该文件本身后于基线）。输出写入工作树外的新目录。

```sh
uv sync --project scripts/refactor --python 3.12
out=$(mktemp -d)
uv run --project scripts/refactor --python 3.12 python -m scripts.refactor.run plan \
  --manifest "$M" --root . --stage S2 --output "$out"
sha256sum "$out/diff.patch"
```

| 预览项目 | 观测值 |
|---|---|
| 移动及内容 | 67 + 17 + 2 = 86 个，含 81 个 Python 文件、2 份 YAML、SQL/HTML/JS 各 1；新旧路径共 172 个。 |
| 规则 | `pac.layout` 86/86；`pac.overview.resources` 2/2；0 refused，2 pending，`baseline_match=true`。 |
| 内容差异 | 83 个文件字节相同；`actors/worktrees/__init__.py`、`contracts/expansion/__init__.py` 的相对 import 被重定基，`views/overview.py` 的两个资源 owner 改写。 |
| 原始 diff | 按路径计 172 份，删除/新增分列，56,020 行，2,329,059 字节；`diff.patch` SHA-256 `7d7e74f45c61f386532629a00497722f5b3e6c133c5b0404f63de4aa081a33c9`。 |
| 执行状态 | `plan` 退出 7，`executable=false`。两条规则待批，且试点未配置 C0 的 `evidence.references_path`，`uncovered_evidence_blocked=true`。`applied: 2` 只表示在内存中完成两条模拟。 |

预览中一个资源读取表达式的前后值（从新旧文件 hunk 配对摘录）：

```diff
-        resources.files('hyprial.daemon.impl.pac.views')
+        resources.files('hyprial.core.domain.pac.impl.views')
```

`routine/templates` 使用 `files(__package__)`，`storage/legacy.py` 用 `with_name("legacy_barrier.sql")`；本次预览把消费方与资源一同移动。正式 PAC PR 仍需补 §3 的 import 和字符串消费者、公共面、provider 解耦、M2/M5 与 wheel 资源读取测试。**本次验证到只读 plan 为止**；产品树没有物化移动，运行、兼容性和正式门禁的迁移结果均未测。
