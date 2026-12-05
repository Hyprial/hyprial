# UC01 · 旧安装的核对基线

原始安装盘点固定在 `70f985c515e0554525e3b0270b9e13d2ce07c4bd`。查阅当时的原文可用 `git show 70f985c5:docs/notes/user-cell-uc01/README.md`。本页按 #147 在改名后 `dev@084303fc` 上复演同一批样本。

UC09 人工演练需要分别核对已投递、本机或远端无法确认推送结果、以及没有可信账号绑定的访客。每条样本保留核对所需的身份或消息引用。队列记录、外部推送结果和用户已读是三种独立观察。未确认的外部副作用应保留原操作的回执，供操作人核查。

测试只使用 pytest 创建的临时 home 和隔离传输。快照只保留允许公开的字段，设备密钥、访问令牌和凭据不属于盘点清单。

| 情形 | 盘点时可核对的事实 |
|---|---|
| [已投递](../../../tests/fixtures/user_cell/uc01/delivered.json) | 核对账号绑定与设备代次、含隐藏项的 registry、有效 grantId，再按消息 ID 核对 inbox、发送方副本和 conversationId。该版本的已接纳回执可以同时出现 `queued:false` 和持久队列记录。 |
| [推送结果未知](../../../tests/fixtures/user_cell/uc01/unknown.json) | 跨 owner 接收机上的单个推送目标为 unknown。按原消息 ID 或幂等键重开持久回执都能查到原结果；同一请求重放仍只尝试一次外发。 |
| [访客](../../../tests/fixtures/user_cell/uc01/guest.json) | 本地访客与已知 owner 同名。重开用户目录后，访客仍只有独立的随机键，owner 与永久绑定均为空。样本将易变的八位十六进制后缀记为占位符。 |

复演命令为 `uv run pytest -q tests/integration/upgrades/user_cell`。测试通过现行 daemon 的发送、队列和历史记录路径取样，推送端使用仓内的隔离 gateway。账号、设备和授权用合成的既有记录初始化，另外写入一条已撤销授权来核对有效集合。真实用户 home、真实远端设备和真实 IM 网络留待后续对应切片验收。

改名后的新投递使用 `mobe:send:` 派生消息 ID。同一个合成操作在原样本中的消息 ID 是 `9f11a202-be4b-5d84-bdd8-b0a4b3adbb87`，新盘点中为 `8051c145-b351-52ed-9955-1aae3457504f`。UC09 对照已落盘历史时按原回执中的 ID 查询。

UC09 的逐机盘点表、冷备命令、三类样本签收和回退条件见[旧安装转向 User Cell 的人工切换](../../guides/user-cell-manual-cutover.md)。
