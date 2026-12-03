# User Cell 架构与实施计划

User Cell 给同一个人在多台设备上提供稳定身份，并回答两件事：哪些设备经核验可以代表这个人，以及这个人作为授予方允许谁使用自己的服务。首次登录即使没有 Agent、没有组织、首台设备还没登记，也应当能够建立这个身份。

本文承接 [User Cell 设计 #143](https://github.com/Hyprial/hyprial/pull/143)，对照 [目标模块结构 #142](https://github.com/Hyprial/hyprial/pull/142) 和 [Org Cell 设计 #144](https://github.com/Hyprial/hyprial/pull/144)。下文的「现状」固定于 [dev 的 7325e9a1](https://github.com/Hyprial/hyprial/tree/7325e9a1daf91fcb0684c40e2df643b597b50c14)；类型、调用链及验收条件描述拟议实现。

各批次的子 PR、前置决策、负责人及合入证据见[实施台账](implementation-tracker.md)。内网进度页从同一台账读取状态。[进度页源文件](progress.html)

## 1. 为什么要拆出 User Cell

| dev 上已有的实现 | 迁移时要保住的行为 |
|---|---|
| 本地 `settings.homeAccount` 绑定规范化 issuer、原始 sub 和 owner；首登 driver 分别记录身份、设备和进入 serving 的进度。 | 同 issuer/sub 改名重登复用原绑定。设备登记失败时，已经提交的身份仍可恢复。[账号绑定](../../../src/hyprial/identity/impl/onboarding/home_binding.py) · [首登 driver](../../../src/hyprial/daemon/impl/application/onboarding/first_login/driver.py) |
| serving 启动后在每台 host 后台 ensure 一个隐藏的 `hyprial-user`。它的 Cell 仍是 `kind=agent`，没有 harness 或默认 routine。本机发给自己的消息可以进它的队列。 | 人的收件人要脱离本机 Agent；切换时须保留旧队列、推送目标、历史和回执的归属。[创建](../../../src/hyprial/daemon/impl/user_agent/ensure.py) · [投递](../../../src/hyprial/daemon/impl/application/messaging/inbox_surface/send_targets/user.py) |
| Cell codec 支持 agent 和 org。现有 runtime 维护本地缓存及副本，整份文档择优无法合并两台设备各自新增的一条登记。 | 保留 ID 派生、作者及空间检查；并发登记须可按设备合并，不能让较高的整份 revision 丢掉另一台设备。[类型](../../../src/hyprial/daemon/impl/cells/model.py) · [codec](../../../src/hyprial/daemon/impl/cells/codec.py) · [runtime](../../../src/hyprial/daemon/impl/cells/runtime/service.py) |
| 服务 grant 已有签发、续订、撤销、组织受保护段及接收端凭据台账。 | 迁移决定授权的代码时，保留 grantId、子段写者和本机台账，避免撤销时误删其他来源的凭据。[服务授权契约](../../../contract/service-grants/README.md) |

## 2. 谁拥有哪一份事实

| 边界 | 权威数据及对外能力 |
|---|---|
| **User Cell** | 持有稳定 uid、公开设备登记及密钥绑定引用、个人接收策略。用户作为服务授予方时，由 cells 校验签发、续订和撤销。对外给出经过准入检查的投影。 |
| **Org Cell** | 按 uid 引用人，持有组织名册、角色及本组织已确认的设备证明，建立组织空间和受保护段。加入 User Cell 的新设备还需取得组织准入；退组只改变该组织的关系。 |
| **Agent Cell** | 声明 Agent 成员、入口和期望执行配置。Agent Runtime 解析成员模型绑定，经 Provider Port 使用模型，经 Harness Runtime 运行成员。模型账号登录、密钥及目录属于 Provider Management；Magpie 是拟议的适配实现。个人委托 Agent 使用模型凭据须有独立契约；现有 service grant 只授予暴露服务的使用权。[架构边界](../architecture-boundaries-2026-12-03.md) · [Provider 设计 #97](https://github.com/Hyprial/hyprial/pull/97) |
| **Messaging / PAC** | messaging 持有地址解析后的投递、durable inbox、conversation、去重及回执。PAC 在任务图需要委派、等待或汇集结果时介入。登录和设备登记可直接完成。 |
| **Daemon / Actor Engine / adapters** | daemon 编排账号提交、恢复和生命周期；Engine 承载和激活 Cell。存储、OIDC、设备密钥、网络连接各自通过端口接入。#142 提议将现有 Cell runtime 的持久化职责归入 cells、承载职责归入 Engine；文中 L5 代表执行位置。 |

```text
Org Cell   -- member uid -----> User Cell <---- owner uid ---- Agent Cell
                                   ^                              |
                         resolve delivery policy           Agent Runtime
                                   |                              |
                               Messaging                     Provider Port
                                   ^
                        send / observe receipt
                                   |
                                  PAC
```

Teleport 迁移 Agent 的可搬运状态、声明和配置引用。若需要代表人执行，目标侧须重新核验 owner、设备及所需授权；缺少凭据时应重新授权。机器私钥留在源设备。当前 teleport wire 尚有对端认证缺口；取得 User Cell 引用本身不足以证明来端持有设备密钥。[Teleport 契约](../../../contract/agent-teleport/README.md)

## 3. 数据格式与写入边界

下面是 §4 中身份已提交、设备登记尚未完成时的**目标文档**。示例可用现有 kernel 函数复算 ID；当前 dev 的 Cell codec 会拒绝 `kind=user`。[ID 派生](../../../src/hyprial/kernel/impl/primitives/uri.py)

```json
{
  "schema": "hyprial-cell/v1",
  "kind": "user",
  "cellId": "c.wq7yxhtshi7grfd4h2coygbtri",
  "binding": { "type": "subject", "value": "u.12345678-1234-4321-8123-123456789abc" },
  "authority": "user:u.12345678-1234-4321-8123-123456789abc",
  "scope": { "kind": "owner", "org": null },
  "name": "Demo User",
  "members": [],
  "params": { "user.issuer": "https://issuer.example.org" },
  "permissions": {},
  "revision": 1,
  "retired": false,
  "updatedAtMs": 1796169600000
}
```

- **身份。** 从已提交且受信的原始 sub 得到 `uid = "u." + sub`。校验 uid 文法、`authority == "user:" + uid`、`cellId == subject_cell_id("user", uid)` 及 owner scope。改名、换设备、轮换密钥均保留该 ID。首版假定一个受信 issuer；相同 sub 来自其他 issuer 时拒绝映射。副本中的名字不能用来认定 writer。
- **设备。** 每项成员为 `{"ref":"d.<32hex>","role":"device"}`；写入端验证设备持有证明、主体和代次，解码端在去重前拒绝重复 ref。独立登记记录以 `(uid, deviceUid)` 为键，保存公开 keyId、用途、代次和状态，成员列表由有效记录重建。同代撤销优先；同代不同公钥进入冲突态，等经验证的更新代次修复。设备成员身份本身不授予撤销他人设备或签发 grant 的权限。
- **可见性。** `user.issuer` 固定，可选 `user.delivery` 引用已登记接收设备及其可解析的投递目标。登录 token、设备指纹、Ed25519/X25519 私钥与实际 provider 凭据留在本机或相应凭据适配器。退出本机登录使当前代次失效，保留永久绑定、Cell 及历史。
- **存储。** owner scope 的 Cell 文档、设备公开记录存于本人私有空间，经 Storage Port 读写；本地可恢复提交和跨机复制分别记录结果。单 owner 的 conversation 由 messaging 在相应空间写入。增加另一个 owner 时按参与者集合选择 chat space，保持原私有空间 ACL。组织服务授权写在该组织授权方可写的子段，User Cell 按引用查询。

## 4. 一次首登如何穿过六层

```text
L1  CLI / GUI
       |
L2  CLI Handler / GUI Host
       |
L3  Daemon Request -> Bootstrap Dispatch
       |
L4  Login Operation -------> L5 Identity Adapter -> OIDC issuer
       | verified issuer + sub
       +-------------------> L6 Local Account Binding
       | committed principal + current login generation
       v
L4  Ensure User Cell ------> L5 Storage Port ----> L6 Owner Cell / Local State
       |
       | device proof available
       v
L4  Register Device -------> L5 Device Key / Storage Ports -> L6 Device Record
```

登录入口沿用 `auth.login.begin`、`auth.operation.get/cancel`、`auth.relogin` 和 `onboarding.device.ensure`，各方法按其 MethodSpec 和 daemon 阶段准入。图中的 ensure 是内部领域操作。`identity.whoami` 是独立的 IPC 会话查询，返回调用方 actor、sessionRef 等信息；首登主体取自认证提交的 issuer/sub。外部认证通过 daemon 侧适配器执行。替换 Casdoor 或引入其他 issuer 时，仍须满足 §3 的身份绑定规则。[方法契约](../../../contract/daemon-request/openapi.json) · [whoami 字段与入口](../../../src/hyprial/daemon/impl/request_catalog/identity/binding/specs.py)

| 提交或故障时点 | 可观察结果 |
|---|---|
| 空 home、认证待定或失败 | 可以启动 bootstrap、显示认证进度；未核验主体时没有 User Cell 或设备成员。 |
| 账号绑定已落盘，Cell 写入前进程退出 | 用当前登录代次和永久绑定幂等 ensure 同一个 Cell。`until=authenticated` 和 `until=serving` 共用这一步。仅剩已退出的永久绑定时须重新认证。 |
| Cell 本地提交完成，复制或设备准备失败 | 分别报告身份已提交、复制待重试及设备状态。再次登记沿用原 deviceUid；仅依赖设备密钥的能力继续等待。 |
| 同一人重登或另一账号使用同一 home | 同 issuer/sub 复用 Cell；不同账号遵守现行 home 绑定冲突处理。旧代次无法登记、签名、发授权或重新挂载。 |

## 5. 三条需要跨域验证的路径

**给人发消息。** 目标地址为 `user:u.<sub>`。客户端输入旧名时，经可信目录唯一解析后再提交；无法唯一解析则报告未解析。本机给自己发消息，由 messaging 入 durable inbox、持有历史与每目标回执。跨 owner 首版沿用 push-only 交接，由选定且有可用目标的接收设备执行。旧设备先停止接纳、结清或交接未确认回执，再启用新设备；无法确认交接时暂停远端推送。入队、外部推送成功、结果未知分别记账，回执未知时查询原操作，避免重复投递。

**服务授权与离线撤销。** 现有 `service.grant/revoke/grants` 的文档位置为组织空间的 `directory/service-grants/<owner>/<grantId>.json`。授权方 User Cell 决定授权；Org Cell 提供名册、准入和段根；暴露设备重新求值，接收端按来源台账移除派生凭据。有效的同一设备、端口、接收者组合原地续订；已撤销授权再次签发使用新 ID。`@members` 禁带凭据。离线端只能按已验证的状态及时效处理已有授权，不能扩大准入；某设备正文待同步时，接收端对符合契约的既有条目可保留最后验证结果。恢复网络、收到有效撤销、执行端撤下权限是三个时点。撤销或到期满七天的文档可在授权方后续 grant/revoke 时清理；长期离线设备在清理后重放旧快照的处理仍需证明。[有效性与受保护段](../../../contract/service-grants/README.md)

**Routine 通知人。** `agent.create` 创建普通托管 Agent 时，默认 routine 注册路径会组合 Cell runtime，并以 `legacy_user_uri(agent.owner)` 生成升级通知的 `escalate_to`。切换人地址时要覆盖新通知、已保存的旧目标和未确认回执。首次登录自动建立的隐藏用户 Agent 本来就没有默认 routine；其退役属于本文。普通 Agent 的 ensure-home、显式 Cell 注册、允许零 routine 和 PAC cycle 修复由 [#127](https://github.com/Hyprial/hyprial/pull/127) 单独讨论。[通知生成点](../../../src/hyprial/daemon/impl/application/actors/routines.py) · [现状测试](../../../tests/daemon/user_agent/test_user_agent_application.py)

## 6. 实施顺序与验收

L1–L6 用于追踪一次请求。目标代码采用 #142 的目录边界：类型声明在 `core/domain/cells/kinds/user`，共用领域操作在 `core/domain/cells`，daemon 组装在 `core/app`，端口在 `core/runtime/ports`，具体 I/O 在 `core/edge`。以下为目标落点；当前代码仍分布在 `identity/`、`daemon/`、`biz/`、`kernel/` 和 `shell/`。

| 批次 | 代码及接口变化 | 完成证据 |
|---|---|---|
| 1 · 封装现状 | 保留现有可观察行为，拆分 `daemon/impl/adapters/user_delivery` 的收件策略、传输和回执。固定已有账号绑定、含隐藏记录的 Agent 清单、接口与收件样本。与 Org、messaging、Storage 约定主体解析和 writer 校验的公共面。 | 参考 [user 目标测试](../../../tests/daemon/conversations/user_target) 及 [user agent 的 Cell 测试](../../../tests/daemon/user_agent/cell)，本机/跨 owner、重复和超时能区分。 |
| 2 · 增加身份和设备 | 在 cells 模型及 codec 增加 `user` 与闭集参数；从 `identity/impl/onboarding` 和 daemon 首登/重登入口接已提交的主体。从 `identity/impl/device`、`identity/impl/user_key`、`daemon/impl/user_key` 分出公开规则与本地密钥操作。人员目录中的 guest 保留本地语义。 | 同 uid 跨设备同 ID；异 issuer、错误 writer、旧代次被拒；并发登记、撤销先至、重启后重放有确定结果。首登无设备也能生成 §3 的文档。参照 [绑定测试](../../../tests/identity/onboarding/home_binding) 和 [首登测试](../../../tests/daemon/onboarding/first_login)。 |
| 3 · 迁移消息与旧端点 | messaging 按稳定 uid 入队并查询设备投影。迁移 `daemon/impl/user_agent` 的推送配置、历史和未结回执后，退役 `restore.py` 的隐式 ensure、隐藏列表特例及旧寻址入口。同批更新 MethodSpec、HTTP/IPC、CLI、GUI 和 mock。 | 清洁 home 登录、重启、给自己发消息，包含隐藏项的 registry 仍无新增 Agent，无默认 routine 或 PAC 图。双 host 交接时模拟已推送但回执丢失，验证只推一次。 |
| 4 · 授权与空间 | 与 Org Cell 同批迁移 `daemon/impl/service_grants` 的策略、受保护段和 writer 校验；`edge/services` 负责实际连接。对接 owner 私有空间和参与者 chat space。模型账号管理按 [#97](https://github.com/Hyprial/hyprial/pull/97) 的依赖单独推进。 | 两个 owner、三台设备覆盖入组与退组、错误 writer、过期和来源去重。覆盖断网、乱序、撤销后旧签发重放及清理后的旧快照；无凭据的目标机不能借迁移取得凭据。参照 [service-grants 测试](../../../tests/daemon/service_grants)。 |
| 5 · 退役与 CI | 跟踪每个旧写入口直到最后一个调用方切换。对已迁路径锁定领域禁止直连 IdP、存储实现、具体 Provider/Harness；凭据禁止进入公开 Cell。同步地址、错误、生成客户端、操作指南和术语。 | AST 边界检查与 Daemon Request 契约门通过；秘密字段、双写回退、旧地址生成点有回归覆盖。实际运行记录区分基线测试、故障注入与真实双机验收。 |

**已有安装的切换。** 按 host 盘点永久绑定、deviceUid、旧用户 Agent、推送目标、队列、回执、conversationId 和有效 grantId；备份本地私有状态。暂停新投递并结清或标记未知结果，再按可信绑定登记设备、确认唯一接收设备。逐项核对引用、历史、可见性和数量后恢复接收。缺少可信映射时保留证据，避免按同名猜测主体；回滚前先停新写、保留新账本，防止新旧接收方同时工作。受控客户端可以同版切换，无需长期双写。[账号迁移指南](../../guides/migration-account-binding.md) · [服务授权升级](../../guides/migration-service-grants-upgrade.md)

## 7. 待裁定项及其影响

| 决策 | 本计划采用的前提 | 影响 |
|---|---|---|
| issuer 命名空间 | 首版一个受信 issuer，其他 issuer 的同 sub 拒绝映射。 | 若要同时互信多个 issuer，须在冻结 Cell ID 和消息地址前决定跨 issuer 的主体标识。 |
| 隐藏用户 Agent | 消息接收、配置和回执完成迁移后退役每 host 自动创建。 | 改变旧的每机用户 Agent 约定；应在切换公共字段和迁历史前确认。 |
| 多设备接收权 | 首版显式指定一台。交接未确认时暂停跨 owner 推送，本机 durable inbox 仍可工作。 | 若要求分区期间自动接管，需要独立证明接收权与跨 host 去重协议。 |
| 久离线设备与撤销清理 | 已验证撤销优先；缺少新证据时禁止扩大权限。 | 须由 User、Org 和存储共同确定何时要求可信快照或保留撤销证明，并验证旧副本不能复活已撤销权限。 |

基线代码与契约能验证旧行为；上表的身份协议、多机切换和强撤销语义须由实施后的运行记录验收。
