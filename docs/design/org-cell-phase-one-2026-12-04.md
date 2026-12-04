# Org Cell 首批实施

本批从 `dev@b04bf2f273` 开始。BetterAuth 提供登录身份，组织绑定的 OrgFS 目录空间提供成员关系。相关设计及其余待实施的接口见 [Org Cell 设计稿 #144](https://github.com/Hyprial/mobe/pull/144)。

| 切片 | 文件边界 | 验收条件 |
|---|---|---|
| 成员模型 | `core/domain/cells/org/params.py` 和 codec 测试 | 成员可有零台设备。缺字段、重复设备、非法设备及多个 owner 仍须拒绝。 |
| 名册读取 | `core/domain/cells/kinds/org/cell_actor/sync.py` 与名册测试 | owner 及有效成员取自指定目录空间。设备公布、过期的 Cell 数据和同名空间不能赋予成员资格；读取失败与成功读到空表分开处理。 |
| 设备与席位 | `core/edge/services/forwarding/membership/removal.py`、子组织移除入口、CLI 帮助和设备契约 | 根组织显式选择最后一台普通成员设备时保留组织席位，随后显式整人移除可撤销零设备成员。子组织显式选择设备返回 `INVALID_ARGUMENT`，由根组织管理网络设备，子组织整人移除只处理子组织。 |
| 正常入口 | Org Cell actor 与组织 IPC 旅程 | 对单设备和最后设备的选择，不可触发 owner 本地整人清理；显式退组才变更 OrgFS 席位。本地设备清单与 Tailcat 标识按真实绑定对应。 |

每片先运行焦点测试，向 `intg/org-cell` 开子 PR。在集成分支合并后，对合成版本运行焦点套件、结构门、模块门及 CLI 清单对账。只有 `intg/org-cell` 向 `dev` 的 PR 触发公开合并门禁；在同一基线上比对失败测试标识和架构违规，新增失败须先定位。#166 独立迁移 OIDC 与邀请接线，本批只同步共同涉及的设备撤销语义。OrgFS Web 的文件移动由 core-restructure 线负责。
