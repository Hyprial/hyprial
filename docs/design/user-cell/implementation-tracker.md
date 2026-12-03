# User Cell 实施台账

[设计与首登 JSON](architecture-and-implementation.md) · [WIP 文档 PR #147](https://github.com/Hyprial/hyprial/pull/147) · [进度页源文件](progress.html) · [L1–L6 架构、存储图及原始证据](https://github.com/Hyprial/hyprial/blob/24bd429e6cd2322f1d59ae9da6c7f6f9931ce89e/docs/reference/architecture-2026-12-03/README.md)

`codex-user-cell` 负责开发并维护 #147 计划。自 UC01 起，每个后续实施 PR 由 `cc-user-cell-review` 独立审核。实施依据为 #147，#143 的文件组、旧安装盘点及上游依赖用于核对遗漏。原设计读码基线为 `7325e9a1`，分片初稿核对至 `f71dfdba`；本轮对照 `dev@50a8369b` 已合入的 [#135 架构边界](https://github.com/Hyprial/hyprial/pull/135) 和 [#97 Magpie 设计](https://github.com/Hyprial/hyprial/pull/97)。每片开工前重新固定实际基线。

内网浏览入口与 daemon-request 看板同主机，User Cell 使用端口 18828、路径 `/user-cell/`。页面直接读取本目录的台账，刷新可见最近发布的版本；PR 与 CI 信息由负责人核实后回填。

## 子 PR 和验收条件

每行计划交付一个子 PR。文件数估算包含测试、契约、生成物、术语和指南。开发负责人在开 PR 和改 base 后以 `git diff --name-only BASE...HEAD` 核算。预计超过 50 个文件时，优先按可独立验收的行为再拆，并把新编号、依赖和验收归属回填本表。含有公开行为切换的片保留对应的契约与消费者；准备工作可以先行合入。

| 编号 | 交付 | 直接前置 | 文件估算 | 可观察的验收结果 |
|---|---|---|---|---|
| UC01 | 固定已有安装与请求样本 | 无 | 6–14 | 在隔离 home 记录永久绑定、含隐藏项的 registry、设备、目标、队列、conversationId、每目标回执及有效 grantId。保存已投递、推送结果未知、guest 无可信绑定三类脱敏样本，供 UC09 人工核对和隔离演练。 |
| UC02 | 拆分当前收件策略、传输和回执 | UC01 | 12–24 | 封装 adapters/user_delivery 与 messaging 的交接。本机入队、跨 owner 推送、重复操作、超时及复制中断在改动前后给出相同回执。 |
| UC03 | 增加 user kind 和受信 writer 校验 | UC01、D1、#142 步骤 5 排期 | 12–24 | codec 往返设计 §3 零成员 JSON；从可信 uid 复算 Cell ID，拒绝错 issuer、scope、writer、重复 ref 和私密字段。更新 kind 契约和术语，覆盖本机及副本读取入口。 |
| UC04 | 建立 owner 私有存储和待复制记录 | UC03、Storage 公共面 | 12–26 | 未加入组织的用户可使用 owner-home；同 owner 多空间读并集、写最小 space id，只读不建空间。并发初次写、写后崩溃、复制失败再恢复，均重获同一 Cell；本人空间的 writer 与 ACL 得到验证。本地已提交与远端已复制分别可查。 |
| UC05 | 接通首登、重登、登出恢复 | UC04 | 16–32 | daemon 只取已提交的 issuer/sub 和当前代次；两种 until 都能恢复。无组织、无 Agent、未安装 Magpie 且设备未就绪时仍有零成员 Cell，改名重登保持 ID，退出后旧操作失效，换账号沿用 home 冲突语义。identity.whoami 继续仅经 IPC 查询调用会话。 |
| UC06 | 登记设备与公开密钥，按设备合并 | UC04、UC05 | 18–36 | 两台设备并发登记后均保留；同代撤销优先，同代不同 key 暂停使用；旧代次重放无效。逐次核验签名用途；私钥留本机，设备成员资格与组织准入分别验证。 |
| UC07 | 按稳定 uid 解析收件人并接入 durable inbox | UC02、UC05 | 14–28 | messaging 持有队列、历史与回执；改名保持同一对话。daemon 根据用户选择从可信目录解析 uid，guest 或重名项保持未解析。切换后旧 wire 地址明确拒绝。本机收件不依赖可用推送目标。 |
| UC08 | 跨 host 接收设备与推送交接 | UC06、UC07、D3 | 16–32 | 显式选一台有目标的设备；旧机停收并结清或交接后启用新机。故障注入与真实双 host 分别验证推送后丢回执只查询原操作、不会二次推送；交接未明时本机仍能入队。 |
| UC09 | 旧安装人工切换指南与隔离演练 | UC06、UC07、UC08、D2 | 6–14 | 用受支持操作演练备份、停写、重新配置目标、核对历史与未结回执、确认唯一接收设备和回退。对照 UC01 的 ID、数量和可见性；无法核实的条目留存原备份并标 BLOCKED。交付命令、核对表和演练证据，不编写迁移代码或旧版兼容路径。 |
| UC10 | Routine 升级通知切换到 uid | UC07、UC09 | 8–20 | PAC 生成的新通知使用规范人地址。旧 escalate_to 由操作人核对、重新配置；在途未知回执沿用原操作查询。普通 Agent home 由 daemon 内部准备；首登及通知链路不调用 agent.ensure-home 或 agent.runtime-context。 |
| UC11 | 切换人的公共入口，停止隐式创建 | UC09、UC10、D2、Daemon Request 契约对齐 | 26–46 | 同片切换 restore、规范人地址、旧用户 Agent 的配置与读取入口（含 ps.userAgent、includeUserAgent），同步 MethodSpec、OpenAPI、IPC、CLI、共享 GUI 与 Contract Mock。清洁 home 首登、重启、给自己发消息后，含隐藏项的 registry 零新增 Agent，零默认 routine/PAC 图。 |
| UC12 | 授权方策略、组织段与执行端 | UC06、Org 段与 writer 公共面 | 18–36 | 两 owner 三设备验证受保护段、组织加入/退出、指定接收设备及密文、@members 禁带凭据。同组合续订保留 grantId，撤销后重签获新 ID。暴露端重算准入，接收端仅按来源移除。模型网关分支只交接有效 grant、来源与撤销/到期事实。Provider 线负责两端 Magpie 的 Key 签发、登记与撤下；User Cell 不存模型 Key。 |
| UC13 | 过期、离线撤销与旧快照重放 | UC12、D4 | 10–24 | 区分重联网、收到有效撤销、实际撤下权限三个时点；覆盖乱序、过期、断网后陈旧状态企图扩大准入、七天清理后的旧快照。按 D4 选定证据验证重放不能复活权限。 |
| UC14 | 跨 owner 的参与者空间与 ACL | UC04、UC07、Org/Storage/Messaging 对齐 | 14–30 | messaging 按去重排序的参与者选择 chat space；同集合的不同会话有各自文档。加入第二人保持原私有空间 ACL，验证同组织第三人不可读，并发建立/恢复与退组不丢历史。 |
| UC15 | 删除旧写入路径，实机验收及收口 | UC10、UC11、UC13、UC14 | 14–34 | 清点旧地址生成点、隐藏 agent 特例、旧写入口及调用方；AST 检查公共面和 daemon 组装；A8 检查公开 schema、错误与示例，排除凭据位置、原生路径、启动环境变量及 harness 专属错误码，CLI/GUI 只请求和呈现。复演无 Agent 首登、旧安装切换、双机收件和三设备撤销。核对术语、指南、适用 skill 和最终 merge SHA。 |

## 待裁定与跨线接口

| 项 | #147 工作前提 | 谁确认、阻塞哪一步 |
|---|---|---|
| D1 | 首版单一受信 issuer，以受信原始 sub 派生 uid。 | 开发负责人提请 owner 与身份线确认后冻结 UC03 的 wire；多 issuer 方案须同时解决地址碰撞。 |
| D2 | 用人工指南完成配置、队列、历史和回执核对后，退役每 host 隐藏用户 Agent。 | owner 与 messaging 线在 UC09/11 前确认取代旧约定和停收/回退条件。 |
| D3 | 首版显式指定一台远端接收设备；交接未知暂停跨 owner 推送。 | owner 与 messaging 线在 UC08 前确认分区时的可用性取舍。 |
| D4 | 离线端按最后验证的状态和时效限制准入。清理后重放需要可验证的撤销证明或可信快照。 | User、Org、Storage 联合确定机制、保留期和重连条件；UC13 在重放用例通过前保持未验。 |

[#142](https://github.com/Hyprial/hyprial/pull/142) 仍为 Draft。其 §8.2 将新增 user kind 放在步骤 5，排在原生凭据退役、模型连接方案重做之后。UC01/02 可先固定现状；启动 UC03 前由本线与结构、Provider 两线核实替代工作落点和排期。#84–86 已冻结，不按原案等待其合入。该约束针对代码落位，首登和设备登记在运行时均独立于模型网关。UC03/04 同时对齐 cells 和 Storage Port 的公共类型、空间和 writer 校验。[#144](https://github.com/Hyprial/hyprial/pull/144) 对齐组织准入、授权段与空间；[#70](https://github.com/Hyprial/hyprial/pull/70) 和 [#60](https://github.com/Hyprial/hyprial/pull/60) 核对方法覆盖、旧入口及生成物。按实际受影响的接口协调合入顺序。[#127](https://github.com/Hyprial/hyprial/pull/127) 承接普通 Agent 生命周期和 PAC routine。模型绑定归 core/runtime/agent，User Cell 不消费模型 Key 或原生凭据。Teleport 的 User Cell 验收只核对目标侧代表用户的设备及授权。

## 执行记录

更新日期 2026-12-03。每片开工、拆分、换基、送审、CI 终态和合并时，开发负责人同步此表和 #147 正文。每个子 PR 反链 #147；表中的证据链接应能定位固定 base/head/tree、实际文件数、焦点测试与独立评审，以及 CI 和合入 dev 的提交。状态使用「待开工」「实施中」「审核中」「阻塞」「已合入」。合入 dev 或替代实现已合入并覆盖原验收后方可记「已合入」；PR、评审、CI 和合并提交各列可填写带说明的 GitHub 链接。

| 编号 | 状态 | 实现 PR | 独立评审与本地实测 | GitHub CI | dev 合并提交 |
|---|---|---|---|---|---|
| UC01 | 待开工 | — | — | — | — |
| UC02 | 待开工 | — | — | — | — |
| UC03 | 待开工 | — | — | — | — |
| UC04 | 待开工 | — | — | — | — |
| UC05 | 待开工 | — | — | — | — |
| UC06 | 待开工 | — | — | — | — |
| UC07 | 待开工 | — | — | — | — |
| UC08 | 待开工 | — | — | — | — |
| UC09 | 待开工 | — | — | — | — |
| UC10 | 待开工 | — | — | — | — |
| UC11 | 待开工 | — | — | — | — |
| UC12 | 待开工 | — | — | — | — |
| UC13 | 待开工 | — | — | — | — |
| UC14 | 待开工 | — | — | — | — |
| UC15 | 待开工 | — | — | — | — |

## 开发、评审与最后合并

1. 每片从最新 dev 建短分支。依赖前片且需要提前审增量时，base 指向前一实现分支。前置合入后重新核对祖先或等价内容、改回 dev、复核差异及生成物。#147 独立跟随 dev，只承载蓝本和台账。此约定沿用 [GUI Orgs 的 #71](https://github.com/Hyprial/hyprial/pull/71) 的文档收口经验。
2. 每个实施 PR 在开发自测后固定 base、head、tree、实际 diff 和证据。审核负责人在独立 checkout 给出具体结论和未测范围。修正文档或代码后记录新 SHA，受影响部分重新审核；本地实测、独立审核、GitHub CI 和真实环境验收分别记账。
3. 产品/测试结构变化前先跑两项结构门。行为变更先红后绿，焦点入口见设计 §6；修改 src/hyprial 后跑全量 pytest 与 Ruff。wire 变化同步契约并跑隔离跨实现套件；请求、GUI 变化同步生成物与共享界面的浏览器旅程。测试隔离账号、home、端口和缓存。真实 issuer、双 host、两 owner 三设备逐项贴 PASS/FAIL/BLOCKED，尚未运行记 UNKNOWN。
4. 每个计划项均须能追到已入 dev 的实现。替代或拆片须列原 PR、替代 PR、覆盖的验收以及实际 merge SHA；关闭旧 PR 不抵扣缺失实现。收齐所有子 PR、决策及实测记录，开发负责人更新最终台账，将 #147 移出 Draft，按仓库的文档 PR 审查与合并流程最后合入 dev。

结构与产品验证命令沿用仓库规定：

```sh
uv run --no-project --python 3.12 python scripts/ci/check_structural_limits.py
uv run --no-project --python 3.12 python scripts/ci/check_module_boundaries.py
uv run --with libcst==1.9.0 pytest tests/
uv run ruff check .
./contract/run-all.sh --isolated-only
npm --prefix gui run client:reference:check
```
