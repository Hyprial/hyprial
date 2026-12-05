# DELIVERY · mobe GUI 原型 v4（含 v4.1 provider 细化稿）

按 [原型交付规范](../../guides/gui-prototype-handoff/prototype-contract.md) N7 填写。设计师原件未附 DELIVERY.md，本文件由接入方根据原件整理。

| 项 | 内容 |
| --- | --- |
| 原型版本 | v4（设计师原件，2026-12-05 收到）；v4.1 仅含研发补齐的 provider 页（DEV-UI-001） |
| 入口 | `prototype/mobe-prototype-v4.html`（日常使用）、`prototype/mobe-prototype-v4-first-use.html`（首次使用）、`prototype/mobe-prototype-v4-invitee.html`（受邀人）、`prototype/provider-settings-v4.1.html`（provider 页） |
| 资源 | 均为单文件；图片与字体以 data URI 内嵌，没有 `<link>`、外部脚本或远程字体，离线可完整打开（N6） |
| 适用平台 | 桌面浏览器与手机宽度（断点 760px）；未在原生壳内验证 |
| 契约基线 | `dev` 63cf1732 的 `contract/daemon-request/openapi.json` |
| 模式 | 全部是演示：数据存于浏览器 `localStorage`（键前缀 `mobe-v4-`），不连接 daemon。v4.1 不写任何存储 |
| 动作表 | [actions.md](actions.md) |
| 相对上一版的变化 | [README.md §2](README.md#2-v4-的主要变化) |
| 已知缺口 | [README.md §3](README.md#3-检查结论)、[gaps.md §1](gaps.md#1-缺口清单)、[provider-settings.md §9](provider-settings.md#9-待对齐问题) |

## 验证步骤

1. 用浏览器直接打开四个 HTML，确认首屏正常、控制台无报错。
2. `mobe-prototype-v4.html`：头像 →「Agent 设置」→「添加 Key」/「添加接入」，对话框能打开和关闭；窗口缩到 390px 宽，侧栏与对话切换为单栏。
3. `provider-settings-v4.1.html`：
   - 用顶部「场景」切换六种状态。
   - 「添加 provider → OpenAI → 开始登录 → 打开登录网址」，应走到「已登录」。
   - 「DeepSeek → 查看 → 删除 deepseek-1 → 删除 Key」，应出现「最后一把 Key」冲突。
   - 勾选「显示接线说明」，查看每个动作对应的方法。
4. 原件 SHA256 与 [README.md §1](README.md#1-原件) 一致：`sha256sum prototype/mobe-prototype-v4*.html`。

## 无秘密声明

原件中的示例 Key 只有 `demo-valid` / `demo-rejected` / `demo-timeout` 这类演示值。
首次使用与受邀人原件在浏览器运行时生成 ECDSA 密钥对并存进 `localStorage`，这些材料不在文件里，入库内容不含任何真实凭据。
