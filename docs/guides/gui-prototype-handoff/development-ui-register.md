# 研发 UI 补齐台账

按 [实施规范 N1.1](prototype-contract.md#n11研发先补产品后续统一设计) 登记研发为解除阻塞而先行补齐、待产品统一设计的 UI。
状态取值：研发已实现 / 已交接 / 产品已纳入 / 接入回归通过。只追加，状态变化时更新原行。

| 编号 | 缺口/需求 | 平台/页面 | PR/commit/路径 | 验证与脱敏截图 | 待产品事项 | 状态 |
| --- | --- | --- | --- | --- | --- | --- |
| DEV-UI-001 | v4「Agent 设置」的 provider 部分依赖将按 Magpie 设计移除的方法（`agent.secret.provider-*`、`agent.provider.*`），缺少订阅登录、多账号/多 Key、网关不可用等状态 | 桌面与手机 · Agent 设置 · 模型 provider | `docs/design/gui-v4-handoff-2026-12-05/prototype/provider-settings-v4.1.html`，说明见同目录 `provider-settings.md`；PR 见该目录 README | 细化稿在 1280 与 390 宽度下走通六个场景与三条流程（README §5）；只有演示数据，无截图入库 | 视觉与文案统一；吸收进下一版原件；确认 provider-settings.md §9 的 Q1–Q4 | 研发已实现（设计稿），待交接 |
