# UC01 · 旧安装的核对基线

基线为 `dev@4996472318ea17210040022247edb9c9e76e0220`。[User Cell 实施计划](https://github.com/Hyprial/mobe/pull/147)

UC09 人工演练需要分别核对已投递、本机或远端无法确认推送结果、以及没有可信账号绑定的访客。每条样本保留核对所需的身份或消息引用。队列记录、外部推送结果和用户已读是三种独立观察。未确认的外部副作用应保留原操作的回执，供操作人核查。

测试只使用 pytest 创建的临时 home 和隔离传输。快照只保留允许公开的字段，设备密钥、访问令牌和凭据不属于盘点清单。

| 情形 | 盘点时可核对的事实 |
|---|---|
| [已投递](../../../tests/fixtures/user_cell/uc01/delivered.json) | 核对账号绑定与设备代次、含隐藏项的 registry、有效 grantId，再按消息 ID 核对 inbox、发送方副本和 conversationId。该版本的已接纳回执可以同时出现 `queued:false` 和持久队列记录。 |
| [推送结果未知](../../../tests/fixtures/user_cell/uc01/unknown.json) | 跨 owner 接收机上的单个推送目标为 unknown。按原消息 ID 或幂等键重开持久回执都能查到原结果；同一请求重放仍只尝试一次外发。 |
| [访客](../../../tests/fixtures/user_cell/uc01/guest.json) | 本地访客与已知 owner 同名。重开用户目录后，访客仍只有独立的随机键，owner 与永久绑定均为空。样本将易变的八位十六进制后缀记为占位符。 |

复演命令为 `uv run pytest -q tests/integration/upgrades/user_cell`。测试通过现行 daemon 的发送、队列和历史记录路径取样，推送端使用仓内的隔离 gateway。账号、设备和授权用合成的既有记录初始化，另外写入一条已撤销授权来核对有效集合。真实用户 home、真实远端设备和真实 IM 网络留待后续对应切片验收。
