# mobe 受管会话的技能默认装配

2026-12-05 经负责人批准。此决策适用于包含受管技能拆分的版本，本文档本身不改变已安装版本的行为，也不宣布发版。

## 术语与实施政策

受管技能是 mobe 在受管会话启动时交给 harness 的操作说明。`mobe-agent` 是面向受管 agent 的技能；用户在自己的 harness 项目中安装的公开 `mobe` 技能面向操作者，项目安装独立于受管会话装配。技能随包分发只说明本机有这份资源。默认装配和显式装配分别由启动计划与用户的插件 manifest 决定。

| Harness | 拆分后的默认受管技能 | 显式配置 |
| --- | --- | --- |
| Claude Code、Pi | `mobe-agent`，只装配这一份内置默认技能 | v1 插件 manifest 可为相应 harness 追加 `kind: "skill"` 条目 |
| Codex | 沿用现有能力，不新增默认技能注入 | v1 插件 manifest 沿用现有支持的 MCP 配置 |

旧版本的 Claude Code 和 Pi 默认计划会枚举包里带 `SKILL.md` 的目录；拆分后的版本通过明确选择 `mobe-agent` 生成默认计划。`mobe-ops`、`comm-type`、`zen-mobe`、`stc` 和 `ste100` 仍随包提供，可由用户明确选用。向包中添加技能资源不会增加默认装配。预期的 `mobe-agent/SKILL.md` 缺失时，适用的 Claude Code 和 Pi 装配必须报失败，以免继续生成缺件的计划。

技能文本只提供操作说明。MCP、Pi 扩展、harness 的审批及 daemon 的授权检查各按现有机制决定工具是否可用。包装技能、在 manifest 中选择技能或加载该技能都不会授予工具权限。

## 升级边界

启动时读取用户已有的 `$MOBE_HOME/plugins/plugins.json`，沿用 v1 格式及显式条目。没有 manifest 时使用该版本的默认装配。升级不创建或改写 manifest，不复制旧技能到 home，也不自动迁移旧条目。需要继续使用旧技能的用户可以按[升级指南](../guides/managed-skill-defaults-upgrade.md)显式选回。

manifest 解析、路径解析与各 harness 计划的实现见[插件 loader](../../src/mobe/core/app/plugins.py)。计划可用于验证配置和装配清单，实际 harness 的发现与调用需在启动后的会话中验证。
