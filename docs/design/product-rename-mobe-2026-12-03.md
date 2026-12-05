# 产品改名：hyprial → mobe（一次性破坏性迁移）

- 日期：2026-12-03
- 状态：负责人已定方向（Allen，2026-12-03）；第 7 节待定问题在实施前答复
- 前置：产品名定为 mobe（[mobe 标志设计记录](mobe-logo/README.md)，2026-11-24）；README 与 GLOSSARY 已改（PR #134）
- 范围：仓库内所有指向产品的 `hyprial` 与更早的产品名 `harness-bridge` 标识，包括命令、发布包、Python 包、本机状态、线路协议与契约、其他语言、文档；不含公司标识

## 1. 为什么一次改完

mobe 是正式产品名，Hyprial（拟像未来）只作公司名。代码里的 `hyprial` 指的是产品，留着会让命令、文档和界面长期说两种话。

逐层渐进改名需要为每一层写兼容和迁移：旧 home 迁到新 home，旧服务标签换成新的，新旧版本 daemon 混在同一网络里时的协议兼容。负责人选择破坏性迁移：新版本使用新的 home `~/.mobe` 和新的环境变量 `MOBE_*`，与旧数据完全隔开，不读、不改、不迁移旧数据。这样不必写兼容代码，一次就能改完。

## 2. 负责人裁决（2026-12-03）

| # | 裁决 |
|---|---|
| R1 | 一次性完成全部改名：命令、发布包、Python 包、本机状态、线路协议与契约、Rust/Go/GUI、文档。 |
| R2 | 破坏性迁移。不写迁移步骤，不读旧 home，不与旧版本组网。旧的 `~/.hyprial`、旧服务和旧命令原样保留，不自动清理；文档说明先卸载旧版本，再全新安装。 |
| R3 | 公司标识不改：`hyprial.com`、`dl.hyprial.com`、`model.hyprial.ai`、`code.hyprial.com` 主机名、版权行 `Hyprial Tech`、法律主体 `拟像未来（上海）人工智能科技有限公司`。反向域名标签里的公司段同样保留（`com.hyprial.*`）。 |
| R4 | GitHub 仓库改名为 `Hyprial/mobe`（时机见第 6 节）。 |
| R5 | 发布包名改为 `mobe`。公网 PyPI 先占名（第 6 节），实际分发渠道不变。 |
| R6 | 只追加（WORM）材料与历史快照不改写：`docs/notes/`、`docs/evidence/`、`gui/evidence/`、`scripts/archived/`、refactor 工具里用 SHA 钉住的快照，以及 CHANGELOG 中已发布版本的段落。 |
| R7 | 不保留 `hyprial` 命令或 `hyprial` Python 包作为兼容别名。旧安装仍有自己的 `hyprial` 命令，新安装只有 `mobe`。 |
| R8 | 更早的产品名 Harness Bridge 一并改为 mobe：MCP server 名 `harness-bridge` 改为 `mobe`，agent 看到的工具前缀从 `mcp__harness-bridge__` 变为 `mcp__mobe__`；`HARNESS_BRIDGE_*` 常量、harness 扩展名和文档标题同样改名。指向内部仓库地址的链接按 Q2 处理。 |
| R9 | 只处理 GitHub 仓库（原 Q2，2026-12-03）。Forgejo 上的 `HyprialOS/hyprial` 已归档，不再改名，也不在其上运行改名。文档里指向 `code.hyprial.com/HyprialOS/…` 的链接是历史引用，原样保留；作为运行时标识的 Forgejo 路径改为 GitHub 路径，例如 Go 模块路径改为 `github.com/Hyprial/mobe/sidecar/mobe-tailcat`。 |

## 3. 现状盘点（2026-12-03，`dev` @ `28c4e4d7`）

全仓库共 56,878 处 `hyprial`（不区分大小写），分布在 5,000 多个文件里。

| 层 | 规模 | 例子 |
|---|---|---|
| 命令与文案 | src 603 处、tests 467 处 `hyprial <子命令>` | `hyprial agent create`；入口 `hyprial = "hyprial.cli:main"`；`inventory.py` 的 `info_name="hyprial"` |
| 发布包 | pyproject、安装脚本、Forgejo 包仓库、升级逻辑 | `name = "hyprial"`；`code.hyprial.com/api/packages/HyprialOS/pypi`；`uv tool install` |
| Python 包 | 3,548 个文件、16,157 行 import；2,044 处 `"hyprial.x"` 模块名字符串；1,938 处 `src/hyprial/…` 路径字符串 | `from hyprial.kernel import …`；`monkeypatch.setattr("hyprial.daemon.impl…")` |
| 本机状态 | home、服务标签、单元名、harness 配置里的启动参数 | `~/.hyprial`；`com.hyprial.hyprial.daemon`；`hyprial.service`；`hyprial-autoupdate.service`；`-m hyprial.daemon.impl.mcp.entry` |
| 环境变量 | 363 个 | `HYPRIAL_HOME`（1,050 处）、`HYPRIAL_OWNER`、`HYPRIAL_TRACK` |
| 线路协议与契约 | Zenoh key、HTTP 头、OpenAPI 扩展、schema id、错误码 | `hyprial/v1/…`；`X-Hyprial-Request-Id`；`x-hyprial-examples`（契约里 282 处）；`hyprial/provider-key/envelope/v1`；`HYPRIAL_HOME_IN_USE` |
| Rust | 2 个 crate 与扩展模块名 | `crates/hyprial-core`、`crates/hyprial-py`；`hyprial._core.actors` |
| Go | sidecar 二进制与模块路径 | `hyprial-tailcat`；`code.hyprial.com/HyprialOS/harness-bridge/sidecar/hyprial-tailcat` |
| GUI | 36 个文件、230 处 | `@hyprial/gui-app`；`hyprialScenario`；`'hyprial-dev'` |
| 更早的产品名 Harness Bridge | 672 处（不区分大小写），分布在 docs、tests、src、sidecar、contract 等目录 | MCP server 名 `harness-bridge`、`HARNESS_BRIDGE_MCP_SERVER_NAME`、`HARNESS_BRIDGE_EXTENSION`、`harness_bridge.ts`；文档标题 "Harness Bridge"；内部仓库链接 `code.hyprial.com/HyprialOS/harness-bridge/…` |
| 文档 | 400 个文件 | 首字母大写的 `Hyprial` 在 docs 中有 274 处，既可能指产品也可能指公司 |

### 3.1 实测：LibCST 改 Python 包名

在 `dev` 的临时副本上执行 `git mv src/hyprial src/mobe`，再对 `src`、`tests`、`scripts` 运行 LibCST 1.9.0 的 `rename.RenameCommand`：

- 处理 5,435 个文件，失败 0，用时 4 分钟（8 进程）；改动 3,495 个文件、15,966 行。
- 改名后 `import mobe.cli`、`mobe.daemon`、`mobe.shell` 成功。
- `tests/kernel`：未改名基线有 81 failed / 49 errors（本机未编译 native 扩展）；改名后多出 10 个失败，全部来自 AST 改不到的字符串：`src/hyprial/…` 路径、按路径登记的白名单，以及 `hyprial._core` 扩展模块名。
- 仍有 102 个文件含 `from hyprial…`：写在字符串里交给子进程执行的代码，以及本次没有扫的 `contract/e2e`。

结论：import 用 AST 改是可靠的；路径、模块名字符串和其他语言要靠按规则替换来补，再用测试确认。

### 3.2 写死的路径字符串从哪里来

本仓库用大量静态守卫维持架构规则（深模块边界、行内注释、单一请求路径、地址解析的唯一所有者等）。守卫测试把产品源码当文本读取，白名单和基线按文件路径登记例外，测试里还会搭建模拟仓库来测试 CI 脚本，所以需要用 `src/hyprial/…` 指名文件。这些字符串格式固定，可以按前缀替换；只有第 R6 条的历史快照必须排除。

## 4. 新旧名称对照

替换规则按下表执行，大小写分别处理。同一行里出现多种写法时，以更具体的规则优先（例如先换 `HyprialOS`，再换 `Hyprial`）。

| 类别 | 旧 | 新 |
|---|---|---|
| 命令 | `hyprial` | `mobe` |
| 发布包 / wheel | `hyprial` | `mobe` |
| Python 包 | `src/hyprial/`、`hyprial.*` | `src/mobe/`、`mobe.*` |
| Python 标识符 | `hyprial_home` 等 | `mobe_home` 等 |
| home | `~/.hyprial` | `~/.mobe` |
| 环境变量 | `HYPRIAL_*` | `MOBE_*` |
| 错误码 | `HYPRIAL_*` | `MOBE_*` |
| launchd 标签 | `com.hyprial.hyprial.daemon`、`com.hyprial.hyprial.autoupdate` | `com.hyprial.mobe.daemon`、`com.hyprial.mobe.autoupdate` |
| systemd 单元 | `hyprial.service`、`hyprial-<id>.service`、`hyprial-autoupdate.service` | `mobe.service`、`mobe-<id>.service`、`mobe-autoupdate.service` |
| Zenoh key | `hyprial/v1/…` | `mobe/v1/…` |
| HTTP 头 | `X-Hyprial-*` | `X-Mobe-*` |
| OpenAPI 扩展 | `x-hyprial-*` | `x-mobe-*` |
| schema id | `hyprial/…/v1` | `mobe/…/v1` |
| Rust crate | `hyprial-core`、`hyprial-py`、`hyprial._core` | `mobe-core`、`mobe-py`、`mobe._core` |
| Go sidecar | `hyprial-tailcat` | `mobe-tailcat` |
| GUI 包与标识符 | `@hyprial/gui-app`、`hyprialScenario` | `@mobe/gui-app`、`mobeScenario` |
| MCP server 与工具前缀 | `harness-bridge`、`mcp__harness-bridge__` | `mobe`、`mcp__mobe__` |
| 更早产品名的常量与扩展 | `HARNESS_BRIDGE_*`、`harness_bridge.ts`、"Harness Bridge" | `MOBE_*`、`mobe.ts`、mobe |
| 产品名（文档） | `HyprialOS`、`Hyprial OS`、指产品的 `Hyprial` | `mobe`（一律小写） |
| 公司（不改） | `hyprial.com` 等域名、`Hyprial Tech`、指公司的 `Hyprial` | 保持不变 |

文档中首字母大写的 `Hyprial` 无法由规则判断指的是产品还是公司。脚本把这些出现位置列成清单，按"指产品就改为 mobe，指公司就保留"逐条判定，判定结果写进改名清单。

## 5. 实施方法

### 5.1 改名脚本

在 `scripts/rename/` 提交一个可以重复运行的改名脚本，以及一份改名清单（规则、预期匹配数、排除路径、人工判定结果）。脚本按顺序执行：

1. 移动文件和目录：`src/hyprial`、`crates/hyprial-*`、`sidecar/hyprial-tailcat`，以及文件名中带 `hyprial` 的其他文件。
2. Python import：用 LibCST 前缀改名（复用 `scripts/refactor` 已钉住的 LibCST 1.9.0）。
3. 按第 4 节规则替换文本：路径、模块名字符串、环境变量、协议标识、标识符、文案，以及 Rust、Go、TypeScript、JSON、TOML、YAML、Markdown 文件。每条规则记录实际匹配数，与清单中的预期不符就停下。`HYPRIAL_*` 和 `HARNESS_BRIDGE_*` 都会变成 `MOBE_*`，脚本在替换前检查改名后是否撞名（包括常量、环境变量、错误码和文件名），撞名就停下，交人工定名。
4. 锁文件不手工编辑：`uv.lock`、`Cargo.lock`、`package-lock.json`、`go.sum` 用各自的工具重新生成。
5. 输出残留报告：剩下的每处 `hyprial` 或 `harness-bridge` 都必须落在排除路径或公司标识白名单里，并写明理由。

脚本对同一棵树重复运行，结果不再变化（幂等）。在途分支可以在自己的分支上运行同一脚本，再合并改名后的 `dev`，而不是对 3,500 个文件逐个 rebase。

### 5.2 防止回流

新增一个 CI 门禁：产品代码、测试、契约和现行文档中，出现白名单以外的 `hyprial` 或 `harness-bridge` 就失败。白名单只减不增，与基线分支比较。

### 5.3 与在途开发线的关系

[目标模块结构与迁移](module-structure-target-2026-12-03.md)会把 `src/hyprial/` 下的模块分多个 PR 逐步移到 `core/` 和三圈结构。改名只替换顶层的 `hyprial` 前缀，不涉及内部目录结构，两件事互不依赖；但两者都会大面积修改 `src/` 下的路径，同时进行会持续冲突。

建议：改名 PR 在重构第 1 步之前合入。合入前冻结其他合并一小段时间，从最新的 `dev` 重新生成一次改动；合入后，在途分支各自运行改名脚本，再合并 `dev`。重构计划中写的 `src/hyprial/…` 路径由改名脚本一并更新。

### 5.4 在哪个仓库运行

只在 GitHub 仓库上运行（R9）。照 R6 排除 `docs/notes/`、`docs/evidence/`、`gui/evidence/` 和 `scripts/archived/`。合入最新 `dev` 后核对到 GitHub 仓库已跟踪 `docs/notes/ast-migration-2026-12-03/pac-draft.json`，该快照按原字节保留。

与 Forgejo 交互的脚本（例如 `scripts/ci/attach_wheel_assets.py`、`scripts/ci/github_publish.py`、`scripts/ci/cancel-queue-plan.py`、`scripts/verify/tagaccept.sh`）随 Forgejo 归档已不再使用。它们是否退役另行处理，改名只替换其中的产品名。

## 6. 发布与外部操作

| 操作 | 由谁做 | 时机 |
|---|---|---|
| 公网 PyPI 占名 `mobe` | 有 PyPI 账号的维护者 | 现在即可。项目目前不往公网 PyPI 发布，占名是为了防止别人抢注。安装链路在内部包仓库之后回落到公网 PyPI，有人抢注同名包时会被错装。 |
| Forgejo 包仓库里的包名改为 `mobe` | 有发布权限的维护者 | 第一次以 `mobe` 发布时 |
| GitHub 仓库改名为 `Hyprial/mobe` | 仓库管理员 | 改名 PR 开工前（负责人 2026-12-03 决定立即执行）。GitHub 会把旧的网页、git 和 API 地址重定向到新地址；只要不再新建名为 `Hyprial/hyprial` 的仓库，重定向就一直有效 |
| `dl.hyprial.com` 上的安装脚本和 wheel 文件名 | 发布链 | 改名后的第一个正式版本 |
| CHANGELOG 破坏性变更说明、卸载旧版本的步骤 | 改名 PR | 与改名同时 |

PyPI 不能只占名不上传：项目名在第一次上传成功后才存在，`https://pypi.org/manage/project/mobe/settings/` 也要到那时才能打开。做法是上传一个占位版本，例如 `mobe 0.0.0`，描述里写明正式安装方式；或者在 PyPI 账号里为 `mobe` 设置 Trusted Publisher（pending publisher），但 pending publisher 不保留名字，在第一次上传之前别人仍然可以注册。2026-12-03 查询 `https://pypi.org/pypi/mobe/json` 返回 404，该名字仍未被注册。

### 首个正式版本的卸载与安装

旧版经 uv 安装的用户先备份 `~/.hyprial`，再执行 `hyprial daemon stop`。若曾注册 daemon 系统服务，使用 `hyprial daemon service uninstall` 卸载。确认 `uv tool list` 中有旧包后执行 `uv tool uninstall hyprial`。其他安装方式应使用其原卸载程序。保留旧 home，以便按原版本恢复。

正式发布后执行 `uv tool install mobe==0.5.5.5`、`mobe init`、`mobe login`。新节点使用独立的 `~/.mobe` 或 `MOBE_HOME`；旧凭据和旧收件箱保留在旧 home。重新加入组织并配置新节点，各节点使用相同一代协议组网。

## 7. 已定问题

Q1 见 R8，Q2 见 R9。负责人于 2026-12-04 确定 Q3：在当前版本线上发布，首个正式版本为 `0.5.5.5`，标签为 `v0.5.5.5`。

## 8. 验证

改名 PR 必须报告以下各项的 PASS / FAIL / BLOCKED，未执行的写 NOT_RUN：

- 全量 `uv run --with libcst==1.9.0 pytest tests/`（已编译 native 扩展）、`uv run ruff check .`，以及改名前后失败集合的对比。
- `./contract/run-all.sh --isolated-only`。
- 结构门禁、模块边界、GUI 请求路径与 mock 数据来源门禁，以及第 5.2 节的新门禁。
- GUI：类型检查、单元测试、构建、浏览器测试。
- Rust：`cargo build`、`cargo test`；Go：sidecar 的构建与测试。
- wheel 构建，并在隔离 home 中全新安装后执行 `mobe init`、`mobe login`（在可用时）、`mobe doctor`、启动 daemon、`mobe agent list`。
- 残留报告为空（白名单以外没有 `hyprial` 或 `harness-bridge`）。
- 至少一个 harness（Claude Code 或 Codex）实际挂载 `mobe` MCP server，agent 能调用 `mcp__mobe__` 工具收发一条消息。

所有测试使用隔离的 home、socket、端口和缓存，绝不读取、改写或清理任何机器上现有的 `~/.hyprial`、生产 daemon、Lark App 或凭据。

## 9. 证据状态

第 3 节的数字是 2026-12-03 在 `dev`（`28c4e4d7`，以及 LibCST 试跑时的 `e51b6b0f`）上统计的，试跑副本已删除。只追加目录的保护范围见 R6 与第 5.4 节。
