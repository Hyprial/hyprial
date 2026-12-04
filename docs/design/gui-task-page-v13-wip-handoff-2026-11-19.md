# GUI 任务页 v13 WIP 交接

- Change ID：`GUI-TASK-V13-WIP-2026-11-19`
- 刷新任务：`GUI-TASK-V13-PR72-20261203 / REFRESH-01`
- 状态：`WIP`，待同版本独立审查
- 目标分支：`dev`
- 文件基线：GitHub PR #72 head `9a67e5ef55b91f9c1c29f9dcfbf0bdbab23ae0cd`
- dev 交互对照：`ad3f70e525c6292cb3018e2b4f338483d0332161`
- mobe 视觉对照：`6f0c3175ba35e974292a29a9a60f24cb5979098b`
- 页面：任务
- 原型：`gui/docs/modules/task-page-v13.html`

## 1. 目标与边界

本文件交接一个可由浏览器直接打开的单文件任务页原型。任务页原型用固定脱敏数据说明 OrgFS 工作项、PAC 总体状态和步骤进度。原型也展示依赖和输出，供后续正式组件化使用。

任务页原型不是正式页面，也不连接实时 daemon 或读取真实 OrgFS/PAC。任务页原型不执行、编辑或恢复任务，没有新增路由、接口、数据库或凭据。

## 2. 本轮对照来源

### 2.1 交互、可访问性和集成方式

以下 `dev` `ad3f70e…` 文件只用于对照壳、响应式导航、共享组件用法和相邻页面行为：

- `gui/src/app/AppShell.tsx`
- `gui/src/components/Rail.tsx`
- `gui/src/components/RailFrame.tsx`
- `gui/src/components/primitives/{Button,Card,PageHeader,States}.tsx`
- `gui/src/styles/{app,primitives,tokens,workspace-pages}.css`
- `gui/src/pages/{Start,Connections,Contacts,Org,Settings}Page.tsx`

该对象的 `gui/src/styles/themes/hyprial-v5.css` SHA-256 为 `4d4dffd9efea81fa11adfa2f1435ec0d00afb1d9a0fe02c49f0c716bc0900f6a`。该主题文件不是本轮具体视觉值的权威。

### 2.2 mobe 视觉主题

按 mobe commit `6f0c3175ba35e974292a29a9a60f24cb5979098b` 的 `docs/theme-consumption.md`，以 `brand/themes/resolver.mjs` 显式执行：

```js
resolveTheme(index, "mobe:cream-deep-green:light:jelly-glass", {
  root,
  mode: "review",
})
```

结果是完整十成员包，轴为 `cream-deep-green / light / jelly-glass`，状态为 `provisional`，并返回 `non-production theme package` 警告。两个 UI token 成员为：

- `baseUiTokens`：`tokens.css`，SHA-256 `667bb154d22e8249f310740d197784d78b14cd10d1fa28d533fb284fb02ec86f`
- `mobeUiOverlay`：`brand/themes/css/cream-deep-green/light.css`，SHA-256 `83a7e2bccea494735562c618d70d455e0b7a532f2fa05e9cdb343994d2113c44`

关键映射：

| 原型用途 | mobe token | 值 |
| --- | --- | --- |
| 页面底 | `--mobe-ui-background` | `#FAFCEF` |
| 表面 | `--mobe-ui-surface` | `#FFFFFF` |
| 下沉控件 | `--mobe-ui-surface-sunken` | `#F5F2DA` |
| 选中表面 | `--mobe-ui-surface-selected` | `#DDE8C1` |
| 强文本 | `--mobe-ui-text-strong` | `#1F2F25` |
| 正文 / 次要文字 | `--mobe-ui-text-body` / `--mobe-ui-text-muted` | `#415248` / `#59685E` |
| 主行动 | `--mobe-ui-action-primary` | `#1F2F25` |
| 次行动 | `--mobe-ui-action-secondary` | `#D1F049` |
| 焦点环 | `--mobe-ui-focus-ring` | `#1F2F25` |

`tokens.css` 在这里仅作为原始 token 数值来源：`--r-lg` 为 28px，`--h-btn-md` 为 48px；其中 `--shadow-card` 是非空值。组件语义与默认样式锁定到 mobe commit `6f0c3175ba35e974292a29a9a60f24cb5979098b` 的稳定文档路径：

- `DESIGN.md` §0.1 规定静止表面不使用阴影，并把 shadow token 保留给浮层；
- `components/Card/README.md` 规定 Card 默认 `md` 对应 `--r-lg` 28px，并使用平面、无阴影表面；
- `components/Input/README.md` 规定 Input 默认使用 `pill`，高度使用 `--h-btn-md` 48px；
- `components/Select/README.md` 规定 Select 默认使用 `pill`。

原型内联已核验的 mobe 数值，并按上述组件文档应用 Card、Input 和 Select 的默认语义。现有 `--ui-*` 消费面映射到这些数值；本轮没有修改生产主题。

`design-system.source.json` 当前记录：

- `desiredDefaultThemeId = "mobe:cream-deep-green:light:jelly-glass"`
- `activeDefaultThemeId = null`
- `projectionStatus = "ready"`

`brand/themes/index.json` 的 `aliases` 为空。原型使用完整 ID，不使用 `mobe:default`，不把 provisional 包描述为生产激活。正式运行时代码仍须通过 resolver 原子消费十个成员。本原型的内联值不代表主题安装或默认激活。

## 3. Current scope

### 3.1 固定脱敏数据

- `workItems` 固定为 5 项，ID、人员和时间均为演示值。
- PAC list/status 固定为 5 条脱敏记录；原型不发网络请求。
- 页面顶部、详情和页脚均标记 `FIXTURE · 演示数据` 或固定脱敏样例。

### 3.2 列表与状态

- 工作项状态和 PAC 总体状态分列展示，不互相代替。
- PAC 步骤进度保留完整横向轨道；轨道按依赖层分段，同层并行步骤在同一段内并列。
- “工作项状态”“PAC 状态”“关联关系”为三个独立筛选器，另保留搜索。
- 无 PAC 关联的 `M-design-collab` 仍出现在列表中，并显示“未关联 PAC”。
- “本人可处理”只由当前固定记录中的用户步骤推导。

### 3.3 详情

- 详情平铺工作项概览和步骤依赖，不用标签页隐藏这两个区域。
- 概览显示工作项负责人、可用时的被指派人、工作项状态和打开/关闭时间；仅在 fixture 提供时显示文件路径、验收说明或日志。PAC 总体状态显示在详情标题区。
- 步骤仅显示步骤 ID、负责人、步骤状态和步骤输出；不展示 request ID、message ID、内部 reason/ref 或控制字段。
- 依赖图支持步骤选择；同层并行关系有可见说明。

## 4. 本轮有证据的修正

1. 删除旧原型第二套 `--dev-*` 主题层，显式记录完整 mobe ID，并把核验后的 overlay 值映射到 `--ui-*`。
2. 更新为当前 dev 壳结构：删除额外桌面顶栏，使用 72px 侧栏、图形图标和“聊天”标签。
3. 641–979px 保留侧栏；640px 及以下使用顶部品牌区和固定底部导航。
4. 窄屏列表改为卡片，不再隐藏工作项状态或 PAC 状态。
5. Card 改为平面表面和 mobe 圆角；搜索与筛选改为 48px 胶囊。
6. FIXTURE 标签、关闭按钮标签、表格移动端字段标签和焦点环按当前规范补齐。
7. 保留三组筛选、5 条工作项、无关联项、详情、依赖图、步骤选择和输出行为。

## 5. Out of scope

本 WIP 明确不包含：

- 正式 GUI 路由或菜单接入；
- 实时 daemon、真实 OrgFS/PAC 请求或真实状态刷新；
- OrgFS 编辑器；
- 任务编辑、移动、恢复或历史；
- PAC 执行、取消或其他写操作；
- 新增 HTTP 路由、数据库、凭据或字段契约；
- mobe 主题安装、发布、默认激活或生产主题修改；
- 修改旧 `src/gui`、原生壳或任何非本双文件路径。

任何正式集成都必须另行授权，并重新验证 capability、身份、错误、空态、加载态和 unknown 状态；不能把 fixture 行为直接换成真实写操作。

## 6. 响应式与可访问性说明

- 1440px、900px 和 390px 均无页面横向溢出。
- 390px 下 5 个底部导航项、3 个筛选器、工作项状态和 PAC 状态均在视口内；列表与详情可独立纵向滚动。
- 详情触发器是原生 `button`，抽屉是原生 `dialog`。打开后焦点进入关闭按钮；按 Escape 关闭后焦点返回触发器。
- 搜索与筛选保留原生输入控件语义和可见焦点环。
- `prefers-reduced-motion` 下关闭转场。

## 7. 验证记录

本轮验证对象是上述 PR head 双文件基线上的未提交补丁，不引用迁移前 PASS。

- 差距与 RED：`evidence/gap-analysis.md`、`evidence/red-probe.txt`。RED 退出码 1，记录旧主题层、旧壳、窄屏状态隐藏和移动导航缺失。
- mobe resolver：PASS。完整输出在 `evidence/mobe-theme-resolution.json`，来源说明在 `evidence/mobe-theme-source.md`。
- 内联脚本：提取 1 个脚本，`node --check` PASS。
- 浏览器/Node smoke：`evidence/prototype-contract-probe.mjs` PASS，1440 / 900 / 390 三视口 `failures=[]`。
- 列表契约：3 个筛选器、5 个工作项、无关联项、工作项状态、PAC 状态均 PASS。
- 详情契约：原生按钮、详情焦点、4 个依赖节点、详情滚动、Escape 关闭和焦点返回均 PASS。
- 滚动：三视口页面与详情均实际设置非零 `scrollTop`，PASS。
- `git diff --check`：PASS。
- `hyprial-pr check`：NOT APPLICABLE。该命令是 Forgejo preflight，目标为 GitHub PR #72；本机调用还因缺少 Forgejo login `hyprial` 返回退出码 1。没有交互添加登录或改写用户配置。
- GitHub gate / PR hygiene：PENDING。当前任务禁止远端写入，交由后续同版本远端验收。
- 截图：`evidence/verified-1440.png`、`verified-390.png`、`verified-detail-1440.png`、`verified-detail-390.png`。

独立 Reviewer 需基于这同一补丁和同一证据重新运行；旧审查结论不能代替本轮审查。

## 8. 当前限制与下一步

- 当前仍是单文件、只读、固定脱敏 fixture。
- 没有验证真实 daemon、真实身份、真实权限、实时刷新或写操作；这些结论为 UNKNOWN，而不是 PASS。
- mobe 主题包是 `provisional`，`activeDefaultThemeId` 仍为 `null`。
- Forgejo `hyprial-pr check` 不适用于 GitHub PR #72；GitHub gate / PR hygiene 仍待后续远端验收。
- 下一步仅是同版本独立审查。通过前不提交、不 push、不更新 PR、不合并、不发布。
