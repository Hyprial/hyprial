# User Cell 实施台账

工作区中运行 `gh pr view 147 --web` 可打开合并顺序、独审、CI 和内网看板。历史证据的可点击链接汇集在 #147 的评论 `7400502440`。下文保留 PR 号、评论号、Actions 运行号与提交；历史文件可用 `git show <提交>:<路径>` 读取。

[设计与首登 JSON](architecture-and-implementation.md) · WIP 文档 PR #147 · [内网实时进度](http://100.79.192.7:18828/user-cell/) · L1–L6 架构、存储图及原始证据（`24bd429e6cd2322f1d59ae9da6c7f6f9931ce89e:docs/reference/architecture-2026-12-03/README.md`）

`codex-user-cell` 负责开发并维护 #147 计划。自 UC01 起，每个后续实施 PR 由 `cc-user-cell-review` 独立审核。实施依据为 #147，#143 的文件组、旧安装盘点及上游依赖用于核对遗漏。原设计读码基线为 `7325e9a1`，分片初稿核对至 `f71dfdba`；本轮按 `dev@49964723` 核对已合入的 #135 架构边界、#97 Magpie 设计 和 #142 目标模块结构。计划复核已通过 #147（评论 `7384153119`），按 15 片的依赖顺序推进。UC01 可以开工，UC02 在 UC01 完成后继续。每片开工前重新固定实际基线。

本机 Kanban 项目 `user-cell` 记录实施项、决策及 #147 收口任务。每张卡保留前置、验收清单、产物和进度注记。内网页面每 15 秒刷新，按阶段展示在制、可领取、待前置、阻塞和合入情况。任务与阶段读取本机 Kanban，PR 的 head、base、合并提交与各项检查取自 GitHub。[打开内网进度页](http://100.79.192.7:18828/user-cell/)

## 子 PR 和验收条件

每行计划交付一个子 PR。文件数估算包含测试、契约、生成物、术语和指南。开发负责人在开 PR 和改 base 后以 `git diff --name-only BASE...HEAD` 核算。预计超过 50 个文件时，优先按可独立验收的行为再拆，并把新编号、依赖和验收归属回填本表。含有公开行为切换的片保留对应的契约与消费者；准备工作可以先行合入。

| 编号 | 交付 | 直接前置 | 文件估算 | 可观察的验收结果 |
|---|---|---|---|---|
| UC01 | 固定已有安装与请求样本 | 无 | 6–14 | 在隔离 home 记录永久绑定、含隐藏项的 registry、设备、目标、队列、conversationId、每目标回执及有效 grantId。保存已投递、推送结果未知、guest 无可信绑定三类脱敏样本，供 UC09 人工核对和隔离演练。 |
| UC02 | 拆分当前收件策略、传输和回执 | UC01 | 12–24 | 封装 adapters/user_delivery 与 messaging 的交接，同片增加相应依赖规则和领域直连传输实现的反例。本机入队、跨 owner 推送、重复操作、超时及复制中断在改动前后给出相同回执。 |
| UC03a | UC03 准备片：零成员 JSON、codec / writer 测试向量及 Storage 接口约定 | UC01 | 4 | 独立于 UC02 产品代码，使用真实 ID 派生和通用 writer 校验核对样本。UC03 接线时用同一批输入验证 user kind 往返和副本读取，UC04 验收条件提交及复制。 |
| UC03 | 增加 user kind 和受信 writer 校验 | UC03a；定稿/合入需 D1 和步骤 5 的两项实现 | 12–24 | codec 往返设计 §3 零成员 JSON；从可信 uid 复算 Cell ID，拒绝错 issuer、scope、writer、重复 ref 和私密字段。更新 kind 契约和术语，覆盖本机及副本读取入口。 |
| UC04 | 建立 owner 私有存储和待复制记录 | UC03、Storage 公共面 | 12–26 | 未加入组织的用户可使用 owner-home；同 owner 多空间读并集、写最小 space id，只读不建空间。并发初次写、写后崩溃、复制失败再恢复，均重获同一 Cell；本人空间的 writer 与 ACL 得到验证。本地已提交与远端已复制分别可查。 |
| UC05 | 接通首登、重登、登出恢复 | UC04 | 16–32 | daemon 只取已提交的 issuer/sub 和当前代次；两种 until 都能恢复。无组织、无 Agent、未安装 Magpie 且设备未就绪时仍有零成员 Cell，改名重登保持 ID，退出后旧操作失效，换账号沿用 home 冲突语义。identity.whoami 继续仅经 IPC 查询调用会话。 |
| UC06 | 登记设备与公开密钥，按设备合并 | UC04、UC05 | 18–36 | 两台设备并发登记后均保留；同代撤销优先，同代不同 key 暂停使用；旧代次重放无效。逐次核验签名用途；私钥留本机，设备成员资格与组织准入分别验证。 |
| UC07 | 在 Messaging 内部按稳定 uid 解析并接入 durable inbox | UC02、UC05 | 14–28 | messaging 持有队列、历史与回执；改名保持同一对话。daemon 根据用户选择从可信目录解析 uid，guest 或重名项保持未解析。本片验证内部 uid 路径，公共收件入口在 UC11 切换并拒绝旧 wire。本机收件不依赖可用推送目标。 |
| UC08 | 跨 host 接收设备与推送交接 | UC06、UC07、D3 | 16–32 | 显式选一台有目标的设备；旧机停收并结清或交接后启用新机。故障注入与真实双 host 分别验证推送后丢回执只查询原操作、不会二次推送；交接未明时本机仍能入队。 |
| UC09 | 旧安装人工切换指南与隔离演练 | UC06、UC07、UC08、D2 | 6–14 | 用受支持操作演练备份、停写、重新配置目标、核对历史与未结回执、确认唯一接收设备和回退。对照 UC01 的 ID、数量和可见性；无法核实的条目留存原备份并标 BLOCKED。交付命令、核对表和演练证据，不编写迁移代码或旧版兼容路径。 |
| UC10 | 准备 Routine 的 uid 通知目标 | UC07、UC09 | 8–20 | 测试从可信 uid 生成规范目标，缺少可信绑定时拒绝生成。生产 Routine 沿用既有目标。在 UC10 单独合入的版本以隔离 daemon 触发升级，验证正确用户收到通知并可查回执。切换前按 UC09 核对旧 escalate_to 和在途回执。 |
| UC11 | 同版切换 Routine 发送与 uid 收件，停止隐式创建 | UC09、UC10、D2、Daemon Request 契约对齐 | 26–46 | 同版启用 UC10 的 PAC 目标和 UC07 的 Messaging 收件入口。一次真实 Routine 升级送达正确 uid，可查回执，旧 wire 被拒，同一操作重试只投一次并返回原回执。切换 restore、旧用户 Agent 的配置与读取入口（含 ps.userAgent、includeUserAgent），同步 MethodSpec、OpenAPI、IPC、CLI、共享 GUI 与 Contract Mock。清洁 home 首登、重启、给自己发消息后，含隐藏项的 registry 零新增 Agent，零默认 routine/PAC 图。 |
| UC12 | 授权方策略、组织段与执行端 | UC06、Org 段与 writer 公共面 | 18–36 | 两 owner 三设备验证受保护段、组织加入/退出、指定接收设备及密文、@members 禁带凭据。同组合续订保留 grantId，撤销后重签获新 ID。暴露端重算准入，接收端仅按来源移除。模型网关分支只交接有效 grant、来源与撤销/到期事实。Provider 线负责两端 Magpie 的 Key 签发、登记与撤下；User Cell 不存模型 Key。 |
| UC13 | 过期、离线撤销与旧快照重放 | UC12、D4 | 10–24 | 区分重联网、收到有效撤销、实际撤下权限三个时点；覆盖乱序、过期、断网后陈旧状态企图扩大准入、七天清理后的旧快照。按 D4 选定证据验证重放不能复活权限。 |
| UC14 | 跨 owner 的参与者空间与 ACL | UC04、UC07、Org/Storage/Messaging 对齐 | 14–30 | messaging 按去重排序的参与者选择 chat space；同集合的不同会话有各自文档。加入第二人保持原私有空间 ACL，验证同组织第三人不可读，并发建立/恢复与退组不丢历史。 |
| UC15 | 删除旧写入路径，实机验收及收口 | UC10、UC11、UC13、UC14 | 14–34 | 清点旧地址生成点、隐藏 agent 特例、旧写入口及调用方；全量复验各片已生效的 AST 规则与反例、Daemon Request 的 M8/A8 公开面及 CLI/GUI 请求和呈现边界。复演无 Agent 首登、旧安装切换、双机收件和三设备撤销。核对术语、指南、适用 skill 和最终 merge SHA。 |

## 12 月 4 日的 dev 合入窗口

按 Allen 在 UC01 #156（评论 `7385837089`） 和 UC02 #157（评论 `7385838420`） 的通知，#155 合入后安排产品改名，最晚北京时间 12 月 4 日 03:00 冻结 dev 合入。以 #152 的实际合入 SHA 为准。跨过窗口的分支先用已合入版本的 `scripts/rename/` 对本分支执行幂等改名，再合并改名后的 dev，核对新 base/head 的增量差异、独审及 CI。已待合并的卡需要改 head 时重新占用在制名额。负责人统一处理合并。

改名后模块迁移顺序为 0 → 6 → 7 → 1–5 → 8–9。cells/user/org 在步骤 5 迁入 `core/domain/cells`；在途分支按对应 AST manifest 重放。步骤 7 后主线计划在 `core/runtime/agent`、`core/edge/adapters/provider` 实现模型绑定。按 #154 的协调留言（评论 `7385839374`） 对照 #97/#135，并继续为 UC03 收集实际实现证据。

## UC03 合入证据

可以先准备零成员 JSON、codec 测试向量、writer 拒绝样本和 Storage Port 接口约定。按 #142 §8.2 步骤 5（`4996472318ea17210040022247edb9c9e76e0220:docs/design/module-structure-target-2026-12-03.md#L199-L214`），新增 user kind 的产品改动须等下表两项实现进入 dev。由 jjkysy 在 UC03 登记各自的实现 PR、dev 合并 SHA 和可复验的路径或测试，再更新状态。

| 代码前置 | 实现落点与核对方法 | dev@49964723 的合入证据 |
|---|---|---|
| 原生凭据退役 | 按 #97 核对旧 `identity/impl/agents/home/native_imports` 的运行时读取、按 Agent 保存登录材料的入口和相关启动测试；Provider 登录由 Magpie 适配器接管。 | 待补实现 PR / 合并 SHA。该版仍发布 `agent.provider.login`。目录搬迁后的 [原生凭据启动入口](../../../src/mobe/core/runtime/agent/home/native_imports/launch.py) 在 `47797646` 仍可核对。 |
| 模型连接按新方向完成或重做 | 按 #97 §1 第 15 项和 #71 的处置表对照 #84–86 的替代实现。核对绑定只引用目标模型配置、模型 Key 由 Magpie 管理，以及旧连接写入口的退役证据。绑定与 Provider 适配器的目录搬迁另按步骤 7 排期。 | 待补替代 PR / 合并 SHA。该版仍发布 `agent.secret.provider-configure`，#84、#85、#86 保持冻结。 |

以上现状见该版公开方法（`4996472318ea17210040022247edb9c9e76e0220:contract/daemon-request/openapi.json`）和 #97 已合入的设计（`8467a31e8cfbc9b28f02d66e5b60aac92019e2cb`）。上述顺序约束产品代码合入。UC05 的运行验收仍包括未安装 Magpie 的首登。

## 待裁定与跨线接口

| 项 | #147 工作前提 | 谁确认、阻塞哪一步 |
|---|---|---|
| D1 | 首版单一受信 issuer，以受信原始 sub 派生 uid。 | jjkysy 与身份接口负责人定案后冻结 UC03 的 wire；多 issuer 方案须同时解决地址碰撞。 |
| D2 | 用人工指南完成配置、队列、历史和回执核对后，退役每 host 隐藏用户 Agent。 | jjkysy 与 Messaging 接口负责人在 UC09/11 前定案，记录取代旧约定和停收/回退条件。 |
| D3 | 首版显式指定一台远端接收设备；交接未知暂停跨 owner 推送。 | 2026-12-05 jjkysy 确认沿用既有 PR 决议。交接未确认或旧机仍有未知回执时，本机继续入队，暂停跨设备推送。重试只查询原操作；旧机停收并结清或完成交接后，按期望修订启用新机。[#143 负责人意见](https://github.com/Hyprial/mobe/pull/143#issuecomment-7378962537) · [#147 投递设计](architecture-and-implementation.md) |
| D4 | 离线端按最后验证的状态和时效限制准入。清理后重放需要可验证的撤销证明或可信快照。 | User、Org、Storage 共同确定机制、保留期和重连条件，并在 UC13 共同验收清理后重放旧快照的结果。 |

按 Allen 的交接 #147（评论 `7380078055`），D1–D3 由 jjkysy 与上述接口负责人定案。已合入的 #142 确定包名 `core`、user kind 薄声明、Engine 承载和 M1–M8。按 #145 的 AST 搬迁设计 拆分机械搬迁和行为变更。UC03/04 同时对齐 cells 和 Storage Port 的公共类型、空间和 writer 校验。#144 对齐组织准入、授权段与空间；#70 和 #60 核对方法覆盖、旧入口及生成物。按实际受影响的接口协调合入顺序。#127 承接普通 Agent 生命周期和 PAC routine。模型绑定归 core/runtime/agent，User Cell 不消费模型 Key 或原生凭据。Teleport 的 User Cell 验收只核对目标侧代表用户的设备及授权。

## 执行记录

实施进度统一写入本机 Kanban 的 `user-cell` 项目，按 UC 编号查找实施卡，按 D 编号查找决策卡。新增或拆分任务时先建卡并登记依赖，再同步本计划的范围与验收归属。#147 的 PLAN 卡记录计划通过、进度页发布与最终合入。

开工时用 `kanban claim` 领卡，获得实现 PR 后用 `kanban edit --artifact` 登记链接。用 `kanban check` 更新验收清单，用 `kanban note` 记固定 base/head/tree、实际文件数、测试、独立审核和 CI 的结论、链接与未测范围。等待上游时在卡内说明原因，确需暂停用 `park`，恢复用 `unpark`。实现或等价替代进入 dev 后登记合并 SHA、勾完验收并用 `archive` 归档。开发负责人将关键决策、合入证据及最终汇总回填 #147。每个子 PR 反链 #147。

在实施卡用 `--artifact` 关联 GitHub PR。记录评审注记时写 `本机复核 PASS <完整 head SHA> <证据>` 或 `cc-user-cell-review PASS <完整 head SHA> <证据>`，结论也可以是 FAIL 或 BLOCKED。网页按当前 40 位 head 匹配，换提交后显示待重审。云上检查完成后登记 `CI PASS <完整 head SHA> <运行链接>` 和「待合并」交接。每次 CI 采集标记时间；跳过、失败和缺失检查分别展示。

UC06 提供设备登记记录的验签与合并。新登记、换钥或撤销的权限归 User Cell 的 owner。接入真实 writer 时，daemon 核对已认证 owner 与 home 绑定，User Cell 核对目标设备及操作权限，副本读取核对 owner-home ACL 与实际 writer。UC11 启用公共路径前，从正常入口覆盖其他设备持有效签名仍被拒绝代为换钥和撤销的场景。

### 目录搬迁后的复验（当前批次）

12 月 5 日负责人确认本批按固定提交独审、本机焦点和云端基线对照交接。UC04、UC05 云端新增失败均为 0，额外的 macOS 全量已按要求停止。跨线依赖记录在设计台账，由合并方统筹。最多同时监控两张实施卡，最多三张已交接 PR 等待合并。UC03a 已合并，余下顺序为 #162 → #221 → #227。[内网看板](http://100.79.192.7:18828/user-cell/)

Allen 在 #147（评论 `7400586808`）确认 #163 已合入。#167 调整了 `core/app`，#169 修复部分源码路径测试。本批自 `dev@4779764642ccbb744789298ce808002ca7a9649f` 起，依次复验 #156、#157、#160、#162。负责人随后恢复 UC04、UC05。UC03a 是 #160 的样本与存储约定，#162 的产品测试继续使用这批样本。投递策略和持久消息按 #142 归属 messaging，具体传输归 edge；新增 user kind 归 `core/domain/cells`。#165 的模型端口与 Magpie 启动实现已进入 dev@3954e5c1；Provider 登录与旧原生凭据退役的证据分别核对。

每个实施 PR 记录独立审核的 head、GitHub 实际测试的 base、Actions 运行和 CI 原始结论。对红项比较测试分片的 JUnit 完整用例名（含参数）和 failure/error，核对两个运行的用例范围。静态、打包和 Windows 检查分别核对失败步骤。只在本分支失败的项目需用相同命令对照复测。已证明仅继承基线失败时，在 Kanban 登记 `基线对照 PASS <head> <该次 gate 运行链接> <对比证据链接>`，交接状态为「待合并（基线同红）」。下节绿色记录对应改名后的历史提交。

| 切片 | 目录搬迁后的固定提交及证据 |
|---|---|
| UC01 #156 | 已合入 dev，合并提交 `0da33fd83ec02a9766b1b1292cd4896c8710365e`，2026-12-04 08:53 UTC。独审过的实施提交 `12245bcf` 有 7 个测试及文档文件，284 项通过；维护者在合入前同步 dev 的最终 PR head 为 `d4c5f640`。其 gate 原始结论为 FAILURE。[Allen 确认](https://github.com/Hyprial/mobe/pull/156#issuecomment-7406559717) · [最终 CI](https://github.com/Hyprial/mobe/actions/runs/47290622268) |
| UC02 #157 | **已合入 dev**，Allen 于 2026-12-04 09:28 UTC 合并，合并提交 `594e05fecd310596986f76537985c180b155c134`。[合并确认](https://github.com/Hyprial/mobe/pull/157#issuecomment-7407402303) 合入的 head 为 `5fcbc997`，实际 CI 基线 `f54e122a`。48 个文件变更前后的 blob 与上一轮独审逐一一致，独审和本机复核通过。云端 33,245 → 33,257 项，两边同样 76 红；新增 12 项全部通过，新增失败与缺少基线用例均为 0。13 个 CLI 启动场景及定时器用例通过，静态门同样 56 条过期记录。[合并交接](https://github.com/Hyprial/mobe/pull/157#issuecomment-7407383398) · [固定提交独审](https://github.com/Hyprial/mobe/pull/157#issuecomment-7407048966) |
| UC03a #160 | Allen 已于 12 月 4 日 10:24 UTC 合入 `dev@e093cb5e`。最终 head `8872282a` 的 4 个变更文件与已独审的 `01e7f9c6` 逐字一致，新 head 本机焦点 58 项通过。首轮多出的 2 个失败在同提交云端第 3 片复跑通过，最终基线及候选同为 78 红，新增 12 项全部通过。原图 11:36 UTC 超时，独立审核人于 13:02 UTC 对最终 head 补报 PASS，58 项通过，4 个文件的 blob 与上轮完全一致。[固定提交独审](https://github.com/Hyprial/mobe/pull/160#issuecomment-7412290103)。[合并确认](https://github.com/Hyprial/mobe/pull/160#issuecomment-7408692273) · [CI 对照](https://github.com/Hyprial/mobe/pull/160#issuecomment-7408656172) |
| UC03 #162 | 已于 12 月 4 日 17:35 UTC 合入 dev，合并提交 [`c2af5a98`](https://github.com/Hyprial/mobe/commit/c2af5a98a226529bdfafb184cce8ca4c98dc31ea)。固定 `f1750bc9` 独审通过。云端实际基线 `3954e5c1`，33,230 → 33,273 项，115 → 114 红，新增红项 0。原第 3 片 OrgFS 用例在原提交云端复跑通过，两树本机分别通过 12 个独立进程和 64 次用例复跑。静态步骤及 56 条过期记录一致。最终 head 本机实跑全量 33,065 项通过；145 个红项在两棵树复跑后同样剩 139 个。确认本 PR 新增测试失败为 0，已交接。[合并交接](https://github.com/Hyprial/mobe/pull/162#issuecomment-7406858122) |
| UC04 #221 | 已于 12 月 5 日 08:55 UTC 合入 dev，合并提交 [`889f7556`](https://github.com/Hyprial/mobe/commit/889f75564dfb2cb0c3b11cc644382a7b9252539b)。`6817822b` 独审 PASS。开发机焦点 535 通过、2 项基线同红，独审 ACL 与回执 26 通过。基线 33,654 项，候选 33,691 项，四分片第 3 片在同一提交复跑后 6 → 6 红，38 个新增或改名用例全过。新架构下的常驻清单与导入诊断已逐项对照。已交接合并。额外 macOS 全量按负责人决定停止，已记录 23,548 / 33,689 项。工作进程池排空超时已在基线和候选复现。 [交接留言](https://github.com/Hyprial/mobe/pull/221#issuecomment-7416840150) |
| UC05 #227 | 已于 12 月 5 日 12:12 UTC 合入 dev，合并提交 [`f42835fa`](https://github.com/Hyprial/mobe/commit/f42835fa1f9aee5e29944de187bf2c70f377adaa)。`d21f6dcc` 独审 PASS。开发机焦点 815 通过、1 跳过、7 项基线同红。云端 33,654 → 33,703 项，6 → 6 红，50 个新增或改名用例全过。首轮新增的 5 项已修复。已交接合并。额外 macOS 全量按负责人决定停止，已记录 23,110 / 33,701 项。两项计时敏感用例均已在基线和候选复现。 [交接留言](https://github.com/Hyprial/mobe/pull/227#issuecomment-7416841411) |
| UC06 #256 | 已交接。`80cf1237` 相对 `dev@727acb21` 改动 5 文件，保留 #275 与 UC06 两条模块登记。本机 133 项通过，独审设备与边界 88 对 78、模块登记各 696 项通过。云端四个分片的 JUnit 共 33,963 项，失败与错误均为 0。架构检查已接受设备持有证明与 owner 授权的职责说明。与 #291 按任一顺序试合到 `dev@455afb85` 均得到 `c6da62b4`。[交接留言](https://github.com/Hyprial/mobe/pull/256#issuecomment-7441305751) · [GitHub gate](https://github.com/Hyprial/mobe/actions/runs/47539669634) |
| UC07 #291 | `aeb1a55a` 通过 [cc-user-cell-review 独审](https://github.com/Hyprial/mobe/pull/291#issuecomment-7440450029) 与 [GitHub gate](https://github.com/Hyprial/mobe/actions/runs/47535598080/attempts/2)。原 6 项 IPC 回归已修复；第 4 分片首轮 outbox 超时，同一提交本机连续三次通过、云端重跑通过。可独立合入 dev。[Ready to merge 留言](https://github.com/Hyprial/mobe/pull/291#issuecomment-7440871022)。 |
| UC08 #293 | [实施 PR](https://github.com/Hyprial/mobe/pull/293) 叠在 #256 上，base `80cf1237`、head `5974f89e`，21 文件。独审通过，本机 393 项、与 UC07 组合 21 项通过。物理双机经真实 Zenoh 查回两条原回执，隔离 IM 适配器计数为旧机 2 次、新机 1 次。外部效果写入后强杀进程，重启仍只查询原操作。云端首轮唯一失败的 OrgFS 建空间用例在基线与候选本机均连续三次通过，原提交云端复跑通过。最终 JUnit 33,975 项，失败 0、错误 0、跳过 74。UC06 合入后将本 PR 转向 dev。三项组合树与 `dev@395756ef` 试合无冲突。[交接留言](https://github.com/Hyprial/mobe/pull/293#issuecomment-7441586564) · [四分片及总检查](https://github.com/Hyprial/mobe/actions/runs/47539861355/attempts/2)。 |


### 产品改名后的复验

#152 已于 12 月 4 日 09:54 +08 合入 `dev@084303fc`。按分支迁移留言 #162（评论 `7398018573`），使用合入版 `scripts/rename` 在各分支重测私有清单、执行改名，再合并改名后的 dev。冲突以 dev 为准，按原切片逐文件核对功能差异、重新校验生成物。每张卡在新 head 独审、分支 CI 及提交总判定均绿后再次交接。本次已推进至 UC06，UC04–UC06 均已完成交接，合并顺序由 Allen 统筹。

| 顺序 | 改名后的 PR 状态 |
|---|---|
| UC01 #156 | `5dae2a7d`，7 文件。独审 284 项通过（评论 `7398914833`）。Lark 失败分片在同一提交复跑后，PR 12/12、提交 SUCCESS。待合并（评论 `7399307892`）。 |
| UC02 #157 | `ddd310d9`，增量 43 文件，对 dev 共 49 文件。独审 355 + 30 项（评论 `7399213574`）。PR 12/12、提交 SUCCESS（运行 `47252430317`）。macOS 全量有 23 个不同的异常节点，逐项串行复跑与 UC01 基线相同。待合并（评论 `7400237202`）。 |
| UC03a #160 | `d15c6fc6`，4 文件。独审 58 项通过（评论 `7399519900`）。运行 `47254991314` 第二次通过，PR 12/12、提交 SUCCESS。待合并。 |
| UC03 #162 | `ae1b4a57`，增量 16 文件，对 dev 共 20 文件。独审复跑 710 + 674 项，实际 codec/reader 17/17（评论 `7400325304`）。PR 12/12、提交 SUCCESS（运行 `47259248817`）。本机全量另行对照，实际合入前补 D1 与步骤 5 两项证据。 |

### 改名前的实施记录

| 实施交接 | 固定提交与证据 | 当时状态 |
|---|---|---|
| UC01 · #156 | `70f985c5`，独审 PASS #156（评论 `7385493968`），CI 第二次 gate（运行 `47153469132`，第 2 次） | 本 PR 的 12 项通过；同一 head 上此前失败的另一运行第 3 次通过（运行 `47156929116`，第 3 次），GitHub 提交总判定为 SUCCESS（26 项上下文），已恢复待合并。 |
| UC02 · #157 | `05af6614`，独审 PASS #157（评论 `7387082197`），CI（运行 `47164761964`），macOS 对照复测 #157（评论 `7387070575`） | 已转正式，当前提交 12/12 通过，待合并。 |
| UC03a · #160 | `3ce2f4f0`，独立基线 `dev@2b9cbf47`，4 文件，58 项本地测试通过。17 组数据及端口约定（`3ce2f4f06ad74c471588daa1a0b3ca5d5f5536ce:docs/design/user-cell/storage-and-codec-vectors.md`） | 独审 PASS #160（评论 `7387323719`），CI 12/12 通过（运行 `47167565745`），待合并。 |
| UC03 · #162 | 基于 #160 的 `3ce2f4f0`，head `af2bdb4d`，增量 15 文件。补上从永久绑定核对 issuer、sub 和 writer 的正常组装入口；5 个回归样本由红转绿，Cell、组装与账号绑定测试 710 项通过，已就新提交送独审。 | WIP 开发与验证按单一受信 issuer 的假设推进。定稿需 D1，合入还需步骤 5 两项前置进入 dev。 |

合入顺序为 #156 → #157 → #160 → UC03 产品片。UC03a 拆自原计划允许先行的准备工作。对 `dev@2b9cbf47` 再核对，原生登录、旧模型配置方法和原生凭据启动路径仍在。D1 及步骤 5 的两项实现证据待齐。三张卡的交接记录 #147（评论 `7387749440`）。实际合入后补记 merge SHA。

## 开发、评审与最后合并

1. 按依赖顺序领卡，每张卡开 Draft/WIP PR。每条线最多同时推进两张实施卡。前片独审通过、去掉 WIP 等 CI 时可以开下一片。如果两片都还占用名额，先处理已有的 CI、独审或返工。开发、独审、CI 和返工均占一个名额，同一 head 的独审、本 PR 检查及 GitHub 提交总判定（statusCheckRollup）均通过并登记「待合并」后释放名额。负责人统一处理合并，实际合入 dev 后归档。CI 失败且需要改代码时，对新 head 重新独审并核实 CI。每个 PR 列出直接前置、增量评审 base、head 和合并顺序。实现 PR 以 dev 为合并目标以触发 GitHub gate、pr-hygiene 与 Windows 工作流。需要前片代码时固定前片已独审的 head；前片返工或合入后按需更新后片，复核差异、评审和 CI。#147 在所有相关实施 PR 之后合入。
2. 每个实施 PR 在开发自测后固定 base、head、tree、实际 diff 和证据。审核负责人在独立 checkout 给出具体结论和未测范围。修正文档或代码后记录新 SHA，受影响部分重新审核；本地实测、独立审核、GitHub CI 和真实环境验收分别记账。
3. 每次搬动领域代码，同一子 PR 将对应的 M1–M7 依赖规则加入边界检查器，提交会触发该规则的反例，并验证合法调用通过。首次及后续改变 Daemon Request 公开面时，同片按 M8/A8 检查 MethodSpec、生成契约、错误和示例。检查覆盖原生路径、凭据位置、启动环境变量、内部执行类型，以及以具体 Harness 或 Provider 命名的错误码；复用 #146 的契约门，补齐本片新暴露面的反例。UC15 重跑各片规则和全量契约。
4. 产品/测试结构变化前先跑两项结构门。行为变更先红后绿，焦点入口见设计 §6；修改 src/mobe 后跑全量 pytest 与 Ruff。wire 变化同步契约并跑隔离跨实现套件；请求、GUI 变化同步生成物与共享界面的浏览器旅程。测试隔离账号、home、端口和缓存。真实 issuer、双 host、两 owner 三设备逐项贴 PASS/FAIL/BLOCKED，尚未运行记 UNKNOWN。
5. 每个计划项均须能追到已入 dev 的实现。替代或拆片须列原 PR、替代 PR、覆盖的验收以及实际 merge SHA；关闭旧 PR 不抵扣缺失实现。收齐所有子 PR、决策及实测记录，开发负责人更新最终台账，将 #147 移出 Draft，按仓库的文档 PR 审查与合并流程最后合入 dev。

结构与产品验证命令沿用仓库规定：

```sh
uv run --no-project --python 3.12 python scripts/ci/check_structural_limits.py
uv run --no-project --python 3.12 python scripts/ci/check_module_boundaries.py
uv run --with libcst==1.9.0 pytest tests/
uv run ruff check .
./contract/run-all.sh --isolated-only
npm --prefix gui run client:reference:check
```
