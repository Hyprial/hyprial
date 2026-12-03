# Routine 解耦实施台账

[设计与现场记录](../agent-lifecycle-routine-decoupling-wip-2026-11-30.md) · [计划 PR #127](https://github.com/Hyprial/mobe/pull/127) · [看板页面源文件](progress.html)

Git 保存范围、可复验的验收条件和最终合并证据。本机 Kanban 项目 `routine-detach` 保存卡片状态、直接前置 UUID、阻塞原因和过程证据。内网页面每 15 秒读取该项目。初始计划基线为 `dev@4996472318ea17210040022247edb9c9e76e0220`。

## 实施顺序

| 卡片 | 直接前置 | 交付 | 验收 |
| --- | --- | --- | --- |
| PLAN 计划独立审核 | 无 | 固定 #127 的设计、分片验收、UC 接口和 Kanban。 | 同一提交取得 cc-routine-detach-review 的计划通过记录；#127 继续 Draft。 |
| RD01 隔离环境记录创建与修复基线 | PLAN | 在临时 home 经 daemon 入口串起普通新建、同名复用、已有 home 修复及默认 routine 现状，补充现有断言的空白。 | 提交脱敏可复跑的样本或测试，区分创建、启动和 routine 注册失败；Cell、identity 与 home 回执均可从公开投影或权威读回。 |
| RD02 普通 agent 创建与默认 routine 解耦 | RD01 | IPC create 显式触发 Cell 登记；普通 managed 新建/复用从 daemon 内部准备 home，去掉默认调度与其回滚。 | routine 服务可用、不可用及重启后均无隐式注册；有 home 后报告新建成功；旧身份修复失败可重试；external、启动期注册、persona route 和旧已接纳操作均有回归。 |
| RD03 允许最后一条 routine 被移除 | RD02 | 同步协调器和直接移除路径、保留持久化预留及所有权围栏，校对列表契约和操作指南。 | 零条 routine 的 agent 可列出、启动和收发；删除最后一条不伤及借用的 agent；并发删除、重试和显式业务 routine 通过焦点测试。 |
| RD04 暂停调度并允许在途任务交付 | RD03 | 分离停派与图的终态，暂停后停发新任务，已有工作保留到完成或原截止。 | 暂停前后到达的结果都能按原请求结算一次；暂停、重启和恢复不重复派单，不会因暂停取消图或持续高频轮询。 |
| RD05 超时回收与有界状态复查 | RD04 | 修复 stale cycle、非终态状态复查与 effect 遗失重复告警，使用 PAC 权威结果和原 deadline。 | running 有界退避；过期、离线/会话取代、迟到结果和重启幂等；告警和超时升级各一次；不越权取消其他创建者的图。 |
| RD06 迁出 home 准备与运行上下文的公开调用者 | RD05 | 清点交互 CLI、旧 PTY、旧 home 修复与 #60/#70 的调用面，在 daemon 内承接其职责。 | 正常新建、已有 agent、旧 home、交互和 headless 启动均可通过受支持入口工作，保持启动租约与身份代次检查。 |
| RD07 退役公开的内部 home 方法 | RD06 | 最后一位调用者迁出后移除 agent.ensure-home 和 agent.runtime-context 的外部路由、目录与泄漏实现细节的示例。 | 受支持调用可用；旧公开方法不可用；IPC/HTTP/CLI、契约及生成物一致；A8 门和启动回归通过。 |
| RD08 存量默认任务盘点与收口演练 | RD07 | 用隔离副本演练识别、备份、停用和恢复旧模板，核对用户改写的同名任务、在途图和遗留 cycle。 | 重复盘点/执行幂等，用户改写项保留，无法确认的项报告；隔离 daemon 串通创建、home、Cell、消息及业务 routine。 |
| CLOSE 汇总证据并收口 #127 | RD08 | 核对每片 dev 合并 SHA、替代关系、独立审核与 CI，复验最终范围，最后提交文档终审并移出 Draft。 | 所有切片均有 dev 落点及验收，计划末版完成独立审核、CI；记录 #127 合并 SHA。 |

## 评审和合入

1. #127 是文档 PR，指向 dev。计划通过独立审核后保持 Draft。RD01 从最新 dev 开短分支。每次只推进一片，前片合入 dev 并记录 merge SHA 后才开始下一片。每个子 PR 的正文反链 #127。
2. `codex-routine-detach` 开发、自测，固定 base/head/tree、文件差异和证据。行为变更附具名测试的红、绿结果。现状样本用基线读数和来源说明。预估超过约 50 个文件时先复核范围，按能独立合入的行为重新分片，含测试与生成物。
3. `cc-routine-detach-review` 在独立检出审核固定提交，出具通过或退回意见。开发者逐项修改，提交变更后重新送审。实施 PR 审核通过才移出 Draft。
4. 移出 Draft 后运行并核对 CI。当前 gate 监听 opened、synchronize、reopened，ready 本身不会触发。若该 head 的检查已提前结束，重新运行对应 gate；尚在运行则等待。修复 CI 时恢复 Draft，使用新提交重走独审与 CI，记录最后一次检查的 SHA、结果和链接。
5. CI 通过后等待仓库授权方合并。卡片附 PR、merge SHA、独立审核结论、本地验证、CI 和未测范围。全部切片均合入 dev 或有等效落点经独审确认后，回填本文件的最终证据，再对 #127 最终提交独审、移出 Draft、跑 CI、等待合并。

## 验证入口和交接

- RD01/RD02 从 `tests/identity/agents/registry/entity/test_routines.py`、`tests/daemon/application/routines/test_default_routine_template.py`、`tests/daemon/attach/` 和 `tests/identity/agents/home/roots/` 开始。RD01 记录现状，RD02 在引入新行为时更新对应断言。区分 routine 服务缺席、明确拒绝及接纳后超时。验收旧补偿回放不会删除其他代次。
- RD03 覆盖 daemon 协调器与直接 registry 两条路径，并验证 `agent.list` 的字段兼容性。RD04/RD05 从 `tests/biz/routines/actors/inflight/` 的真实 store 与可控制时钟开始，增加暂停前已派发的完成、重复状态、失联、超时和重启场景。PAC 的创建者与 terminal proof 决定谁能结算哪张图。
- RD06/RD07 开始前复查 [P02](https://github.com/Hyprial/mobe/pull/60)、[收敛设计](https://github.com/Hyprial/mobe/pull/70) 及调用矩阵。先验证真实受支持入口替代旧调用，再从公开面撤方法。对外返回值只表达产品状态和必要回执，执行环境、凭据位置和启动租约的内部交接留在 daemon。
- 触及普通 agent 的隐式通知生产者前与 [User Cell](https://github.com/Hyprial/mobe/pull/147#issuecomment-7384153119) 核对。保留显式业务 routine 的既有升级目标和收件回执。稳定 uid 的生产切换归 UC11，与 Messaging 接收方同片启用。
- 聚焦测试使用隔离目录。产品改动按 AGENTS.md 运行结构门、模块门、焦点测试、全套 pytest 和 Ruff。契约变更同步 OpenAPI、GUI 生成物、契约测试及相关 skill。RD08 在隔离 daemon 完成端到端验证。将真实执行的 PASS/FAIL/BLOCKED 与未覆盖的 UNKNOWN 分开记录。

## 合并证据

实施卡归档时在这里补入子 PR、通过独审的提交、合并进 dev 的提交及验证链接。当前为计划评审阶段。
