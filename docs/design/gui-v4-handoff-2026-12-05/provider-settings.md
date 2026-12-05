# Agent 设置 · 模型 provider 页：实施细节（v4.1 细化）

状态：研发补齐，待产品规范设计（DEV-UI-001）。本文只是页面与接线设计，不声明 GUI 已实现。
基线：设计师 v4 原件 `prototype/mobe-prototype-v4.html` 中的「Agent 设置」页；契约以 `dev` 63cf1732 的
`contract/daemon-request/openapi.json` 为准；方向以 [Provider 登录与密钥管理交给 Magpie](../provider-magpie-2026-11-27.md)
（下称「Magpie 设计」，引用其编号的条目）为准。可点击的细化稿：`prototype/provider-settings-v4.1.html`（只有演示数据）。

## 1. 为什么 v4 这一页需要重做，而不只是换样式

v4 的「Agent 设置」照搬了当前 `gui/src/features/connections/CredentialsSection.tsx` 的结构：Key 列表、「已授权 Agent / 撤销授权」、
「服务地址来源 / 自定义地址」、「测试模型」，以及一个 harness 登录文件（Auth）区。这套结构所依赖的方法，按 Magpie 设计都要移除：

| v4 元素 | 依赖的方法 | Magpie 设计的结论 |
| --- | --- | --- |
| 添加 Key、更换 Key、删除凭据 | `agent.secret.provider-write` / `provider-list` | 第 7 条：mobe 不保存任何模型 Key，Key 写进用户的 Magpie |
| 服务地址来源、自定义地址、兼容协议 | `agent.secret.provider-configure` | 第 7 条：该方法移除 |
| 测试模型、「测试」按钮 | `agent.secret.provider-test` | 第 7 条：该方法移除 |
| 已授权 Agent、撤销授权 | `agent.secret.grant` / `revoke`、`agent.provider.allow` | 第 8 条：本机所有 Agent 共用 Magpie 里的全部账号和模型，不再按 Agent 授权 |
| Auth 区（Codex 登录文件等） | `agent.provider.auth.list` / `login` / `logout` / `default` | 第 6、20 条：原生登录改经 Magpie，这组方法移除 |
| 服务商下拉写死 6 项 | 前端常量 `SECRET_PROVIDER_ENVIRONMENTS` | 第 13 条：可用名字由 daemon 向 Magpie 查询，不写死 |

v4 还缺这些状态：
- 网关不可用：Magpie 未安装、未运行，或平台不支持（第 17、19 条）。
- 同一 provider 下有多个账号或多把 Key，以及启用状态（第 14 条）。
- 订阅登录的验证网址与用户码流程。
- 「正在使用的最后一把 Key」不能删除。
- 通过服务授权收到的 Key（第 9 条）。

因此本页改为以 **provider → 账号 / Key** 为中心，只消费 `user.provider.*`。这组方法在 `dev` 上已有契约和生成客户端
（`gui/src/client/generated/index.ts`），GUI 尚未接线。

## 2. 页面结构

入口不变：头像菜单 →「Agent 设置」（右侧提示「Key 与平台接入」）。页面分两个 tab：

1. **模型 provider**（本文）
2. **平台接入**：沿用 v4 原件，不在本稿范围；方法为 `adapter.*`，见 `gui/src/features/connections/platform-integrations-api.ts`。

「模型 provider」tab 自上而下：

| 区块 | 内容 | 数据 |
| --- | --- | --- |
| 网关状态条 | 运行中、服务不可用、无权限、平台不支持四种（见 §3.1） | `user.provider.list` 的成功或错误码；「平台不支持」待对齐 Q1 |
| 结果未知条 | 只在上一次写操作返回 `SUBMIT_OUTCOME_UNKNOWN` 后出现；出现期间「添加 provider」禁用，提示刷新核对 | 本地状态 |
| provider 列表 | 每个 provider 一行：首字母块、显示名、provider ID（等宽）、「n 个订阅账号 · m 把 Key」、启用状态、查看/收起 | `providers[]` |
| 展开后的凭据行 | 账号行：状态、`accountId`、「退出」；Key 行：状态、`keyId`、「删除」；底部按 provider 支持的方式显示「再登录一个账号」「再添加一把 Key」 | `accounts[]`、`keys[]` |
| 服务授权来的 provider | 显示「来自 <授权人> 的服务授权」，只读，不给退出/删除；说明「撤销或过期后会自动移除」 | 待对齐 Q3 |
| 「Agent 用哪个模型」说明卡 | 指向对象面板 → 设置 → 模型；说明可选模型由本机网关列出，含 `group/<档位>` | `agent.model.configure`，模型清单待对齐 Q4 |

列表排序：先本人添加的 provider（按显示名），再服务授权来的。显示名来自 provider 清单（Q2）；没有显示名时直接显示 provider ID。

## 3. 状态

### 3.1 网关与列表

| 状态 | 触发 | 呈现 | 操作 |
| --- | --- | --- | --- |
| 加载中 | 首次进入、刷新 | 列表骨架，不显示「还没有 provider」 | 刷新禁用 |
| 运行中 | `user.provider.list` 成功 | 绿色状态条：「所有 Agent 共用下面的账号和 Key。Key 由本机模型网关保管，mobe 不保存、也不显示 Key。」 | 全部可用 |
| 空 | 成功且 `providers: []` | 「还没有 provider。添加一个订阅账号或 API Key，Agent 就能调用模型。」+ 主按钮 | 添加 |
| 服务不可用 | `SERVICE_UNAVAILABLE` | 红色状态条：「模型账号服务不可用」，说明网关可能没安装或没运行、mobe 会在需要时尝试启动（第 19 条） | 重新检查；添加禁用 |
| 无权限 | `CALLER_NOT_AUTHORIZED` | 黄色状态条：「当前身份不能管理 provider」 | 无写操作 |
| 平台不支持 | 待对齐 Q1 | 红色状态条：「这台设备暂不支持模型网关」，说明 Agent 暂时不能调用模型（第 17 条，已知问题登记） | 了解原因 |
| 读取失败 | `DAEMON_ERROR` 或传输失败 | 「读取失败，列表状态未知」，**不显示成空列表** | 重试 |

不可用时不回退到 demo 数据，也不显示旧的 `agent.secret.*` 列表（N4）。

### 3.2 添加 API Key

| 状态 | 呈现 |
| --- | --- |
| 编辑 | Provider 选择（清单 + 「列表里没有？输入 provider 名」）；接入方式分段（仅当该 provider 同时支持两种）；密码输入框；复选框「作为新的一把 Key 添加，保留已有的 Key」 |
| 提交中 | 保存按钮转圈并禁用；输入框已清空 |
| 成功 `state: ready` | 关闭对话框，toast「Key 已交给本机网关保存」，刷新列表并展开该 provider |
| 失败 | 对话框内就地提示，保留 provider 与复选框选择，**不保留 Key** |
| 结果未知 | 关闭对话框，出现「结果未知条」，不自动重试 |

### 3.3 订阅登录（验证网址 + 用户码）

`user.provider.login {kind:"subscription"}` 返回 `ready`，或返回带 `operationId` 的流程对象；之后用 `user.provider.login.status` 轮询。

| `state` | 呈现 | 操作 |
| --- | --- | --- |
| （未开始） | 一句说明：会给出网址和验证码 | 开始登录 |
| `installing` | 「正在准备登录组件…」 | 取消登录 |
| `waiting` | 大号等宽 `userCode`（读屏按字符读）、「复制验证码」「打开登录网址」（`verificationUrl`，新窗口）、三步说明；「等待你在浏览器里完成授权…」；折叠区「浏览器跳到 localhost 打不开？」+ 回调网址输入 | 取消登录；提交回调网址 |
| `done` | 「已登录 <provider>。新账号已加入列表。」 | 完成（关闭并刷新） |
| `failed` | 「登录没有完成…」；若错误码为 `MODEL_AUTH_UNAVAILABLE`，改为提示在网关里开启订阅账号发现 | 重新开始 |
| `canceled` | 「已取消登录，没有添加账号。」 | 重新开始 / 关闭 |

轮询：`waiting`/`installing` 时每 2 秒一次 `login.status`（`retry: safe`）；失败 3 次后停止，显示「状态暂时读不到」和「重新检查」。
对话框在 `installing`/`waiting` 时不能点遮罩或按 Esc 关闭，只能「取消登录」（避免网关里留下悬空的登录）。
页面卸载时调用一次 `login.cancel`，不等待结果。

回调网址（`user.provider.login.callback {operationId, callbackUrl}`）按秘密处理：密码型输入框、提交后清空、不进日志和 toast；
只接受 `http://` 或 `https://` 开头，长度不超过 16384 字节（与 daemon 校验一致）。

### 3.4 退出账号 / 删除 Key

确认对话框按剩余启用数给出影响：
- 还有其他已启用的账号或 Key：「使用 <provider> 的 Agent 会改用其余 n 个已启用的账号或 Key。」
- 其余都已停用：预先提示「网关会拒绝删除正在使用的最后一把 Key，请先启用另一把」。
- 这是唯一一个：「删除后 Agent 将不能调用它的模型。」

确认后调用 `user.provider.logout {provider, accountId | keyId}`，成功返回 `state: "removed"`，然后刷新列表。
`MODEL_CONFIGURATION_CONFLICT` 时在对话框内显示「这是正在使用的最后一把 Key。请先启用另一把，再删除它。」，不关闭对话框。

启用/停用账号或 Key：契约里 `enabled` 只读，没有切换方法，本稿不提供开关（Q5）。

## 4. 方法与错误码映射

全部方法为 `daemon.provider-accounts`，audience `local-operator`；读方法 `retry: safe`，写方法 `retry: never`。

| 动作（actions.md） | 方法 | 参数 | 成功 |
| --- | --- | --- | --- |
| `provider.list.refresh` | `user.provider.list` | `{}`（或 `{provider}` 只刷新一行） | `{providers:[{provider, enabled, accounts[], keys[]}]}` |
| `provider.key.import` | `user.provider.login` | `{provider, kind:"api-key", secret, new?}` | `{provider, state:"ready"}` |
| `provider.login.begin` | `user.provider.login` | `{provider, kind:"subscription"}`（不得带 `secret`、`new`） | `ready`，或 `{operationId, state, userCode?, verificationUrl?}` |
| `provider.login.poll` | `user.provider.login.status` | `{operationId}` | 同上流程对象 |
| `provider.login.callback` | `user.provider.login.callback` | `{operationId, callbackUrl}` | 流程对象 |
| `provider.login.cancel` | `user.provider.login.cancel` | `{operationId}` | `{operationId, accepted:true}` |
| `provider.credential.remove` | `user.provider.logout` | `{provider, accountId}` 或 `{provider, keyId}`（二选一） | `{provider, state:"removed", …}` |

错误码（来自 `src/mobe/core/edge/api/request_catalog/provider_accounts/__init__.py` 的 `_ERRORS`）与界面文案：

| 错误码 | daemon 原因 | 界面文案 | 处理 |
| --- | --- | --- | --- |
| `TARGET_NOT_FOUND` | `unknown_preset` / `target_not_found` | 添加时：「本机网关不认识这个 provider 名。」删除时：「这个账号或 Key 已经不存在，列表已刷新。」 | 删除场景自动刷新 |
| `MODEL_CONFIGURATION_CONFLICT` | `already_configured` | 「这个 provider 已经有 Key。要保留旧 Key，请勾选『作为新的一把 Key 添加』。」 | 就地提示 |
| `MODEL_CONFIGURATION_CONFLICT` | `last_key_in_use` | 「这是正在使用的最后一把 Key。请先启用另一把，再删除它。」 | 就地提示 |
| `MODEL_AUTH_UNAVAILABLE` | `account_discovery_disabled` | 「请在模型网关里开启订阅账号发现后再登录。」 | 登录流程显示为失败 |
| `INVALID_ARGUMENT` | `invalid_key` 或参数超限 | 「请粘贴一把完整的 Key（不含空格或换行）。」 | 就地提示 |
| `MODEL_UPSTREAM_ERROR` | `request_refused` | 「模型服务拒绝了这个请求。请核对后重试。」 | 就地提示 |
| `SUBMIT_OUTCOME_UNKNOWN` | `outcome_unknown` | 「操作结果未知，已暂停重复提交。请刷新列表核对。」 | 结果未知条，不自动重试 |
| `SERVICE_UNAVAILABLE` | 其余 `ModelProviderError` | 「模型账号服务不可用。」 | 网关状态条 |
| `CALLER_NOT_AUTHORIZED` | 准入拒绝 | 「当前身份不能管理 provider。」 | 只读 |
| `DAEMON_ERROR` | 未预期异常 | 「操作失败，结果未知。请刷新列表核对。」 | 写操作按结果未知处理 |

同一错误码对应两个原因时（`MODEL_CONFIGURATION_CONFLICT`、`TARGET_NOT_FOUND`），按发起的动作区分文案，不解析英文 message。

## 5. 秘密与隐私

- Key 输入框 `type=password`、`autocomplete=new-password`、`spellcheck=false`。点「保存」时，**先**读值、清空输入框，**再**发请求；无论结果如何都不回填。
- Key 和回调网址只放在一次请求的参数里，不进 React state 之外的任何存储，不进日志、toast、错误上报、URL、`localStorage`。
- `userCode` 和 `verificationUrl` 不算秘密，可以显示和复制；`operationId` 不显示给用户。
- 列表只显示 `accountId`、`keyId`，契约不返回 Key 的值，界面也不做「显示 Key」。
- 删除 v4 里「仅填写 demo-valid…」这类演示提示；live 模式下绝不出现示例 Key 文案。

## 6. 现有 GUI 代码的去留

| 现有位置 | 处理 |
| --- | --- |
| `features/connections/CredentialsSection.tsx`、`shared-credentials-api.ts`、`credentials-view-model.ts`、`impl/secret-entries` | 被本页取代；按 Magpie 设计第 15 条的切片顺序，在 GUI 片里删除 |
| `features/agent-provider/impl/native-auth.tsx`、`login-files.ts`、`credential-list.tsx` | 第 6、20 条移除原生登录后删除 |
| `features/agents/impl/detail/CredentialsTab.tsx` | 改为只读的「模型」行：显示绑定的模型 ID 与 harness，入口跳到对象面板的模型选择 |
| `features/model/impl/model-key-save-adapter.ts` | 首次设置里的「保存 Key」改走 `provider.key.import` |
| `features/connections/PlatformIntegrationsSection.tsx` 等平台接入 | 保留，移到「平台接入」tab |

新代码建议放在 `gui/src/features/model-providers/`（`index.ts` 公共面 + `impl/`），只经生成客户端调用 `user.provider.*`，
遵守单一请求路径与 mock 只来自契约的门禁；Contract Mock 需要为 `user.provider.*` 提供 `accepted`/`empty`/`denied`/`unavailable` 之外的
`waiting`/`done`/`failed` 流程例子（Q6）。

## 7. 响应式与无障碍

- 宽度 < 760px：对话框改为底部弹出，高度上限 92dvh，底部留出安全区；provider 行不换行，名称过长时省略；所有可点区域 ≥ 44px。
- tab 使用 `role=tablist`；provider 行的「查看/收起」带 `aria-expanded`；状态条用 `role=alert`，流程状态用 `role=status`，另有一个 `aria-live=polite` 区域播报结果。
- 验证码用 `aria-label` 逐字符朗读；「复制验证码」成功后播报。
- 启用/停用不只靠颜色：状态点旁总有文字。
- Esc 关闭对话框，但登录进行中时 Esc 等同「取消登录」。

## 8. 验收清单

| 层次 | 内容 | 当前结果 |
| --- | --- | --- |
| 细化稿 | `prototype/provider-settings-v4.1.html` 在 1280 与 390 宽度下走通：场景切换、添加订阅、添加 Key、删除冲突、服务不可用；无脚本错误 | PASS（本 PR 内实测，见 README §5） |
| Contract Mock | 新页在 `contract-mock` driver 下覆盖 §3 每一行 | NOT_RUN（实现尚未开始） |
| 真实 daemon + Magpie | 订阅登录、导入 Key、删除最后一把 Key 冲突、网关停止时的状态条 | BLOCKED（Magpie 设计的 GUI 片未开工） |
| 原生壳 / 真机 | 底部弹出、软键盘不遮挡输入框 | BLOCKED |

## 9. 待对齐问题

| 编号 | 问题 | 建议 |
| --- | --- | --- |
| Q1 | 如何区分「网关未安装 / 未运行 / 平台不支持」？`user.provider.list` 只有 `SERVICE_UNAVAILABLE` 一个错误 | daemon 增加只读的网关状态方法，或在错误 details 中给出 `reason` |
| Q2 | provider 清单（显示名、支持订阅还是 Key）从哪来？第 13 条说由 daemon 向 Magpie 查询，契约里还没有方法 | 新增只读 `user.provider.catalog`；接上之前，界面只允许手输 provider 名 |
| Q3 | 服务授权写进 Magpie 的 provider 如何在列表里识别并标为只读？`user.provider.list` 没有来源字段 | 在 provider 项上加 `origin: {kind:"service-grant", grantor, grantId}` |
| Q4 | 对象面板选择模型时的可选模型 ID（含 `group/<档位>`）从哪来？ | 新增只读的网关模型清单方法，供 `agent.model.configure` 前选择 |
| Q5 | `enabled` 能否在 GUI 切换？ | 契约无切换方法，本稿不做；需要时另立方法 |
| Q6 | Contract Mock 需要订阅登录流程的多状态例子 | 在 openapi 例子里补 `waiting`/`done`/`failed`/`canceled` |
| Q7 | 第 2 节「实现前待核实项」中「管理接口能否删除单个订阅账号」未核实 | 未核实前，账号行的「退出」在 `TARGET_NOT_FOUND` 或 `SERVICE_UNAVAILABLE` 时就地说明原因 |
