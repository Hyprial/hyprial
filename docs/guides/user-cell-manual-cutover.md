# 旧安装转向 User Cell 的人工切换

本指南供维护既有安装的操作人逐机演练。UC09 验证可以取出旧安装的原始消息和回执、调整投递目标，并在切换失败时恢复原配置。公开的 `message.send` 和 Routine 收件入口由 UC11 同版切换。在只有 UC09 的版本，做到隔离验收即可；保留隐藏 Agent、旧 home 和原始证据，生产入口继续按当前版本工作。设计依据见 #143 的负责人意见（评论 7378962537）和实施台账 #147。

## 1. 逐机盘点与停写

每台机器各填一份。指定一名操作人和一个维护窗口。先暂停上游发送、Routine 定时触发、adapter 入口以及可能重启 daemon 的监督服务。记录最后一个已受理的操作和时间，在当前 daemon 仍可读时导出下表。队列等待期间有新增写入就重新取截止点。凭据所在的 home 归操作人私下保管；交接单只列引用和校验结果。

| 核对对象 | 切换前、切换后、回退后各记录一列 |
|---|---|
| 身份 | 版本、机器、永久绑定的 issuer、原始 sub、owner；设备 ID、deviceUid、密钥代次。换账号另建 home，同名访客单独列出。 |
| 可见性和配置 | 默认 Agent 清单、含隐藏项清单、旧用户 Agent 的成员/目标、adapter 和 route、默认目标、相关 Routine 的旧 `escalate_to`、有效服务 grantId。分别记数量与 ID。 |
| 每个在途操作 | 原 messageId、conversationId、幂等键、sender、recipient；逐项记 inbox、发送方副本、outbox 的行数和历史可见范围。按原授权主体读取并翻完各页。 |
| 每个推送目标 | 原设备、adapter/route、原生消息 ID（若有）、逐目标回执、确定送达或结果未知。列清原设备尚待核实的操作。 |
| 签收 | 操作人、截止时间、两次快照引用和摘要、实际版本、下一位经办人。无法核实的字段填 BLOCKED 并说明缺哪项证据。 |

先确认当前 shell 明确指向经核准的 home。以下变量由操作人根据盘点表填写。对每台旧机执行只读命令，保留原始 JSON。历史结果受调用者可见范围限制。

```sh
mobe version --json
mobe agent list --json
mobe agent list --include-user-agent --json
mobe agent cell show mobe-user --json
mobe adapter route list "$adapter" --json
mobe org service grants --org "$org" --json
mobe message history --conversation "$conversation_id" --limit 20 --json
```

用返回的分页游标继续查询。对公开接口未覆盖的队列和设备回执，在冷备副本上只读核对；可对照下方三份冻结样本和测试中的按 ID 查询。日志出现一次发送、队列里有一行、用户已读分别记账。确认监督服务已暂停后，执行 `mobe daemon stop --json`，用 `mobe daemon status --json` 和监督服务状态确认所有写者均已停止。若仍有人写入或原设备失联，停止切换并记录最后可验证位置。

## 2. 保留原件，在空目录试恢复

以下命令适用于有 `tar` 和 `shasum` 的 POSIX 主机。把 `legacy` 设为已停写的旧 home 绝对路径，`vault` 设为其外部、仅操作人可访问的备份目录。归档整个 home，包括隐藏文件、SQLite 伴随文件和回执。对清单中位于 home 外的状态、挂载或符号链接指向的持久数据，另做一致时间点的备份并登记。确认这些副本处于隔离网络后再打开，避免试恢复的进程连回原数据库、IM 或监督服务。

```sh
set -euC
umask 077
: "${legacy:?填写已停写的 home}" "${vault:?填写独立的私有备份目录}"
run=$(mktemp -d "$vault/uc09.XXXXXXXX")
tar -cpf - -C "$legacy" . > "$run/before.tar"
(cd "$run" && shasum -a 256 before.tar > before.sha256 && shasum -a 256 -c before.sha256)
mkdir -m 700 "$run/check"
tar -xpf "$run/before.tar" -C "$run/check"
```

比对原件和试恢复目录的路径、文件字节、权限以及链接目标。确认已保存原二进制版本，原账号绑定、设备代次、队列和回执能用盘点表中的原 ID 查回。摘要不符、目标目录已存在，或没有可信的永久账号绑定时停止。保留旧机原件，标明哪个检查失败。

## 3. 重配目标并确认唯一接收设备

1. 在隔离 home 确认新的 adapter 和 route 属于预期账号、测试目的地和当前授权范围。另选新的 route 名称；默认 route 的变化会影响同一 adapter 的其他消费者，先逐个核对。使用正常 daemon 请求重配，再读回目标和默认项：

   ```sh
   mobe adapter route list "$adapter" --json
   mobe adapter route add "$adapter" "$new_route=$approved_native" --default --json
   mobe adapter route list "$adapter" --json
   ```

2. 按永久绑定的 issuer/sub 和已登记设备代次核对 User Cell 的接收记录，记录旧设备、新设备、路由、选择代次和修订。更改 adapter 的默认 route 后仍需单独做设备交接。隔离演练复用 UC08 的设备选择与交接操作：新设备准备，旧设备停收并查清原回执，旧设备签出交接，新设备验证后接收。用两个不同 home、两个设备密钥和同一个可信账号。在部署的版本尚无公开受权选择入口时，把这一步的生产执行记为 BLOCKED；禁止手写 Cell 或数据库制造接收状态。[接收设备契约](../../contract/identity/user-cell.md)
3. 旧设备离线、有未明推送或未完成交接时，保留本地队列与原操作键，暂停跨设备推送。只能查询原操作/原收据，按逐目标结果核实；没有原生 ID 的操作继续留在清单。不以重发旧消息作探针。确认旧设备已停收且新设备已接收后，用新的合成操作检验一次选中设备的路由，读回收据、每台设备的推送次数和队列。保留停写期间的新增本机记录。生产同版启用时由 UC11 核对规范目标、Routine 与发送入口。

## 4. 按 UC01 的三类样本签收

| 原状态 | 隔离演练的判定 |
|---|---|
| 已投递 | 原消息 `8051c145-b351-52ed-9955-1aae3457504f`、会话 `conv-uc01-delivered`。本机 inbox 与发送方副本各一条，outbox 零条，历史可追到两个来源。默认可见 3 个 Agent，含隐藏项 4 个，其中一个为 `mobe-user`。一条有效 grant，原回执的 `im/golden-lark/dm` 为 sent。保留原 ID；早期改名前的原件按自己的 ID 查找。 |
| 结果未知 | 以原消息 `m-uc01-unknown` 与原键 `uc01-unknown` 读回同一回执。样本中队列表零条，隔离 gateway 收到一次尝试，缺少原生 ID，目标为 unknown。留存原回执与冷备，外部送达结论记 BLOCKED。 |
| 同名 guest | 保留原始 `guest-<8 hex>`、原可见性与空 owner/home 绑定。按昵称映射到新 uid 的请求记 BLOCKED。 |

生产每条记录填现场的实际值；样本中的 ID 和数量只用于复演。逐目标回执由操作发生时的原记录取证，旧 route 已调整或回退后仍保留原引用。[UC01 样本与历史版本](../reference/user-cell/installed-baseline.md)

## 5. 回退和重新开放

暂停两个端点的外发及所有写者。先把**切换后**的工作 home（下例的 `candidate`）和外部状态再做一份冷备，用不同名称保存；两次摘要及其副本均须留存。原快照只恢复到另一个新目录。

```sh
set -euC
umask 077
: "${run:?填写第 2 步创建的备份目录}" "${candidate:?填写已停写的工作 home}"
(cd "$run" && shasum -a 256 -c before.sha256)
tar -cpf - -C "$candidate" . > "$run/after.tar"
(cd "$run" && shasum -a 256 after.tar > after.sha256 && shasum -a 256 -c after.sha256 && shasum -a 256 -c before.sha256)
mkdir -m 700 "$run/rollback"
tar -xpf "$run/before.tar" -C "$run/rollback"
```

逐项重读旧 route、registry、有效授权、队列、历史、原回执与访客绑定。另从 after 快照列出截止后新增的本机入队、已接纳及结果未知的操作，按原 ID 核对两份清单。只恢复 before 会丢失对新增操作的认识。只要有未对账的操作、已转移的接收权或仍在运行的第二个写者，保留两个快照，维持停发并将该项记 BLOCKED。两边均核清后，由操作人记录当前唯一接收设备与可恢复的服务。恢复服务时一次只开放经核准的一套发送入口。切换后的外部副作用不能靠还原本地文件撤销。

## 复演

在源码 checkout 运行，先按仓库的开发说明准备当前版本的原生模块。下面的命令会安装锁定的测试依赖。

```sh
uv run --locked --extra test pytest -q tests/integration/upgrades/user_cell
```

该目录包含 UC01 取样、三种旧安装的冷备与回退、损坏归档及已有目录的拒绝用例，以及两个隔离进程通过 loopback Zenoh 完成的设备交接。交接用例模拟 IM 丢失回复，查回两条原收据并验证交接窗口零新增推送、接手后只有新设备推送一次。归档用例单独检验切换后的待定操作可从 after 副本找回。真实 IM、客户 home 和 UC11 公开入口不属于这次实测。


本机在 UC08 基线 `5974f89e` 上复演：上述目录 8 项通过；加上 adapter 重载、路由和 User Cell 用例共 107 项通过。损坏归档和已有恢复目录均被拒绝；两次冷备分别保留原 route 和新 route，切换后待确认的操作可从第二份冷备按原键查回。
