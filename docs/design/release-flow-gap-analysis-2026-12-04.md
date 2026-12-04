# mobe 发布流程现状评估、缺口清单与 0.5.5.5 交接任务书（2026-12-04）

状态：WIP 交接文档（基于 `dev` 提交 `594e05fecd`，2026-12-04；下一阶段开发交由 `gagameow` 执行）。
相关设计与规则：[发布规则](../guides/release-rules.md)、
[Wheel 分发链路](../guides/wheel-distribution.md)、
[GitHub 开发迁移规划](github-development-migration-2026-11-15.md)、
[0.5.5.4 原生 wheel 发布计划](native-wheel-publication-0554.md)、
Draft PR #151（PyPI 只发 stable 设计，尚未合入 `dev`）。

## 1. 总体结论与负责人裁定（2026-12-04）

**当前发布流程尚未完善，暂不具备在 GitHub 上完成正式版本或三轨（`stable` / `nightly` / `internal`）发布的能力。**

2026-11-25 开发主线迁至当前 GitHub 仓库后，原内部 Forgejo 仓库及全部 `.forgejo/workflows/` 发布工作流已随归档停用；截至 `594e05fecd`，仓库已完成产品改名（PR #152）并跑通了 PyPI `mobe 0.0.0` 占位包的 OIDC 审批上传通道（PR #150、#153），但 GitHub-native 的正式发版入口、Windows/Linux/macOS 五平台原生 wheel 构建矩阵、R2/GitHub Release/PyPI 正式发布、以及配套的客户端升级与文档更新均未落地。

### 负责人最新裁定（Allen，2026-12-04）

- **首个 `mobe` 正式版本号为 `0.5.5.5`**（原待定项 O4 / Q3 正式定案；tag 为 `v0.5.5.5`）。
- **`0.5.5.5` 的发布接受 CI 红**：本次发版的核心目标是**打通并验证整条 GitHub-native 发布链路**（构建 → 校验 → R2 → GitHub Release → PyPI → 公网安装）。
  - 边界：仍须如实记录发布候选 SHA 的实际 CI 状态（不伪报 PASS，也不永久放宽分支保护规则）；静态发版门禁（tag 唯一性、`VERSION` 匹配、五平台闭集、SHA-256 一致性、`sourceRemote` 校验）仍须严格执行。
- **下一步开发交接给 `gagameow`**：由 `gagameow` 按本文第 5 节的施工包推进 PyPI 正式发布与 Windows / Linux / macOS 五平台 Release。

## 2. 已就位部分（实测现状）

| 能力 | 现状（实测） | 依据 |
| --- | --- | --- |
| 产品改名 | 已合入 `dev`，包名、CLI、构建钩子、安装脚本与校验脚本已切换为 `mobe` | PR #152、`pyproject.toml`、`install.sh`、`install.ps1` |
| 分支与标签规则 | `.github/git-flow.json`（`dev-first`）与 `.github/rulesets/{dev,main,track-tags,version-tags}.json` 已入库 | `.github/git-flow.json`、`.github/rulesets/` |
| PyPI 占位通道 | `.github/workflows/pypi-publish.yml` 已合入 `dev`；GitHub `pypi` 审批环境与 PyPI Trusted Publisher 已绑定；`mobe 0.0.0` 占位包已 dry-run 并上传成功 | PR #150、#153、PR #151 记录 |
| PyPI 正式发版设计 | 负责人已批准 D1（stable 去 `+g`，三方字节一致）、D2（`pypi` 审批环境）、D3（PyPI 安装仅提示 `uv tool upgrade mobe`） | Draft PR #151（尚未合入 `dev`） |
| 消费侧 `cp312-abi3` 兼容 | `install.sh`、`install.ps1`、`scripts/ci/publish_wheels.py`、`scripts/ci/verify_tailcat_wheels.py` 已同时接受 `py3-none` 与 `cp312-abi3`（固定 `--python 3.12`） | 上述脚本源码 |

## 3. Secrets 审计与迁移现状（2026-12-04 实测）

通过 Forgejo API 与 GitHub API 只读核对（两平台 Actions Secrets 均为只写不可读，API 只返回名称不返回明文值，因此无法自动导出迁移，需维护者在 GitHub 手动新建）：

- **GitHub 仓库当前状态**：仓库级 Actions Secrets 为 **0 个**；`pypi` environment Secrets 为 **0 个**（PyPI 使用 OIDC Trusted Publishing，无需 API token）。
- **Forgejo 原有 16 个 repo secrets 分类处置**：

| 分类 | Secret 名称 | 处置与说明 |
| --- | --- | --- |
| **0.5.5.5 必需（R2 分发）** | `R2_ENDPOINT`、`R2_BUCKET`、`R2_ACCESS_KEY_ID`、`R2_SECRET_ACCESS_KEY` | **需在 GitHub 新建**（仓库级或受保护 `release` environment）；供 `publish_wheels.py` 与 `publish_installers.py` 上传 wheel 和安装脚本 |
| **0.5.5.5 受保护 tag 推送（已就位 App，待存私钥 Secret）** | GitHub App `mobe-release-bot`（App ID `6056195`，Client ID `Iv23liSrxpDfsBLrspba`） | 已安装到仓库并已加入 `version tags: immutable`（`28083897`）与 `track tags: maintainers only`（`28083901`）两条 ruleset 的 `bypass_actors`（2026-12-04 实测生效）；还需维护者把 App 私钥（`.pem`）存入仓库 Secret `RELEASE_APP_PRIVATE_KEY`（并可存 `RELEASE_APP_CLIENT_ID` 或在 workflow 引用 `Iv23liSrxpDfsBLrspba`） |
| **后续按需（credentialed E2E）** | 原 Lark App / Chat ID / Headscale preauth key（4 个） | 0.5.5.5 流程验证不阻塞；后续迁移 `e2e-macos-credentialed` 时按新产品前缀 `MOBE_E2E_*` 在 GitHub 新建 |
| **已退役（无需迁移）** | `GH_PUBLISH_TOKEN`、`PKG_PUBLISH_USER`、`PKG_PUBLISH_TOKEN`、`HOMEPAGE_*`（2 个）、Tailnet CI 凭据（3 个） | 分别对应旧 Forgejo→GitHub 快照推送、已归档 Forgejo registry 与旧内部 runner，不再迁入 GitHub |

## 4. 缺口清单

### A. GitHub Actions 发布工作流缺失（核心阻塞）

当前 `.github/workflows/` 仅有 7 个工作流：`gate.yml`、`nightly-full.yml`、`pr-hygiene.yml`、`architecture-review.yml`、`windows-smoke.yml`、`windows-suite.yml`、`pypi-publish.yml`。以下发布链路工作流全部缺失：

1. **缺少 `release-tag.yml`（正式发版唯一入口）**
   - `.github/git-flow.json` 声明 `entryWorkflow: "release-tag.yml"`，但文件不存在。
   - 缺口：需实现 `workflow_dispatch`（输入 `tag=v<VERSION>`、完整 40 位 `sha`、`dry_run` 默认 `true`），包含静态门（tag 未存在、`VERSION` 匹配、`dev` 祖先链校验、`CHANGELOG.md` 校验）、创建不可变 `v<VERSION>` tag、单 writer 推进 `stable`（含 `nightly` 保底）、创建正式与轨道 GitHub Release，并显式派发后续构建与发布工作流。
2. **缺少 Windows / Linux / macOS 五平台原生 wheel 构建与发布工作流（原 `wheel-release.yml`）**
   - `src/mobe/gui_build_hook.py` 要求 native actor engine 的构建宿主与目标 OS/架构严格一致，不能在单一 runner 上交叉编译五个平台；Linux 双架构须在 `manylinux2014` 环境中构建并校验 GLIBC ≤ 2.17 且无 `libpython` 依赖。
   - 缺口：需在 GitHub-hosted runner 上建立五平台闭集矩阵：
     - macOS：`macosx_13_0_arm64`、`macosx_13_0_x86_64`
     - Linux：`manylinux_2_17_x86_64.manylinux2014_x86_64`、`manylinux_2_17_aarch64.manylinux2014_aarch64`
     - Windows：`win_amd64`
   - 显式设置 `MOBE_BUILD_SOURCE_REMOTE` 为公网仓库，汇总运行 `scripts/ci/verify_tailcat_wheels.py`，再串行发布至 R2（`scripts/ci/publish_wheels.py`）与对应 track 的 GitHub Release。
   - 按 D1 区分版本戳：`stable` 不带 `+g<sha7>`，`nightly` / `internal` 保留 `+g<sha7>`。
3. **缺少 `pypi-publish.yml` 的 `target: release` 正式目标**
   - 当前 `pypi-publish.yml` 的 `inputs.target` 仅有 `placeholder`（构建 `packaging/pypi-placeholder` 0.0.0）。
   - 缺口：需按 PR #151 增加 `target: release`（及 `tag` 输入），从已发布的 stable GitHub Release 下载 5 个无 `+g` 的 `.whl` 与 `SHA256SUMS`（不重新构建，确保 GitHub Release / R2 / PyPI 三方 SHA-256 完全一致），校验摘要、仅含 wheel 不含 sdist、执行隔离冒烟测试，再经 `pypi` 审批环境通过 OIDC 上传。
4. **缺少安装脚本自动发布与漂移检查工作流（原 `release-install-scripts.yml`）**
   - `scripts/ci/publish_installers.py` 已在仓库内，但无对应 GitHub Actions 工作流在 `install.sh` / `install.ps1` 变更或手动触发时上传到 R2 并执行 `--check` 漂移核对。
5. **缺少 `internal` / `nightly` 轨道自动推进与 E2E 闸门（可在 0.5.5.5 之后补齐）**
   - `gate.yml`（`dev` push）目前只跑合并门，不推进 `internal` 指针也不派发 wheel 构建。
   - 缺少 `release-nightly-promote.yml`，且原 `e2e-macos-isolated.yml`、`e2e-macos-credentialed.yml` 尚未迁入 GitHub。

### B. 构建、发布脚本与客户端升级代码缺口

6. **D1（stable 去掉 `+g<sha7>`）全链路未适配**
   - `scripts/build/build-wheel.sh` 固定写入 `X.Y.Z+g<short7>`，不支持为 `stable` 构建无 `+g` 版本；
   - `src/mobe/gui_build_hook.py` 需核对无 `+g` 干净树与有 `+g` 临时戳树两种模式的边界；
   - `scripts/ci/attach_wheel_assets.py`（L573）硬校验 `--version` 必须以 `+g<sha7>` 结尾，且仍默认从已归档的内部 Forgejo PyPI registry 拉取 wheel；
   - `install.sh`、`install.ps1`、`scripts/ci/publish_wheels.py`、`scripts/ci/verify_tailcat_wheels.py` 及升级逻辑需补充无 `+g` stable 文件名与有 `+g` nightly/internal 文件名的双向回归测试。
7. **D3（PyPI 安装识别与升级提示）未实现**
   - `src/mobe/core/app/updates/installation.py` 与 `src/mobe/cli/commands/upgrade/commands.py` 目前仅围绕 `direct_url.json` 与 git URL（`OFFICIAL_GIT_URL`）判断升级；
   - 缺口：未识别来自 PyPI、无 `install.json` 回执的安装，也未实现「提示 `uv tool upgrade mobe`、绝不切回 R2 轨道」的行为与回归测试。
8. **遗留 Forgejo 耦合脚本与常量未清理或迁移**
   - `src/mobe/kernel/impl/facts/update_source.py` 与 `src/mobe/core/app/updates/installation.py` 仍保留 `DEFAULT_GIT_URL = FORGEJO_GIT_URL` 及 `UPGRADE_SOURCES["forgejo"]`；
   - `scripts/ci/attach_wheel_assets.py` 仍依赖已归档 Forgejo registry，需改为直接消费 GitHub Actions 构建产物目录；
   - `scripts/ci/github_publish.py`（原内部→公网 denylist 快照发布器，按 D9 已退役）与 `scripts/verify/` 的 5 个旧验证脚本（KP-191）待清理或裁定。

### C. 文档与现状滞后

9. **发布文档与现状脱节，且 PR #151 尚未合入**
   - `docs/guides/release-rules.md` 与 `docs/guides/wheel-distribution.md` 仍以 Forgejo CI 与 Forgejo registry 为主线；
   - 当前 GitHub Releases 上 `stable`、`nightly`、`internal` 仍停留在约 1 个月前的旧名称构建，`Latest` 为 `v0.5.4`。
   - 原生桌面壳自动签名/公证工作流（`scripts/build/package-macos-shell.sh` / `packaging/clients/`）不在本次 0.5.5.5 阻塞路径内，后续另行接入。

## 5. 交接给 `gagameow` 的施工包（目标：完成 `0.5.5.5` 全链路验证发布）

前置条件（由仓库管理员完成）：
- 将 `mobe-release-bot`（App ID `6056195`、Client ID `Iv23liSrxpDfsBLrspba`，已加入两条 tag ruleset bypass）的私钥 `.pem` 写入 GitHub Secret `RELEASE_APP_PRIVATE_KEY`（可选同步写 `RELEASE_APP_CLIENT_ID`）。
- 如本轮包含 R2 分发，在 GitHub 仓库新建 `R2_ENDPOINT`、`R2_BUCKET`、`R2_ACCESS_KEY_ID`、`R2_SECRET_ACCESS_KEY`（如决定 0.5.5.5 先仅走 GitHub Release + PyPI，则 R2 Secrets 不阻塞）。

### 包 1：版本准备与设计合入（`0.5.5.5`）
- 合入 Draft PR #151（`docs/design/pypi-release-stable-2026-12-03.md`），将 O4 记为已定案 `0.5.5.5`。
- 将 `VERSION` 更新为 `0.5.5.5`，补齐 `CHANGELOG.md` 的 `0.5.5.5` 段落（包含改名破坏性升级与从旧版卸载/迁移说明）。

### 包 2：D1 构建与发布脚本改造（去 Forgejo 耦合）
- 改造 `scripts/build/build-wheel.sh`：支持 `--no-stamp`（或 `track=stable` 时不追加 `+g<short7>`），`nightly` / `internal` 保持 `+g<short7>`；核对 `src/mobe/gui_build_hook.py` 干净树构建。
- 改造/替换 `scripts/ci/attach_wheel_assets.py`：去掉 Forgejo registry 拉取逻辑，改为直接从本地目录（GitHub Actions 汇总 artifact）读取 5 个 `.whl` 与 `SHA256SUMS` 并原子更新 GitHub Release 附件；按 D1 允许 `stable` 版本不含 `+g`。
- 补充测试：覆盖 `install.sh`、`install.ps1`、`publish_wheels.py`、`verify_tailcat_wheels.py` 对「`stable` 无 `+g`」与「`nightly`/`internal` 有 `+g`」的双态解析。

### 包 3：Windows / Linux / macOS 五平台构建与发布工作流
- 新增 `.github/workflows/wheel-release.yml`（支持 `workflow_dispatch` 与被 `release-tag.yml` 显式调用，串行 `cancel-in-progress: false`）：
  - **macOS**：`macos-14` / `macos-15`（arm64）与 `macos-15-intel` 或可用 x86_64 runner（需确认当前 GitHub-hosted 可用 label），产出 `macosx_13_0_arm64` 与 `macosx_13_0_x86_64`；
  - **Linux**：`ubuntu-latest`（x86_64）与 `ubuntu-24.04-arm`（aarch64）分别在对应架构的 `manylinux2014` 容器内构建 Rust native engine + Go tailcat + GUI，产出 `manylinux_2_17_{x86_64,aarch64}.manylinux2014_{x86_64,aarch64}` 并审计 GLIBC ≤ 2.17 与无 `libpython` 依赖；
  - **Windows**：`windows-latest`（amd64），产出 `win_amd64`；
  - 汇总 job：下载 5 个平台 artifact，生成 `SHA256SUMS`，运行 `scripts/ci/verify_tailcat_wheels.py` 与 `wheel_source_remote.py`，随后单 writer 发布至 R2（`scripts/ci/publish_wheels.py`）与对应 GitHub Release。
- 新增 `.github/workflows/release-tag.yml`：实现静态门、`v<VERSION>` 不可变 tag 创建、`stable` 推进（含 `nightly` 保底）、GitHub Release 创建与显式触发 `wheel-release.yml`（默认 `dry_run: true`）。
- 新增 `.github/workflows/release-install-scripts.yml`：发布 `install.sh`、`install.ps1` 及 `.sha256` 至 R2 并跑 `publish_installers.py --check`。

### 包 4：PyPI 正式发布（`pypi-publish.yml`）与客户端 D3
- 扩展 `.github/workflows/pypi-publish.yml`：增加 `target: release` 与 `tag` 输入；下载已发布 `stable` / `v<VERSION>` GitHub Release 的 5 个无 `+g` `.whl` 与 `SHA256SUMS`，校验 5 平台闭集与摘要、拒绝 sdist、在隔离 venv 做冒烟测试（`mobe --version` / `mobe --help`），`dry_run: false` 时经 `pypi` 审批环境执行 `uv publish --trusted-publishing always`。
- 实现 D3：在 `src/mobe/core/app/updates/installation.py` 与 `src/mobe/cli/commands/upgrade/` 中识别 PyPI 安装（无 `install.json` 且非本地/git 安装），`mobe daemon upgrade` 与自动升级只提示 `uv tool upgrade mobe`，不切回 R2 轨道，补齐红转绿回归测试。
- 清理 `src/mobe/kernel/impl/facts/update_source.py` 中失效的 Forgejo 默认地址耦合。

### 包 5：`0.5.5.5` 全链路验证发布与文档收口
- 选定 `dev` 上包含包 1–4 的完整 40 位候选 SHA（**按负责人裁定，本次接受 CI 红，但须在发布记录中如实披露失败项**）。
- 依次执行并留证：
  1. `release-install-scripts.yml` 上传 `mobe` 版 `install.sh` / `install.ps1` 并确认 `--check` 绿；
  2. `release-tag.yml`（先 `dry_run=true`，再正式执行 `tag=v0.5.5.5`）→ 触发 `wheel-release.yml` 产出 5 平台 wheel 并发布至 R2 与 GitHub Release；
  3. `pypi-publish.yml`（`target=release`、`tag=v0.5.5.5`：先 `dry_run=true`，再由负责人审批 `pypi` 环境正式上传）；
  4. 三方一致性核对：GitHub Release、R2（`wheel/stable/`）、PyPI（`mobe==0.5.5.5`）五个 `.whl` 的 SHA-256 逐字节一致；
  5. 公网实装验证：至少覆盖 Windows / Linux / macOS 的 R2 一键安装与 PyPI `uv tool install mobe==0.5.5.5` 冒烟，验证 `mobe --version` 与 `mobe daemon upgrade`（D3 提示）。
- 更新 `docs/guides/release-rules.md` 与 `docs/guides/wheel-distribution.md`，并在 `release-rules.md` 补录 `0.5.5.5` 发布记录（来源 SHA、workflow run ID、5 个 wheel 的 SHA-256、CI 实态说明）。
- （后续迭代，不阻塞 0.5.5.5）：补齐 `internal` / `nightly` 自动推进与 `e2e-macos-isolated` / `e2e-macos-credentialed` 迁移，清理退役的 `github_publish.py` 与 KP-191。
