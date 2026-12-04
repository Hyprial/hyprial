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
