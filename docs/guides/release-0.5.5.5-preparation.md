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

版本写入前先完成固定 SHA 的五平台演练；PyPI 的 Release 下载演练在 stable 附件就位后执行。任何部分失败都记录到对应阶段。公共安装测试使用独立 home 和工具环境。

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
