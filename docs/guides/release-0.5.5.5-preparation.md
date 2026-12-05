# mobe 0.5.5.5 发布阶段记录

## 开工 · 2026-12-05

开发基线为 `dev@c2af5a98a226529bdfafb184cce8ca4c98dc31ea`。候选 SHA 待各实现合入后锁定。开工时 GitHub 的 `stable` 和 `nightly` 均指向 `7f72c08f50b2bf2b0b0973a8c95b652d263d1978`，查询未返回 `v0.5.5.5`。负责人接受本版本候选 CI 红，失败项目和运行链接随候选记录。五平台构建、摘要、公开来源校验、轨道约束和 PyPI 审批按原门禁执行。

| 阶段 | 分支或入口 | 交付与验收 | 开工状态 |
|---|---|---|---|
| 版本与设计 | #151、#217、`feat/0555-version` | 关闭 O4/Q3，注册 bot 规则，记录破坏性改名和全新安装步骤 | 准备 |
| wheel 与安装器 | `fix/0555-wheel-assets` | stable 无本地版本段，其他轨道保留 SHA 戳；Actions 产物直接进入附件与 R2 | 已分派 |
| 五平台原生构建 | `ci/0555-wheel-matrix` | 各自的原生宿主、两种 manylinux2014、实测原生载荷和五份摘要 | 已分派 |
| tag 与安装脚本 | `ci/0555-release-entry` | 静态门、受保护 tag、单 writer、派发回读，R2 安装脚本漂移检查 | 准备 |
| PyPI 与升级 | `ci/0555-pypi-publish`、`fix/0555-pypi-upgrade` | stable Release 下载校验、OIDC 环境审批、手动与自动升级提示 | 客户端已分派 |
| 首发与公网验收 | `v0.5.5.5` | 记录候选 CI、run ID、三方五份文件摘要、公网实装结果 | NOT_RUN |

推送版本 tag 前先完成固定 SHA 的五平台演练；PyPI 的 Release 下载演练在 stable 附件就位后执行。任何部分失败都记录到对应阶段。公共安装测试使用独立 home 和工具环境。

依据：交接 PR #217、设计 PR #151、[静态发布规则](release-rules.md)。

### 开工基线实测

- `check_structural_limits.py` 和 `check_module_boundaries.py` 均退出 0。模块门报告 PASS，含原有诊断。
- `scripts/verify/check_mobe_merge_residuals.py --base-ref origin/dev` 退出 1，四处命中同一既有组织 Secret 名（架构审查 workflow、指南、脚本和测试）。需按 PR 要求恢复门禁后合入；各工作包记录其相对基线的变化。
- 本次使用本机会话的三个 worker，在独立 worktree 开发；本机会话没有绑定 PAC。Git SSH 可读取仓库，GitHub CLI 待本机登录。

### 开发与初审 · 2026-12-05

| 项目 | 检查过的提交 | 实测 |
|---|---|---|
| 设计、版本 | #151 `d1672f91`、版本分支 `d0eda579` | #151 的两处合并冲突已解决，原 PR 已更新；版本与 CHANGELOG 焦点测试 37 PASS。 |
| 构建与附件 | `eb3103af` | D1 焦点测试 7 FAIL 后修复，扩展运行 267 PASS、2 个 Windows 运行用例在 macOS 上 skip。两处结构门 PASS。 |
| 五平台工作流 | `41441fa2` | 来源与工作流用例先有 13 FAIL，修复后焦点测试 41 PASS；actionlint PASS，CI scope/plan 172 PASS。Actions 五宿主 NOT_RUN。 |
| tag 与安装器 | `020d635a`、重试修复 `74d7ff9f` | 首次候选测试 1 FAIL；实现后 tag/安装器/CI 策略共 126 PASS。Git 实仓重试与倒退保护 2 PASS。 |
| PyPI | `fc29ecff` | 摘要用例先因缺实现失败，随后 PyPI、构建来源策略与权限焦点测试 90 PASS。匿名读取改用发行端已验证的 HTTP 请求头。真实上传 NOT_RUN。 |
| 客户端 D3 | `f8f09a53` | 定向测试 7 FAIL 后 9 PASS，Ruff PASS。uv 对按索引安装与直接 wheel 路径安装留下的不同来源记录已实际验证。全量和 E2E 正在执行。 |
| 本地原生预演 | `a2ee1600321c614f241e530e10ead6f594c9c335` | 临时整合分支已开始 macOS arm64 原生构建；此 SHA 仅供预演。 |

GitHub 读回确认 #151 仍为 Draft，尚未合入；stable Release 当前可更新。tag 与分发写入、正式候选 SHA、线上 run ID 和公网安装证据仍待产生。独立整改分支 `fix/organization-review-secret` 正在修复四处上游残留，保留现有组织凭据的查找方式与事件限制。

### 本地 arm64 实装 · 2026-12-05

`a2ee1600321c614f241e530e10ead6f594c9c335` 是本机合并预演提交。Go 1.27.1、Rust 1.93.1 和 CPython 3.12 在 Darwin arm64 上实际构建并安装。首次构建因宿主无法加载 Rust 的 proc-macro 失败（E0463）；切换 linker 的一次尝试也失败。保留 macOS 宿主构建依赖的调试信息后成功；对应工作流修订为 `08248fa366726b5c116ff2f0af41ca93ad754ac2`。

| 本机预演产物 | 字节 | SHA-256 |
|---|---:|---|
| `mobe-0.5.5.5-cp312-abi3-macosx_13_0_arm64.whl` | 26,726,438 | `6e1a0cb355f51fcf6ec3b891310e1b26d8749f1f490576a6455602c2f8eefa59` |

读回内置 sourceCommit 等于预演提交，sourceRemote 匹配公开仓库。独立工具环境执行 `mobe version --json` 得到完整 packageVersion `0.5.5.5`，原生 actor ABI 为 1。用本地 simple index 按包名安装同一 wheel，确认无 direct_url.json，执行 `mobe daemon upgrade --json` 得到 `ok=true, skipped=true, upgraded=false, skipReason="uv tool upgrade mobe"`。此行摘要归本机预演；正式五行摘要由受保护 dev 候选的 Actions run 另行填写。

前置分支 `fix/organization-review-secret@35c81866` 对基线组织 Secret 查找做了兼容修复。4 处残留归零，13 项焦点测试与 172 项 CI 路由测试通过，结构和模块门通过。客户端 D3 扩展回归 253 PASS；初次缺失原生扩展造成的 16 项失败/错误在准备真实引擎后消除。

### 合入预演与线上基线 · 2026-12-05

从更新后的 `origin/dev@c8c0079be7f86539c15c102f8c344cf8470f7377` 建独立工作树，按下表顺序逐项合并。每一行都在该行实际合并树上运行了结构、模块边界和 `--base-ref origin/dev` 残留门。表内提交属于本地合入预演，正式 PR 更新 head 后需读取对应的线上检查。

| 工作包 | 已推送分支 head | 本地累积合并 SHA | 三门 |
|---|---|---|---|
| 上游组织凭据名称修复 | `35c81866` | `6f764d73` | PASS |
| #151 D1–D3 与 O4 | `d1672f91` | `eeab384d` | PASS |
| 版本、迁移、两份 ruleset | `7ab10a2c` | `b6f61f5b` | PASS |
| D1 构建、附件与重试 | `32c0cc07` | `f965982c` | PASS |
| 五平台 wheel 矩阵 | `08248fa3` | `5be5cfcf` | PASS |
| tag 和 R2 安装脚本 | `072ea709` | `6f73a6d1` | PASS |
| D3 手动及自动升级 | `f8f09a53` | `39b3baf4` | PASS |
| PyPI 正式入口与公网实装 | `352c20dd` | `035a7fde` | PASS |
| 阶段记录与指南初稿 | `164285f0`、`f4fc0d45` | `5f3131d6`、`d13ae2ec` | 均 PASS |

另一独立集成树 `29b0380b2fb2d374c929605c8873dbb9a4d66d4a` 的残留扫描覆盖 7,849 个文件，残留 0、失败 0。相同功能组合的较早预演中，分发与 CI 回归 640 PASS、2 项 Windows 用例在 macOS 上 skip。在更新后的 dev 上复测 358 PASS、2 skip，工作流策略 141 PASS。D3 的 E2E-005 在隔离工具目录完成安装、升级和卸载，结果 PASS。使用本地 simple index 还实测了定时升级入口；从开发机回环地址走 `install.sh` 安装同一 macOS arm64 wheel，安装器校验摘要并写出回执。

匿名检查 `publish_installers.py --check` 退出 1，报告生产 R2 的 `install.sh` 与源码不一致。待安装脚本正式同步后重跑留证。公开 Git 与 PyPI 均未找到 0.5.5.5。本地 Git SSH 能推送开发分支，GitHub API 写权限等待本机登录。#151 已推送更新，仍为 Draft，#217 保留原 WIP。正式候选 SHA、四个 Actions 演练、PyPI 环境审批、五平台公网实装及三方五行摘要均待执行。

### 四工作流演练顺序与补测 · 2026-12-05

PyPI 分支 `10b4bef17a6d2c476770c28b9ea78e1bf4043139` 已推送。首发前以 `target=candidate`、版本 tag、完整 SHA 和五平台 wheel 演练 run ID 派发 PyPI 的只读演练，五种宿主各装一份。该入口收到 `dry_run=false` 会失败。正式 stable 附件与 R2 就位后，另以 `target=release,dry_run=true` 重验实际公开文件，随后才派发受环境审批的上传。完整命令见[发布规则](release-rules.md)。

候选路径新增测试 5 项先红后绿。公网比对用例覆盖五种文件、三个下载来源和任一来源字节不同，实装流程同时验证手动升级与定时升级。公网冒烟定向用例初测 1 FAIL、5 PASS，修复后 6 PASS。最终 PyPI 分支 153 项焦点测试及三项门禁 PASS。最新组合 `9a69a290073a2b3a8385ba29d9878400e2b5a408` 三门 PASS，残留扫描 7,851 个文件、零残留，分发与工作流策略 176 PASS；指南与文档分类另测 63 PASS。

公开记录中，开发基线 `c8c0079b` 的 dev gate（run `47395034647`） 和 Windows smoke（run `47395034729`） 均成功。这两次运行早于本次功能合入，正式发布候选的 CI 状态待其 SHA 确定后采集。

### D3 全量发现与修复 · 2026-12-05

在 Darwin arm64 对 `f8f09a530f16ce08fda62c912d9d311889527258` 收集 33,625 个用例。首轮全量运行中，四个 pytest worker 分别达到本机每进程 4,096 线程上限。在采样确认四者均等待 Tokio runtime 后终止这四个隔离子进程，xdist 记录 worker crash，随后 scheduler 以 INTERNALERROR 退出。该次运行结果为 28,493 passed、217 failed、35 errors、39 skipped、1 xfailed 和 1 xpassed，JUnit 与收集清单逐项对照后有 4,848 项未被首轮覆盖。

独立短路径对照揭示了真实代码回归。升级 post-install 检查和导入边界的 21 项在未改基线 `c2af5a98` 全过、D3 初版全败；另两项 daemon request 架构门也出现相同差异。修复将按索引安装的判断移入既有升级调用路径，旧夹具使用真实的 Installation，保留导入边界和定时调用。修订 `5ef172f65843dc07b0e2a1a68a01dc90f5257548` 已推送。首批 21 项加 6 项升级入口复测共 27 PASS，两项架构门独立复测 2 PASS，仓库 Ruff PASS。

修复头正用短私有测试目录和独立进程分批执行全量，结果将补录。完整集成树已更新至 `129e5ce3e91605aa5bb6f13a25cb3270f5c36ae1`。本节结果均来自开发工作树。

修复头扩展验证为 527 PASS，E2E-005 在同一头重新实装、升级、卸载成功。集成树 `129e5ce3e91605aa5bb6f13a25cb3270f5c36ae1` 三门 PASS，且重新构建了下列本机 wheel。其 sourceCommit 精确匹配，sourceRemote 为公网仓库，原生 ABI 为 1；隔离索引按包名安装后无 `direct_url.json`、无安装回执，手动与定时入口均返回 `uv tool upgrade mobe`；发行验收脚本的直接 wheel 实装也通过。

| 修复后本机预演产物 | 字节 | SHA-256 |
|---|---:|---|
| `mobe-0.5.5.5-cp312-abi3-macosx_13_0_arm64.whl` | 26,729,417 | `d5185c79f4af4767af4b8db52bfd6f20585f9c08849764a8742d4ccd8793f5ae` |

### 设计 PR 的线上检查 · 2026-12-05

#151 的 `d1672f91` 已完成 CI。PR 格式 run `47392708669` 成功，gate run `47392708711` 失败。失败项包括 static job 的旧产品名检查、pytest 分片 1/2/4 和聚合 gate。更新前置分支至 `8112e0939ac222142aea345aa74401be62d1c0f2`，将其与最新 dev 合入 #151，所得 head 为 `f7cf1c4fa631c3d261567443be5f56e01fad970b`。两个提交各自通过三门，前置修复 13 项回归 PASS，设计与文档 63 项 PASS。新 head 的 gate 和 PR 格式 run ID 为 `47402973208` 和 `47402973213`。可在仓库中执行 `gh run view <ID>` 回读状态。

本机 actionlint 1.7.12 对新版 GitHub concurrency 的 `queue` 键报未知字段；仅忽略此条诊断后工作流 lint 通过。正式 workflow 语法与五台托管宿主仍由 Actions 演练确认。

### 各分支提交的合入前验证 · 2026-12-05

在 `dev@c8c0079b` 上同步各工作包及其前置分支后，逐一运行三项仓库门禁。矩阵分支单独运行时，权限策略测试先以 1 FAIL、65 PASS 发现缺少对应 workflow 的 job 声明。将 dev 派发、具体 job 和最小 token scope 的精确检查随矩阵一同交付后，66 项全部通过。后续 tag 入口和 PyPI 在自己的分支扩充各自所需的精确声明。

| 工作分支 | 受测 head | 结构 / 模块 / 残留 | 最近焦点验证 |
|---|---|---|---|
| `fix/organization-review-secret` | `8112e093` | PASS / PASS / PASS | 13 PASS |
| `ci/pypi-release-stable` | `f7cf1c4f` | PASS / PASS / PASS | 63 PASS |
| `feat/0555-version` | `8d0a84f5` | PASS / PASS / PASS | 37 PASS |
| `fix/0555-wheel-assets` | `aea9dc04` | PASS / PASS / PASS | 178 PASS，2 个 Windows 用例 skip |
| `ci/0555-wheel-matrix` | `54f01b15` | PASS / PASS / PASS | 248 PASS |
| `ci/0555-release-entry` | `dece71aa` | PASS / PASS / PASS | 274 PASS，2 个 Windows 用例 skip |
| `fix/0555-pypi-upgrade` | `4f96c3f7` | PASS / PASS / PASS | Ruff PASS；含更新后 dev 的 33,671 项全量已启动 |
| `ci/0555-pypi-publish` | `4e9e9eb4` | PASS / PASS / PASS | 243 PASS |
| `docs/0555-release-record` | `a483b1ed` | PASS / PASS / PASS | 阶段记录核对 |
| `docs/0555-release-guides` | `632e915c` | PASS / PASS / PASS | 63 PASS |

以上为开发提交验证。PR 合入、固定正式候选和托管四工作流演练仍按发布规则执行。

更新后的 #151 的托管 gate（run `47402973208`）与 PR 格式检查（run `47402973213`）均成功，static 与四个 pytest 分片全部通过。PR 仍为 Draft。合入预演 `17aaef814e676f644335e25e6865f05a1c4e6dc4` 三门通过，四份发布工作流共 43 个外部 Action 引用均固定为 40 位 SHA。另在预演期间观测到 dev 推进到 `352408b189d288f9e0193490949010f5e041a8cc`（#231）。用 Git 对该提交合并预演通过，修改涉及 routine 恢复。正式发布仍需选择实际合入后的完整 SHA。

在独立本地 bare 仓库，把预演提交 `129e5ce3` 放到该仓库的 dev，使用实际 VERSION 与 CHANGELOG 运行正式入口脚本。dry-run 输出发行说明，stable 指针保持原值；随后一次原子事务创建版本 tag 并推进 stable/nightly，同一操作的恢复模式成功读回三个精确指针。该演练的 remote 仅指向本机临时目录。

`5ef172f6` 的分批全量运行覆盖全部 33,625 个收集 ID。按 JUnit 唯一用例归类，33,541 个成功或 XPASS、49 个跳过或 XFAIL、34 个失败、1 个错误。修复分支随后与 `c8c0079b` 的 dev 及残留前置合并到 `4f96c3f7`，三门及全仓 Ruff 通过；该新 head 的完整收集增至 33,671 项。

### D3 最终开发头与发布状态 · 2026-12-05

`fix/0555-pypi-upgrade@4f96c3f7e8b05bc76088d9c75522cc6f0844b11e` 在 Darwin arm64、CPython 3.12 的 36 个隔离分片完成全量。逐一核对收集清单与 JUnit 的 33,671 个用例 ID，遗漏 0。按唯一用例归类如下（成功列包含 XPASS，跳过列包含 XFAIL）。

| 覆盖 | 成功 | 跳过 | 失败 | 错误 | 全量结论 |
|---:|---:|---:|---:|---:|---|
| 33,671 | 33,593 | 49 | 28 | 1 | FAIL |

用相同的短私有目录、线程设置和依赖，在未改基线 `c8c0079b` 与另一个独立修复工作树逐项重跑全部 29 个红项。28 项在两边均失败，涉及 Pi、daemon 生命周期、工具获取、Docker 和 macOS 签名等；teleport SIGTERM 一项在两边独立复测均通过。只在修复头复现的红项为 0。保留了全量原始 JUnit、逐项复测 JUnit 和 `logs/d3-final-attribution/failure-table.tsv`，目录位于此版本的外挂工作区。

另在独立克隆把 `origin/dev` 更新到 `352408b189d288f9e0193490949010f5e041a8cc`。上述 10 个工作分支均与该基线无合并冲突，逐分支结构门、模块门与 `check_mobe_merge_residuals.py --base-ref origin/dev` 全过。#151 在 GitHub 仍为 Draft，其余九个工作包已推送并备好 PR 正文。本机 SSH 写分支可用，创建 PR、转正 Draft 及 Actions 手动派发等待 GitHub API 身份。待受保护 dev 合入后选取正式来源 SHA，记录其实际 CI、四工作流演练及正式发布 run、三方五行摘要和公网安装结果。截至本次核查，公网 GitHub 版本 tag 与对应 PyPI 发布均未出现。

### GitHub 登录恢复与送审 · 2026-12-05

本次在 GitHub 上以 `gagameow` 验证了仓库写权限、PR 和 Actions 读取以及 PR 创建。#151 已转为 ready for review，其 head `f7cf1c4f` 的 gate 和 pr-hygiene 已成功。其余九个 PR 已建立，均以受保护的 dev 为目标。相对送审时的 `dev@b4e8290d1abb6f992022b05bc461f5f0d6580fad`，十个工作分支的 Git 合并预检均无冲突。

| 工作包 | PR | 合入前置 |
|---|---|---|
| 修复上游残留门 | #259 | 首先合入 |
| stable 设计与 O4 | #151 | #259 |
| 版本、迁移与 rulesets | #260 | #151 |
| D1 构建与附件 | #261 | #259 |
| 五平台 wheel 矩阵 | #262 | #261 |
| 正式 tag 与安装器发布 | #263 | #262 |
| D3 客户端升级 | #264 | #259 |
| PyPI 发布与公网验收 | #265 | #263、#264 |
| 阶段记录 | #266 | #259 |
| 发布指南 | #267 | #151、#266 |

送审时 dev 的线上规则要求至少 1 个批准审查及成功的 `gate` 检查，仓库自动合并功能处于关闭状态。新的 PR 正在运行各自的检查。正式候选、发布工作流派发、R2 写入和 PyPI 审批均待合入后执行。

### 集成分支接管 · 2026-12-05

根据仓库的 intg-workflow 和负责人裁定，从 dev 的 `3038cbe712e4c72737370a81a1654e64e17fb4cd` 建立 `intg/mobe-0.5.5.5`，初始提交为 `5a2b5a82`。总集成 PR #284 以 Draft 跟踪八个工作包。GitHub 已逐项读回 #260 至 #267 的新 base 为该集成分支。每个 PR 保留原编号、提交及审查记录，依赖次序见上表。#259 和 #151 继续分别提交给 dev；本次核查时两者的 gate 均成功，仍需受保护分支要求的独立批准，已请求组织的 dev 和 prod 两个团队审查。

此前以 dev 为 base 时，#261、#262、#263、#265、#267 的 gate 失败，PR #266 的送审评论（7436746087） 保存了当时的结论。在集成分支上逐个核对新 head 和新 base 的 pull_request 运行。子 PR 的结构门、模块门及相对 origin/dev 的残留门仍逐项执行。最终准备就绪后，集成负责人交由独立质检验收并合入 dev。

GitHub environments API 在本次接管时返回 pypi 环境的 protection_rules 为空。正式上传前由仓库管理员配置负责人为 Required reviewer，发布执行人复核环境规则并记录审批。正式候选 SHA、正式 tag、三处分发的五行摘要和跨平台公网安装证据均待实际运行后登记。

集成分支 `9921b735f566e57ec7e3628dc998417a7be98a74` 只为本系列子 PR 启用已有的 gate、pr-hygiene 和按路径触发的 Windows 冒烟。每个工作包均已在改投后推送新 head 触发检查。PR #284 正文按 head 公布三个本地门禁、焦点用例数和 GitHub run 链接。收尾时须撤回临时 CI 路由，在对 dev 的最终 head 上再验收。

在隔离工作树，十个工作包的开发头合并为 `113fb394c3daddc39e2b39439b06090c31460c05`，Git tree 为 `dca770dd2ba7ed1f95e4db83c4244a0cdf216d03`。三项仓库门通过；四个发布工作流的 43 处第三方 Action 引用全部固定到完整 commit SHA。使用本地 bare 仓运行正式入口预演后检查了全部 refs 的原始值，确认预演未移动标签。该提交是本地预演，正式候选须在 dev 合入后重新选定。D3 的集成工作包头 `59b8e4bd50bf7ce5527c6d55106e2c57795e0ff7` 在 ABI 1 原生扩展和 Python 3.12 环境通过 339 个升级、CLI 安装及迁移焦点用例，全量另以 36 个分片运行。

正式 PyPI 上传会读取当前环境的 required_reviewers，并核对本次 GitHub Actions run 的审批记录与环境 ID。缺少任一项即在上传前退出。现场环境缺少 required_reviewers 的实测已触发拒绝，工作包 #265 记录了修复和回归验证。

### Linux ARM64 原生构建与 D3 全量 · 2026-12-05

#262 的旧构建方式将宿主 uv 挂入 manylinux2014。对固定版本 0.11.7 的原始 Linux ARM64 二进制检查到 GLIBC_2.28，超过容器的 2.17。修复提交 `a82b12941e098887d8591a2c51ada74921a8665f` 从固定 OCI 摘要获取静态 uv；x86_64 和 aarch64 两份 ELF 均无动态加载器或 GLIBC 符号依赖。

在外挂盘的独立 Ubuntu ARM64 worker，用稳定轨道构建本地集成 SHA `e97e6c0a53d1b3a681c0bbf2d50fe07bac405415`。成品 `mobe-0.5.5.5-cp312-abi3-manylinux_2_17_aarch64.manylinux2014_aarch64.whl` 为 26,720,034 字节，SHA-256 为 `1af17ebbf3c3a91140779568121369adaea47f54e701456714e5819179a5814f`。校验了 2,076 条 RECORD、完整来源 SHA 和公开仓库地址；actors 最高 GLIBC_2.17，tailcat 无动态依赖，二者均无 libpython。在临时 home 与 venv 中以 CPython 3.12.3 实装，原生 ABI 为 1，命令返回 packageVersion 0.5.5.5。该摘要只标识本地构建产物。

D3 提交 `59b8e4bd50bf7ce5527c6d55106e2c57795e0ff7` 在 Darwin arm64 原生 ABI 1 环境完成 36 个 pytest 分片。33,873 个唯一用例全部覆盖，33,794 成功，29 失败，1 错误，49 跳过，全量结论为 FAIL。全部 30 个红项又在该提交与 dev `3038cbe712e4c72737370a81a1654e64e17fb4cd` 分别重跑：29 项双方均失败或出错，另 1 项双方均通过。相同 D3 SHA 的托管 Linux 全量另见 nightly-full run `47515215242`。

此前 #261 的托管 run `47514170115` 分片 2 报告 8,308 个用例中有 1 个失败。原因是文档选择器按 UTF-8 明文读取归档的 gzip 账本，使仅文档变动回退到全量。修复 `f681b713fafe45964b9fe566a0802abf8f3b801d` 会检查解压后的引用，对损坏或超过解压上限的输入仍选择全量。103 个焦点用例及深度为 1 的离线克隆中 28 个回归用例通过。

相同 D3 提交的托管 Linux nightly-full run `47515215242` 已成功。四份 JUnit 含 33,875 个不同用例，33,801 通过、74 跳过、0 失败、0 错误。macOS 全量结论和对照见本节上文。

Windows 的专用 dispatch 选择了完整的安装器测试文件。首轮 `47516200820` 的两个原生 PowerShell 安装及回执用例均成功，30 个使用 Git Bash 的 POSIX 用例在测试路径处理处失败。第二轮 `47517934555` 发现隔离 PATH 中找不到真实 curl。最终 run `47519396946` 的 targets job `145673785353` 在 Windows amd64 上完成 44/44 PASS，0 跳过，涵盖 stable 无本地版本段、nightly 带提交戳、两种安装器、摘要、清单下载及回执。JUnit 文件 SHA-256 为 `3341f5eef03904593f60fa28df7d5686e84d2cadf5b471284d5ab25ff8d7b3ec`。#261 的 `5b1bafe2c1f4bad088a5a9d29652aad1ea796320` 与该目标作业使用完全相同的测试文件。测试从回环 HTTP 下载受控的 wheel，并使用替身 uv 观察安装参数与回执；正式公网安装仍须在发布后执行。

#263 早期托管 run `47517105573` 的一个 pytest 分片因并发收集的测试 ID 不一致而失败。相关测试在模块导入时压缩样本，gzip 默认时间戳会随启动秒数变化。固定测试 ID 并设 `mtime=0` 后，用四个错开启动的 worker 实跑 27 项全部成功，修复提交为 `d109e7ad90a6f5fa8249463a32e13f41183a1ef8`。

### 合入预演与旧 stable 恢复 · 2026-12-05

以受保护 dev 的 `7421c79b8542e9c66be02c50789f74910d41a5ac` 为基线，在独立工作树依次合入 #259、#151、集成分支和 #260 至 #267。11 步均无冲突，代码验收提交为 `2a2739e6fe7026e506abfbbcb671c2877e423eea`，tree 为 `03fb1ef63b8d50cb8487c160b78d6d415a19a4a7`。#261 与 #267 已采用 dev 上 #280 的历史快照与校验代码，相关六个文件与该 dev 基线逐字节相同。新建 depth-2 离线克隆验证了原始快照及三种篡改，4 项全过。

该代码树上 CPython 3.12.16 的发布焦点为 752 项通过、2 项 Windows 专用用例在 macOS 跳过、0 项失败。结构、模块、相对 dev 的改名残留及全库 Ruff 均通过，四个发布工作流的 43 处 Action 引用均为完整 SHA。在另一个工作树撤回临时 CI 路由，85 项门禁测试通过。对应的 Windows 安装器测试文件与此前 44/44 的运行字节相同，Windows run 为 `47519396946`。

#261 的恢复测试覆盖首次替换旧包名的情形。中断后仅剩完整旧清单备份时，原脚本返回 4。修复 `a09d6c65aab409e276f7f71819f2d24248fb77e1` 仅在 stable 备份的清单与历史 SHA-256 匹配时接受旧名，并继续逐个读取附件校验。匿名下载现有 R2 的六个对象，共 100,351,471 字节，与 GitHub Release 公布的六个摘要均相符。恢复验证器接受完整备份，拒绝缺件、轮子内容损坏、轨道错误及把同一清单当作 staged 的情形。旧清单 SHA-256 为 `33a12598f5a6043aa2e9104ac7cbc63a912f77330398efd96a499469ed588e61`。

#265 首次托管 gate 的分片 1 在 3,179 秒预算耗尽时中断。该分片的 JUnit 有 8,851 项通过、15 项跳过、1 项超时错误。按文件清单比对，10 项既有 OrgFS 用例未完成。该文件在候选与 dev 独立复跑各 20/20 通过，首次卡点仍未知。各工作包按 head 的托管结果和独立审查进度记录在总集成 PR。正式候选须在合入 dev 后选定，随后登记四次工作流演练、正式发布和五平台公网验收。首次超时见 run `47519077504` 的 attempt 1；总集成记录见 #284。
