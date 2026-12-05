# Org Cell 首批实施

本批从 `dev@b04bf2f273` 开始。BetterAuth 提供登录身份，组织绑定的 OrgFS 目录空间提供成员关系。相关设计及其余待实施的接口见本仓库 PR #144（Org Cell 设计稿）。

**负责人 2026-12-04：设备只在根组织管理，子组织只管本组织的成员席位。** 子组织不支持设备级准入，设备不能只加入某个子组织。在子组织指定设备撤销访问时，返回 `INVALID_ARGUMENT` 并提示到根组织管理；在子组织移除整个人时，只撤销该人的子组织席位，不撤销根组织的设备准入。这是最终行为，不是首批的临时限制，不另设或预留子组织设备接口。

| 切片 | 文件边界 | 验收条件 |
|---|---|---|
| 成员模型 | `core/domain/cells/org/params.py` 和 codec 测试 | 成员可有零台设备。缺字段、重复设备、非法设备及多个 owner 仍须拒绝。 |
| 名册读取 | `core/domain/cells/kinds/org/cell_actor/sync.py` 与名册测试 | owner 及有效成员取自指定目录空间。设备公布、过期的 Cell 数据和同名空间不能赋予成员资格；读取失败与成功读到空表分开处理。 |
| 设备与席位 | `core/edge/services/forwarding/membership/removal.py`、子组织移除入口、CLI 帮助和设备契约 | 根组织显式选择最后一台普通成员设备时保留组织席位，随后显式整人移除可撤销零设备成员。子组织显式选择设备返回 `INVALID_ARGUMENT`，由根组织管理网络设备，子组织整人移除只处理子组织。 |
| 正常入口 | Org Cell actor 与组织 IPC 旅程 | 对单设备和最后设备的选择，不可触发 owner 本地整人清理；显式退组才变更 OrgFS 席位。本地设备清单与 Tailcat 标识按真实绑定对应。 |

每片先运行焦点测试，向 `intg/org-cell` 开子 PR。在集成分支合并后，对合成版本运行焦点套件、结构门、模块门及 CLI 清单对账。只有 `intg/org-cell` 向 `dev` 的 PR 触发公开合并门禁；在同一基线上比对失败测试标识和架构违规，新增失败须先定位。#166 独立迁移 OIDC 与邀请接线，本批只同步共同涉及的设备撤销语义。OrgFS Web 的文件移动由 core-restructure 线负责。

### 每次向 dev 晋级前的本地门禁（2026-12-05）

在准备推送的合成提交上运行全部 `tests/tooling/`，包括工具项目钉定的 `libcst==1.9.0`。用 `rg -l 'frozen|inventory|golden' tests` 从整个测试树列出策略与清单测试，运行命中的测试模块和文件名匹配的测试。命中 helper、fixture 或数据文件时，记录覆盖它的测试入口。把结果按 pytest nodeid 去重，保留实际执行、失败、跳过和预期失败的数量。

同一提交还须通过 `scripts/ci/check_structural_limits.py` 和 `scripts/ci/check_module_boundaries.py --base-ref <目标 dev SHA>`。记录候选与目标 SHA、文件选择和测试结果。发生新失败时暂停晋级，完成红绿回归后，在更新的候选上重跑这些门，再触发公开检查。

## 首批验收

**设备撤销 E2E（PASS）。** 设备撤销切片 `b5fc0484db` 的 `contract/e2e/run-org-device-remove.py` 在隔离 macOS 环境使用真实编译的 Tailcat、labrelay 和 OrgFS，退出码为 0。重启后仍保留撤销状态。最后一台设备成为 tombstone 后，目录和 ACL 席位仍有效。管理员随后确认整成员移除，撤销两处席位。Python actor 使用 `reference-abi`，外部身份服务和实际跨机文档访问为 UNKNOWN。

**零设备成员主动退组（PASS）。** 在合成版本上，通过正常组织 IPC 驱动 `reference-abi` actor、两个内存 OrgFS 副本和 Tailcat 夹具。成员确认空设备目标后，自行提交带当前 `memberAddedAt` 的受保护退组请求，并记录本机 `leftOrgs`。owner 扫描校验请求后，两处席位保留至固定 authority 确认 `org.remove`。零目标的两次确认均无 Tailcat 撤销调用。非 authority 的整成员移除维持 `pending-authority`，固定 authority 设备即使没有活动行也不能通过本人退组退出。重新邀请生成的新零设备席位需要新的整成员移除确认。该设备已被撤销时，退组请求在真实跨机链路上的同步为 UNKNOWN。

**名册与设备证明（PASS）。** 最后设备撤销后，Cell 保留成员 uid、角色、邀请和加入信息，设备证明为空。公开名册仍显示来自 OrgFS 的旧账号席位，远端 uid 未解析，设备只取同一 Tailnet 中活动公钥匹配的目录行。缺少匹配密钥的 Cell 设备证明保留，即使其 `deviceUid` 与已撤销的 Tailnet `deviceId` 字符串相同。
