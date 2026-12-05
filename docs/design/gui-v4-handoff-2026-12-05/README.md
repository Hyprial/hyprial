# GUI v4 设计稿交接：分析与实施说明（2026-12-05）

设计师交付了 v4 样式调整后的三份可离线打开的 demo。本目录把原件按字节归档，记录检查结论，并为实施补齐细节：
重点是「Agent 设置 · 模型 provider」页，已按 Magpie 方向重做（[provider-settings.md](provider-settings.md)）。

本目录是设计与交接材料，不是 GUI 实现，不改变任何运行时 API 或契约。正式实现仍在根 `gui/` 的 React 主线上进行，
遵循 [GUI 设计与研发规范](../../../gui/docs/ui-development-standard.zh-CN.md) 与 [单套 GUI 规则](../../../gui/docs/ui-development-standard.zh-CN.md#single-gui)。

| 文件 | 内容 |
| --- | --- |
| [DELIVERY.md](DELIVERY.md) | N7 交付说明：版本、入口、适用平台、已知缺口、验证步骤 |
| [actions.md](actions.md) | N2 稳定动作表：每个动作对应的契约方法或「无」 |
| [provider-settings.md](provider-settings.md) | 模型 provider 页的实施细节：状态、方法、错误码文案、秘密处理、代码去留、待对齐问题 |
| [gaps.md](gaps.md) | 除 provider 页外的功能缺口清单（G-xx），以及每项如何核对代码、出方案、与开发者确认、交设计师讨论 |
| `prototype/mobe-prototype-v4*.html` | 设计师原件，未改一个字节 |
| `prototype/provider-settings-v4.1.html` | 研发补齐的 provider 页细化稿（DEV-UI-001，待产品规范设计） |

## 1. 原件

来源：设计师上传的 `mobe-v4-demo.zip`（SHA256 `a6e208913f553ac70f0d01dce42f280629bb2bfcaf2d26c4398306b79823f307`），解压得到三个单文件 HTML。
图片与字体以 data URI 内嵌，不依赖本仓库其他文件。

| 文件 | 字节 | SHA256 | 用途 |
| --- | --- | --- | --- |
| `mobe-prototype-v4.html` | 544676 | `ae1a369c4e5d754448ea1f36dca1a04142b4853f11db2072bfe3c58c6e7d622b` | 已有组织的日常使用：对话、交付成果、动态、Agent 设置 |
| `mobe-prototype-v4-first-use.html` | 544721 | `6cacb41985c3defe949ccf864d02fae5cda0c0362d9c46348c2a2ec51db36c5f` | 首次使用：加入/创建组织、第一个任务、带引导提示 |
| `mobe-prototype-v4-invitee.html` | 247330 | `40e662b1fff4722b1b25de33ba64961d38f033737c07eac93f07f912288f6632` | 受邀人：打开分享的 recap，注册并加入组织 |

## 2. v4 的主要变化

与此前的极简讨论稿（侧栏「最近对话」、对象面板、左下角「动态」）相比，v4 保留了骨架，新增或调整了：

1. **侧栏**
   - mobe 卡片下显示当前空间「本机工作室 ▾」。
   - 「最近」右侧新增「资料库」入口。
   - 条目是对话，名称带「cell」后缀，如「消息重连 cell」。
   - 示例数据用「示例」标注。
   - 侧栏可以收成 64px 的图标栏。
2. **mobe 首页 = 交付成果流**：每张卡片包含 #主题标签、要点、「查看动态」；可编辑的卡片还带「任务」选择、可编辑的成果文本和「分享到动态」。
3. **动态**
   - 筛选改为「全部 / 我的收藏 / 我赞过的」，再按来源筛选。
   - 去掉了转发。
   - 每条记录带 #主题标签。
4. **＋ 菜单**：添加联系人、建立 cell、创建 Agent、通讯录。
5. **头像菜单**：通知、用户设置、Agent 设置（Key 与平台接入）、本机设备、重置本机记录、退出本机登录。
6. **Agent 设置**：凭据设置（Key、Auth）和平台接入（飞书）放在同一页。
7. **输入框**：改为多行 textarea，换行后圆角从胶囊变为 24px。
8. **吉祥物**：右下角常驻一个浮动的 mobé 形象（`.pet-stage`）。
9. **首次使用版**：分步引导提示，例如「成果已就绪。点卡片底部『分享到动态』…」。
10. **受邀人版**：先看 recap 摘要预览，再注册或登录并加入组织。

## 3. 检查结论

### 3.1 术语（对照根 [GLOSSARY.md](../../../GLOSSARY.md)）

- **对话不是 cell。** 术语表规定 cell 种类只有 agent、org、user；conversation 不是 cell，`conversation` 种类只作存储类别保留。
  v4 把群聊和任务对话命名为「… cell」，＋ 菜单里有「建立 cell」。实施时应改为对话（conversation）或群聊；
  「建立 cell」的真实含义需要设计师确认（建组织？建群聊？），见 [actions.md](actions.md) `cell.create`。
- **「本机工作室」是 OrgFS 空间。** 与此前「当前组织是 OrgFS 的一个空间」的结论一致，可沿用；数据来自 `orgfs.spaces` / `org.list`。
- **recap / 动态。** 术语表把 recap 放在 biz 层；契约里没有 recap、动态、收藏、点赞的方法。

### 3.2 真实性与安全（对照 [原型交付规范](../../guides/gui-prototype-handoff/prototype-contract.md) N4、N5）

以下行为只能留在演示模式，live 不能照做：

- **邀请签名私钥在浏览器里。** 首次使用版与受邀人版在浏览器生成 ECDSA P-256 密钥对，把私钥 JWK 存进
  `localStorage`（键 `mobe-v4-org-signing-*`），用它签发和校验邀请链接。真实邀请只能由 daemon 经 `org.invite` / `org.join` 签发与校验，
  浏览器不持有任何签名材料。
- **无密码本机账号。** 受邀人版写着「账号保存在当前浏览器，无需密码」。真实登录是设备登录（`auth.login.begin` → `auth.operation.get`），
  一个 home 永久绑定一个账号（AGENTS.md「daemon 先行」）。
- **一个账号只能加入一个组织。** 受邀人版有这句提示，但主界面又有空间切换「▾」。这是产品规则，需要设计师和负责人确认取哪一个。
- **演示开关。** 「重置本机记录」、示例 Key 提示（`demo-valid` 等）、「示例」条目只能在显式的演示模式出现。
- **数据源缺失。** 交付成果卡片、「分享到动态」、动态的收藏和点赞都没有 daemon 方法。实施时这些入口显示不可用，或等 biz 层提供方法，不能本地模拟成功。

### 3.3 品牌

右下角常驻的 mobé 是吉祥物。mobe 设计系统规定吉祥物只用于品牌插画（引导、空状态、加载、完成等时刻），
不作为常驻 UI 元素。产品内的标识应是 Living Cells 图形标（`mobe-symbol.svg`）。建议：
- 浮动吉祥物只在空状态和首次使用引导中出现。
- 手机上必须避开输入框和发送按钮（v4 在 390px 宽度下，吉祥物压在输入框右上方）。

### 3.4 值得保留

- 交付成果卡片：把「结果」从聊天记录里提出来，成为可编辑、可分享的对象，这和 recap 的定位一致。
- 首次使用的分步引导：只在需要时出现，不打断聊天。
- 平台接入的状态模型细致，已覆盖申请中、授权中、运行/停止、同步身份，和现有 `adapter.*` 方法一一对应。
- 侧栏收起为图标栏、多行输入框、示例数据统一标注「示例」。

### 3.5 provider 页

v4 的 provider 部分依赖的方法，按 [Magpie 设计](../provider-magpie-2026-11-27.md) 都将移除，详见 [provider-settings.md §1](provider-settings.md)。
本目录给出按 `user.provider.*` 重做的页面：订阅登录（验证网址 + 用户码）、导入 Key、一个 provider 下多个账号和 Key、
删除最后一把 Key 的冲突、网关不可用、服务授权来的 Key 只读，以及完整的错误码文案。

## 4. 与现有 GUI 的对应

| v4 区域 | 现有模块（`gui/src/features/`） | 契约方法 | 现状 |
| --- | --- | --- | --- |
| 侧栏最近对话、对话页 | `chat`、`agent-chat` | `conversations.*` | 已有方法 |
| 当前空间 ▾ | `org` | `org.list`、`orgfs.spaces` | 已有方法；单组织/多组织规则待确认 |
| 资料库 | — | 无附件方法；`orgfs.ls` 可列空间文件 | 待对齐 |
| 交付成果、分享到动态、动态 | — | 无 | 缺后端，显示不可用 |
| ＋ 添加联系人 / 通讯录 | `account`、`agents` | `identity.users.add` / `.list`、`agent.list` | 已有方法 |
| ＋ 创建 Agent | `agents` | `agent.create` | 已有方法 |
| ＋ 建立 cell | — | 待对齐 | 术语问题见 §3.1 |
| 头像菜单 · 退出本机登录 | `account` | `auth.logout` | 已有方法 |
| 本机设备 | `settings` | `daemon.status`、`autoupdate.status` | 已有方法 |
| Agent 设置 · 模型 provider | `connections`、`agent-provider`、`model` | `user.provider.*` | 按 provider-settings.md 重做 |
| Agent 设置 · 平台接入 | `connections` | `adapter.*` | 已实现，换样式即可 |
| 首次使用 · 加入/创建组织 | `onboarding`、`org` | `org.create`、`org.join`、`auth.login.begin` | 已有方法；原件是本地假登录 |
| 受邀人页 | `onboarding` | `org.join`、`auth.login.begin` | 预览范围待对齐 |

## 5. 本 PR 的检查记录

实测（2026-12-05，Playwright Chromium，1440×900 与 390×844；四个文件都不引用外部资源）：
- 三份原件均能离线打开，首屏无脚本错误。
- 主版「头像菜单 → Agent 设置」：添加 Key、自定义地址、添加平台接入的对话框都能打开。
- `provider-settings-v4.1.html` 在 1280×860 与 390×844 下走通以下流程，无脚本错误：
  - 场景切换：已配置、空、服务不可用、无权限、平台不支持、结果未知
  - 添加订阅（installing → waiting → done）
  - 添加 Key
  - 删除时的「最后一把 Key」冲突

依据读码推断、未运行：
- provider-settings.md 的方法与错误码映射，来自 `contract/daemon-request/openapi.json` 和 `src/mobe/core/edge/api/request_catalog/provider_accounts/__init__.py`，没有对真实 daemon 或 Magpie 调用验证。

BLOCKED：真实 daemon + Magpie、Contract Mock 下的新页面、原生壳与真机。

## 6. 下一步

按 [gaps.md §2](gaps.md#2-每一项的处理流程) 的流程逐项推进，状态记在 [gaps.md §1](gaps.md#1-缺口清单)。

1. 请设计师确认 §3.1 的命名、§3.2 的单组织规则、§3.3 的吉祥物位置，并在下一版原件里吸收 provider 页细化稿。
2. provider-settings.md §9 的 Q1–Q4 需要 daemon 一侧给出方法（网关状态、provider 清单、授权来源、网关模型清单），由 Magpie 线排期。
3. GUI 实现按 Magpie 设计第 15 条的切片顺序，在 daemon、CLI 片之后进行；实现 PR 使用 [UI 交接模板](../../../gui/docs/ui-change-handoff-template.zh-CN.md)。
