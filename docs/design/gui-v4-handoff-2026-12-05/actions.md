# v4 动作表（N2 / N7）

按 [原型交付规范](../../guides/gui-prototype-handoff/prototype-contract.md) N2 登记 v4 及 v4.1 细化稿里的用户动作。
「原件标识」是设计师原件里的 `data-a` 或按钮文案，只用于对照，不是接入依据；接入只认左列的稳定动作 ID。
「方法」列以 `dev` 63cf1732 的 `contract/daemon-request/openapi.json` 为准；写「无」表示契约里没有对应方法，界面在 live 模式下必须显示不可用，不能模拟成功。

分类：UI = 纯界面动作（导航、展开、选页）；业务 = 会读写 daemon 状态。敏感字段只写字段名。

## 1. provider 页（v4.1 细化稿）

| 动作 ID | 类 | 原件标识 | 方法 | 敏感字段 | 允许重复点击 |
| --- | --- | --- | --- | --- | --- |
| `provider.list.refresh` | 业务 | `refresh` | `user.provider.list` | — | 是（safe） |
| `provider.add.open` | UI | `key-add` | — | — | 是 |
| `provider.add.pick` | UI | `ms-provider` 下拉 | 清单待对齐（provider-settings.md Q2） | — | 是 |
| `provider.key.import` | 业务 | `key-add` 表单提交 | `user.provider.login` `kind=api-key` | `secret` | 否：提交中禁用；结果未知时整页禁用添加 |
| `provider.login.begin` | 业务 | （原件无） | `user.provider.login` `kind=subscription` | — | 否 |
| `provider.login.poll` | 业务 | （原件无） | `user.provider.login.status` | — | 自动，每 2 秒 |
| `provider.login.callback` | 业务 | （原件无） | `user.provider.login.callback` | `callbackUrl` | 否 |
| `provider.login.cancel` | 业务 | （原件无） | `user.provider.login.cancel` | — | 否 |
| `provider.credential.remove` | 业务 | `key-delete` | `user.provider.logout` | — | 否：确认后禁用 |
| `provider.row.toggle` | UI | `key-detail` | — | — | 是 |
| ~~`key-rotate`~~ | — | `key-rotate` | 删除：替换 Key 等于先导入新 Key（`new:true`）再删除旧 Key | — | — |
| ~~`key-test`~~ | — | `key-test` | 删除：`agent.secret.provider-test` 按 Magpie 设计第 7 条移除 | — | — |
| ~~`grant-revoke`~~ | — | `grant-revoke` | 删除：第 8 条后不再按 Agent 授权 | — | — |
| ~~`auth-refresh` / `auth-detail`~~ | — | 同名 | 删除：第 6、20 条移除原生登录文件 | — | — |

## 2. 平台接入（v4 原件，未改）

| 动作 ID | 原件标识 | 方法 |
| --- | --- | --- |
| `platform.list.refresh` / `platform.reload` | `platform-refresh` / `platform-reload` | `adapter.list` / `adapter.reload` |
| `platform.add.begin` / `.refresh` / `.cancel` | `platform-add*` | `adapter.onboard.begin` / `.operation` / `.cancel`；使用已有应用为 `adapter.register` |
| `platform.authorize.*` | `platform-authorize` / `platform-auth-refresh` / `platform-auth-cancel` | `adapter.authorization.begin` / `.operation`、`.status` / `.cancel` |
| `platform.run.toggle` | `platform-run` | `adapter.start` / `adapter.stop` |
| `platform.identities.sync` | `platform-sync` | `adapter.identities.sync` |
| `platform.remove` | `platform-delete` | `management.adapter.remove.preview` → `management.adapter.remove` |

现有实现：`gui/src/features/connections/platform-integrations-api.ts`。App Secret 属敏感字段（`adapter.register`）。

## 3. 主界面

| 动作 ID | 类 | 原件标识 | 方法 | 备注 |
| --- | --- | --- | --- | --- |
| `conversation.open` | UI | `conv` | `conversations.get` / `conversations.history` | |
| `conversation.send` | 业务 | `send` | `conversations.post` | 失败保留草稿；结果未知不重发 |
| `conversation.panel.toggle` | UI | `panel` / 顶部名字 | — | |
| `space.switch.open` | UI | 「本机工作室 ▾」 | `org.list`、`orgfs.spaces` | 名称按 OrgFS 空间展示 |
| `library.open` | UI | 「资料库」 | `orgfs.ls`？ | 待对齐：原件写「发送附件后会显示在这里」，契约没有附件方法 |
| `contact.add` | 业务 | ＋ →「添加联系人」 | `identity.users.add` | |
| `cell.create` | 业务 | ＋ →「建立 cell」 | 待对齐 | 原件把对话叫 cell，与术语表冲突，见 README §3.1 |
| `agent.create` | 业务 | ＋ →「创建 Agent」 | `agent.create` | |
| `contacts.open` | UI | ＋ →「通讯录」 | `identity.users.list`、`agent.list` | |
| `deliverable.share` | 业务 | 「分享到动态」 | 无 | recap/动态没有 daemon 方法（GLOSSARY：recap 属 biz） |
| `deliverable.edit` | 业务 | 交付成果「成果（可编辑）」 | 无 | 同上 |
| `feed.open` / `feed.filter` | UI | `feed` / `feedFilter` | 无 | 「我的收藏」「我赞过的」需要存储方 |
| `feed.like` / `feed.save` | 业务 | `like` / `save` | 无 | |
| `feed.reply` | 业务 | `reply` / `sendReply` | `conversations.post`（续写原对话） | 需要 recap → conversation 的引用 |
| `account.menu.open` | UI | `pop` me | — | |
| `account.logout` | 业务 | `logout` / `confirmLogout` | `auth.logout` | 原件「退出本机登录」 |
| `demo.reset` | UI | 「重置本机记录」 | — | 只能存在于演示模式（N4） |

## 4. 首次使用与受邀人

| 动作 ID | 原件 | 原件标识 | 方法 | 备注 |
| --- | --- | --- | --- | --- |
| `org.dialog.open` / `org.create` / `org.join` | first-use | `orgDialog` / `orgSubmit` / `orgMode` | `org.create` / `org.join` | |
| `org.example` | first-use | `orgExample` | — | 演示专用 |
| `onboarding.login` | first-use | `localLogin` | `auth.login.begin` → `auth.operation.get` | 原件是本地假登录，必须换成真实设备登录 |
| `org.members.add` | first-use | `addMembers` | `org.invite` | |
| `invite.preview` | invitee | 页面主体 | 待对齐 | 未入组前能看到多少 recap 内容由谁授权，未定义 |
| `invite.register` / `invite.login` | invitee | 「注册并加入」/「登录」 | `auth.login.begin` + `org.join` | 原件「账号保存在当前浏览器，无需密码」不能进入 live |
