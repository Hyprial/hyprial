# hyprial → mobe 改名：执行任务书（WIP）

本文件是改名 PR 的任务书，供新的 agent session 执行。依据是
[改名设计记录](../../docs/design/product-rename-mobe-2026-12-03.md)，两者冲突时以设计记录为准。
改名脚本完成后，本文件改写为脚本的使用说明。负责人：Allen；任务书写于 2026-12-03。

## 给执行 agent 的 prompt

> 你在 `Hyprial/mobe` 仓库执行产品改名 hyprial → mobe。这是一次破坏性迁移，一次完成。
> 开工前通读以下文件：
> - `AGENTS.md`
> - `GLOSSARY.md`
> - `docs/design/product-rename-mobe-2026-12-03.md`：决定 R1–R9、对照表、方法与验证清单。
> - 本任务书全文。
>
> **分支**
> - 在 `refactor/rename-mobe` 上工作，它对应 Draft PR。负责人授权推送到这个分支。
> - 先合并最新 `dev`。不要 force push，不要 rebase 已推送的提交。
> - 保持 Draft，由负责人决定何时转为 ready。
>
> **交付物**
> 1. `scripts/rename/` 下一个可重复运行的改名脚本和一份机器可读的改名清单。清单包含：
>    规则、每条规则的预期匹配数、排除路径、保护模式、人工判定结果。
>    要求：
>    - 脚本幂等：对已改名的树再跑一次，不产生任何改动。
>    - 某条规则的实际匹配数与预期不符就停止。
>    - 改名后的标识撞名就停止，交人工定名。需要检查常量、环境变量、错误码和文件名，
>      重点是 `HYPRIAL_*` 与 `HARNESS_BRIDGE_*` 都会变成 `MOBE_*`。
> 2. 在本分支上实际运行脚本得到的改名提交。脚本与运行结果分两个提交，便于审阅和在途分支复用。
> 3. 防回流 CI 门禁。白名单以外出现 `hyprial`、`harness-bridge` 或 `harness_bridge` 即失败；
>    白名单只减不增，并与基线分支比较。
>    以 `tests/tooling/architecture/rename/` 中上一次改名（h2b → hyprial）的契约测试为蓝本，
>    把它们演进为 hyprial → mobe，不要另起一套。
> 4. CHANGELOG 的 Unreleased 段写破坏性变更说明：先卸载旧版本，再全新安装；
>    旧的 `~/.hyprial` 和旧服务不读、不迁移、不清理。
> 5. 残留报告：每一处剩余的旧名都写明所在位置和理由。
>
> **执行顺序**（设计记录 5.1）
> 1. 移动路径：`src/hyprial`、`crates/hyprial-*`、`sidecar/hyprial-tailcat`（含 `cmd/hyprial-tailcat*`），
>    以及文件名中带 `hyprial` 的其他文件。
>    例如 `.agents/skills/hyprial-*`、`contract/e2e/_hyprial_resolution.py`、`scripts/verify/check_hyprial_merge_residuals.py`、
>    `scripts/build/docker/Dockerfile.hyprial-worker`、测试文件名、`docs/design/hyprial-login-design.md`。
>    改了文件名，就同步更新所有指向它的链接。
> 2. Python import：用 `scripts/refactor` 已钉住的 LibCST 1.9.0 做前缀改名（`libcst.tool codemod rename.RenameCommand`）。
>    并行参数要写成 `-j8`，不能写成 `-j 8`。需要一个 `.libcst.codemod.yaml`，用完不要提交。
>    改名设计 3.1 节实测过：import 用 AST 改是可靠的。
> 3. 按规则替换文本。顺序固定，更具体的规则先执行：
>    `HyprialOS` / `Hyprial OS` / `hyprialos` → `mobe`；
>    `HARNESS_BRIDGE` → `MOBE`；
>    `harness-bridge` / `harness_bridge` / `Harness Bridge` → `mobe`；
>    `HYPRIAL` → `MOBE`；
>    `Hyprial` 后面紧跟大写字母、数字、`_` 或 `-` 时 → `Mobe`；
>    其余独立的 `Hyprial` 进入人工判定清单（指产品就改为 `mobe`，指公司就保留）；
>    `hyprial` → `mobe`。
>    对照表中的特定条目以设计记录第 4 节为准，例如：
>    - launchd 标签：`com.hyprial.hyprial.daemon` → `com.hyprial.mobe.daemon`
>    - HTTP 头：`X-Hyprial-*` → `X-Mobe-*`
>    - MCP 工具前缀：`mcp__harness-bridge__` → `mcp__mobe__`
>    - Go 模块路径：`github.com/Hyprial/mobe/sidecar/mobe-tailcat`（R9）
> 4. 锁文件只用工具重新生成，不手工编辑：`uv lock`、`cargo generate-lockfile` 或 `cargo update -w`、`npm install --package-lock-only`、`go mod tidy`。
> 5. 生成残留报告，运行验证。
>
> **保护模式**：以下匹配一律不改。脚本先把它们遮住，替换完再还原。
> - 公司域名：`([a-z0-9-]+\.)*hyprial\.(com|ai)`，包括邮箱和 `users.noreply.code.hyprial.com`。
> - 反向域名前缀 `com.hyprial.`，只保护公司段。
> - GitHub 组织 `Hyprial/`。
> - Forgejo 历史引用：`HyprialOS/<repo>`，以及指向 `code.hyprial.com/...`、`git.internal.hyprial.com/...` 的链接。
>   例外：作为运行时标识的 Go 模块路径要改，见 R9。
> - `Hyprial Tech`、`Hyprial（拟像未来）`、`拟像未来（上海）人工智能科技有限公司`。
> - 外部仓库名 `harness-bridge-py`、`harness-bridge-ts`，以及以它们开头的名字。
>
> **排除路径**（R6，原字节不动）：
> - `gui/evidence/`、`scripts/archived/`
> - `scripts/refactor/` 中带 `source_sha256` 或 SHA 钉住的快照，例如 `module-map.original.json`、`preview/`。
>   先逐个确认文件属于快照再排除。
> - CHANGELOG 中已发布版本的段落
> - `docs/design/product-rename-mobe-2026-12-03.md`、`docs/design/mobe-logo/`、`docs/assets/brand/hyprial-lockup-*.png`
> - 本任务书
>
> **必须停下来问负责人，不要自行决定**：
> - 远端服务会校验或参与签名的字符串，改了可能使旧服务端拒绝。
>   先列清单，附文件、行号和用途，等待确认。可疑例子：
>   - `identity/impl/user_key/binding.py` 的 `"hyprial-user-key"`
>   - `identity/impl/device/client/http.py` 的 `"hyprial-mtls-"`
>   - 发往 `auth.hyprial.com`、`agents.hyprial.com`、`model.hyprial.ai`、`derpmap.hyprial.ai` 的 client_id、scope、audience、头部
>   - QQ 等平台适配器的 `User-Agent`
>   - Lark 应用配置
> - `edge/hyprial-dl`：Cloudflare worker 名 `hyprial-dl` 和 R2 bucket `hyprial-releases` 是已部署的基础设施，建议保留。
>   worker 和安装脚本中的 wheel 文件名模式、`HYPRIAL_TRACK` 等改动不会自动部署，但下一次部署就会生效。
>   在 PR 里写明：部署必须等第一个 `mobe` wheel 发布之后。
> - GUI 品牌资源：`gui/src/assets/brand/hyprial-mark*.svg`、`hyprial-lock-full.png`、`themes/hyprial-v5.css`。
>   只改文件名和标识符，不重画图像。在 PR 中列出仍显示旧品牌的图像，留作后续。
> - 任何撞名，以及任何超出设计记录第 4 节对照表的新类别。
>
> **验证**（设计记录第 8 节，逐项报告 PASS / FAIL / BLOCKED / NOT_RUN；skip 不是结论）：
> - 改名前先在 `dev` 上记录失败基线，改名后对比失败集合，说明每一个新增失败。
>   全量 `uv run --with libcst==1.9.0 pytest tests/` 很慢：在后台运行，或按目录分片运行，不要被 600 秒的超时截断。
> - `uv run ruff check .`
> - 结构门：`check_structural_limits.py`、`check_module_boundaries.py`、`check_gui_request_paths.mjs`、`check_gui_mock_source.mjs`，以及新的防回流门。
> - `./contract/run-all.sh --isolated-only`
> - GUI：`npm --prefix gui` 的类型检查、单元测试、构建；能跑浏览器测试就跑。
> - Rust：`cargo build`、`cargo test`，以及编译 native 扩展。
>   Go：sidecar 的构建与测试。上一个 session 的容器里没有 Go；装不上就报 BLOCKED，不要伪造。
> - 构建 wheel，在隔离 home 中全新安装，然后运行 `mobe init`、`mobe doctor`，启动 daemon，运行 `mobe agent list`。
> - 残留报告为空（白名单以外）。
> - 能做到的话，让一个 harness 挂载 `mobe` MCP server，调用 `mcp__mobe__` 工具。
>
> **红线**：
> - 所有测试使用隔离的 home、socket、端口和缓存。
> - 绝不读取、改写或清理任何现有的 `~/.hyprial`、生产 daemon、Lark App、凭据或用户级配置。
> - 不新增行内注释，决策写进文件头决策块。
> - PR 正文首行写 `Submitted-by: agent:claude-code`，并写 `Skill-Impact`（`.agents/skills` 会改名）
>   和 `Contract-Impact`（线路标识全部改名，是破坏性变更）。
>
> **协调**：
> - 改名要在模块结构迁移（`docs/design/module-structure-target-2026-12-03.md`）第 1 步之前合入。
>   开工时检查 `dev` 上该迁移的进度。如果它已经开始，先停下来报告。
> - 合入前请负责人短暂冻结其他合并，再从最新的 `dev` 重新运行脚本，生成最终提交。
>
> **完成后的人工修订**（规则覆盖不到）：
> - `GLOSSARY.md` 的 mobe 与 Hyprial 两行：规则替换后，“改名不涉及 CLI 与 Python 包 …”和
>   “命令、包名与仓库名中的 `hyprial` 是技术标识”会变成错话。改写为：命令、包、仓库都已是 `mobe`，
>   `hyprial` 只出现在公司标识中。
> - `README.md` 第 33 行 “The command-line tool, the Python package and this repository are named `hyprial`.”
>   与 `docs/i18n/README.zh-CN.md` 第 34 行“命令行工具、Python 包和本仓库名为 `hyprial`。”：改名后已是同义反复，删除即可。
> - `docs/guides/release-rules.md` 与 `wheel-distribution.md` 中的安装示例，按改名后的实际命令核对一遍。

## 已知背景

- GitHub 仓库已改名为 `Hyprial/mobe`（2026-12-03）。Forgejo `HyprialOS/hyprial` 已归档，不在其上运行（R9）。
- PyPI 项目 `mobe` 由 `.github/workflows/pypi-publish.yml` 经 OIDC 发布。占位包 `mobe 0.0.0` 见
  `packaging/pypi-placeholder/`。改名不改这两处。
- Q3（破坏性版本的版本号）尚未决定。改名 PR 不改 `VERSION`。
