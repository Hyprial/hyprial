# mobe 发布流程现状评估与缺口清单（2026-12-04）

状态：WIP 缺口梳理（基于 `dev` 提交 `594e05fecd`，2026-12-04）。
相关设计与规则：[发布规则](../guides/release-rules.md)、
[Wheel 分发链路](../guides/wheel-distribution.md)、
[GitHub 开发迁移规划](github-development-migration-2026-11-15.md)、
[0.5.5.4 原生 wheel 发布计划](native-wheel-publication-0554.md)、
Draft PR #151（PyPI 只发 stable 设计，尚未合入 `dev`）。

## 1. 总体结论

**当前发布流程尚未完善，暂不具备在 GitHub 上完成正式版本或三轨（`stable` / `nightly` / `internal`）发布的能力。**

2026-11-25 开发主线迁至当前 GitHub 仓库后，原内部 Forgejo 仓库及全部 `.forgejo/workflows/` 发布工作流已随归档停用；截至 `594e05fecd`，仓库已完成产品改名（PR #152）并跑通了 PyPI `mobe 0.0.0` 占位包的 OIDC 审批上传通道（PR #150、#153），但 GitHub-native 的正式发版入口、五平台原生 wheel 构建矩阵、三轨自动推进、R2/GitHub Release/PyPI 正式发布、以及配套的客户端升级与文档更新均未落地。

## 2. 已就位部分（实测现状）

| 能力 | 现状（实测） | 依据 |
| --- | --- | --- |
| 产品改名 | 已合入 `dev`，包名、CLI、构建钩子、安装脚本与校验脚本已切换为 `mobe` | PR #152、`pyproject.toml`、`install.sh`、`install.ps1` |
| 分支与标签规则 | `.github/git-flow.json`（`dev-first`）与 `.github/rulesets/{dev,main,track-tags,version-tags}.json` 已入库 | `.github/git-flow.json`、`.github/rulesets/` |
| PyPI 占位通道 | `.github/workflows/pypi-publish.yml` 已合入 `dev`；GitHub `pypi` 审批环境与 PyPI Trusted Publisher 已绑定；`mobe 0.0.0` 占位包已 dry-run 并上传成功 | PR #150、#153、PR #151 记录 |
| PyPI 正式发版设计 | 负责人已批准 D1（stable 去 `+g`，三方字节一致）、D2（`pypi` 审批环境）、D3（PyPI 安装仅提示 `uv tool upgrade mobe`） | Draft PR #151（尚未合入 `dev`） |
| 消费侧 `cp312-abi3` 兼容 | `install.sh`、`install.ps1`、`scripts/ci/publish_wheels.py`、`scripts/ci/verify_tailcat_wheels.py` 已同时接受 `py3-none` 与 `cp312-abi3`（固定 `--python 3.12`） | 上述脚本源码 |

## 3. 缺口清单

### A. GitHub Actions 发布工作流缺失（核心阻塞）

当前 `.github/workflows/` 仅有 7 个工作流：`gate.yml`、`nightly-full.yml`、`pr-hygiene.yml`、`architecture-review.yml`、`windows-smoke.yml`、`windows-suite.yml`、`pypi-publish.yml`。以下发布链路工作流全部缺失：

1. **缺少 `release-tag.yml`（正式发版唯一入口）**
   - `.github/git-flow.json` 声明 `entryWorkflow: "release-tag.yml"`，但文件不存在。
   - 缺口：需实现 `workflow_dispatch`（输入 `tag=v<VERSION>`、完整 40 位 `sha`、`dry_run` 默认 `true`），包含静态门（tag 未存在、`VERSION` 匹配、`dev` 祖先链校验、`CHANGELOG.md` 校验）、创建不可变 `v<VERSION>` tag、单 writer 推进 `stable`（含 `nightly` 保底）、创建正式与轨道 GitHub Release，并显式派发后续构建与发布工作流。
2. **缺少五平台原生 wheel 构建与发布工作流（原 `wheel-release.yml`）**
   - `src/mobe/gui_build_hook.py` 要求 native actor engine 的构建宿主与目标 OS/架构严格一致，不能在单一 runner 上交叉编译五个平台；Linux 双架构须在 `manylinux2014` 环境中构建并校验 GLIBC ≤ 2.17 且无 `libpython` 依赖。
   - 缺口：需在 GitHub-hosted runner 上建立五平台闭集矩阵（`macosx_13_0_arm64`、`macosx_13_0_x86_64`、`manylinux_2_17_x86_64.manylinux2014_x86_64`、`manylinux_2_17_aarch64.manylinux2014_aarch64`、`win_amd64`），显式设置 `MOBE_BUILD_SOURCE_REMOTE` 为公网仓库，集中运行 `scripts/ci/verify_tailcat_wheels.py`，再串行发布至 R2（`scripts/ci/publish_wheels.py`）与对应 track 的 GitHub Release。
   - 需按 D1 区分版本戳：`stable` 不带 `+g<sha7>`，`nightly` / `internal` 保留 `+g<sha7>`。
3. **缺少 `pypi-publish.yml` 的 `target: release` 正式目标**
   - 当前 `pypi-publish.yml` 的 `inputs.target` 仅有 `placeholder`（构建 `packaging/pypi-placeholder` 0.0.0）。
   - 缺口：需按 PR #151 增加 `target: release`（及 `tag` 输入），从已发布的 stable GitHub Release 下载 5 个无 `+g` 的 `.whl` 与 `SHA256SUMS`（不重新构建，确保 GitHub Release / R2 / PyPI 三方 SHA-256 完全一致），校验摘要、仅含 wheel 不含 sdist、执行隔离冒烟测试，再经 `pypi` 审批环境通过 OIDC 上传。
4. **缺少 `internal` / `nightly` 轨道推进与 E2E 发版闸门工作流**
   - `gate.yml`（`dev` push）目前只跑合并门，不推进 `internal` 指针也不派发 wheel 构建。
   - 缺少 `release-nightly-promote.yml`，且原 `e2e-macos-isolated.yml`、`e2e-macos-credentialed.yml` 尚未迁入 GitHub，导致 `nightly` 所需的同 SHA 双绿 marker 与发版前真实 Lark E2E（见 `ROADMAP.md` G1）无法在 GitHub Actions 自动产出。
5. **缺少安装脚本自动发布与漂移检查工作流（原 `release-install-scripts.yml`）**
   - `scripts/ci/publish_installers.py` 已在仓库内，但无对应 GitHub Actions 工作流在 `install.sh` / `install.ps1` 变更或手动触发时上传到 R2 并执行 `--check` 漂移核对。

### B. 构建、发布脚本与客户端升级代码缺口

6. **D1（stable 去掉 `+g<sha7>`）全链路未适配**
   - `scripts/build/build-wheel.sh` 固定写入 `X.Y.Z+g<short7>`，不支持为 `stable` 构建无 `+g` 版本；
   - `src/mobe/gui_build_hook.py` 需核对无 `+g` 干净树与有 `+g` 临时戳树两种模式的边界；
   - `scripts/ci/attach_wheel_assets.py`（L573）硬校验 `--version` 必须以 `+g<sha7>` 结尾；
   - `install.sh`、`install.ps1`、`scripts/ci/publish_wheels.py`、`scripts/ci/verify_tailcat_wheels.py` 及升级逻辑需补充无 `+g` stable 文件名与有 `+g` nightly/internal 文件名的双向回归测试。
7. **D3（PyPI 安装识别与升级提示）未实现**
   - `src/mobe/core/app/updates/installation.py` 与 `src/mobe/cli/commands/upgrade/commands.py` 目前仅围绕 `direct_url.json` 与 git URL（`OFFICIAL_GIT_URL`）判断升级；
   - 缺口：未识别来自 PyPI、无 `install.json` 回执的安装，也未实现「提示 `uv tool upgrade mobe`、绝不切回 R2 轨道」的行为与回归测试。
8. **遗留 Forgejo 耦合脚本与常量未清理或迁移**
   - `src/mobe/kernel/impl/facts/update_source.py` 与 `src/mobe/core/app/updates/installation.py` 仍保留 `DEFAULT_GIT_URL = FORGEJO_GIT_URL`（指向已归档的内部 Forgejo 仓库）及 `UPGRADE_SOURCES["forgejo"]`；
   - `scripts/ci/attach_wheel_assets.py` 仍从已归档的内部 Forgejo PyPI registry 拉取 wheel 再附到 GitHub Release，尚未改为直接消费 GitHub Actions 构建产物；
   - `scripts/ci/github_publish.py`（原内部→公网 denylist 快照发布器，按 D9 已退役）仍留在仓库内，需明确退役边界；
   - `scripts/verify/` 的 5 个验证脚本（KP-191：`intggate.sh`、`onbranch.sh`、`postmerge.sh`、`premerge.sh`、`tagaccept.sh`）仍硬编码 Forgejo，待裁定退役或改写。

### C. 文档、治理与待定决策缺口

9. **发布文档与现状脱节，且 PR #151 尚未合入**
   - `docs/guides/release-rules.md` 仍多处引用已不存在的 Forgejo 工作流（`gate-python.yml`、`release-main-dispatch.yml`、`github-publish.yml`）与 Forgejo registry 验收步骤，且仍描述 0.5.5.4 冻结开关；
   - `docs/guides/wheel-distribution.md` 仍以「Forgejo CI → R2 / packages / GitHub」为主线，未覆盖 GitHub-native 构建与 PyPI stable 入口；
   - Draft PR #151（`docs/design/pypi-release-stable-2026-12-03.md`）尚未合入 `dev`。
10. **待负责人裁定与外部运维前置项（UNKNOWN / 待确认）**
    - **O4 / Q3（首个 `mobe` 正式版本号）未定**：当前 `VERSION` 为 `0.5.5.4`，改名为破坏性升级，升主版本还是沿用当前版本线尚未拍板（需在首次正式上传 PyPI 前决定）。
    - **GitHub Actions Secrets 配置状态（UNKNOWN）**：`R2_ENDPOINT`、`R2_BUCKET`、`R2_ACCESS_KEY_ID`、`R2_SECRET_ACCESS_KEY` 及 credentialed E2E 所需的 Lark 凭据是否已在当前 GitHub 仓库或对应 environment 中配好，本次分析未验证，需仓库管理员确认。
    - **公网 Release 现状滞后**：当前 GitHub Releases 上 `stable`、`nightly`、`internal` 仍停留在约 1 个月前的旧名称构建，`Latest` 为 `v0.5.4`。
    - **破坏性升级准备**：0.5.5.4 合并了 UUID P4、PAC schema 20 与产品改名，解除发布冻结前需完成备份/恢复验证与升级说明（见 `docs/guides/release-rules.md` 第 4 节）。
    - **原生桌面壳打包（如纳入发布）**：`scripts/build/package-macos-shell.sh` 与 `packaging/clients/` 尚无 GitHub Actions 自动签名与公证工作流（参考 `docs/design/macos-manual-signing-reference-2026-12-03.md`）。

## 4. 建议落地顺序

1. **合入设计基线与确定版本号**：合入 PR #151（PyPI 只发 stable 设计），并由负责人拍板 O4/Q3（首个 `mobe` 正式版本号）以及确认 GitHub Secrets（R2 / E2E）。
2. **补齐构建与脚本适配（D1 + 去 Forgejo）**：改造 `build-wheel.sh` 与 GitHub Release 附件脚本支持无 `+g` stable wheel 与本地/Actions 产物输入；补齐消费端双态测试；清理或归档失效的 Forgejo 发布耦合。
3. **重建 GitHub-native 核心发布工作流**：依次落地五平台 wheel 构建与 R2/GitHub 发布工作流、`release-tag.yml`、`release-install-scripts.yml`、以及 `pypi-publish.yml` 的 `target: release`。
4. **实现客户端 D3 与补齐轨道/E2E**：实现 PyPI 安装识别与 `uv tool upgrade mobe` 提示；迁移 `e2e-macos-isolated` / `e2e-macos-credentialed` 与 `internal` / `nightly` 自动推进。
5. **文档收口与首次全链路 dry-run**：更新 `docs/guides/release-rules.md` 与 `docs/guides/wheel-distribution.md`，在固定候选 SHA 上完成五平台构建、三方（GitHub Release / R2 / PyPI）dry-run 与真机安装验收后，再单独审批解除发布冻结。
