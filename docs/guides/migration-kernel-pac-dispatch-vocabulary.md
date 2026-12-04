# Kernel 的 PAC dispatch Python 导出退役

`mobe.kernel` 与 `mobe.kernel.interface` 移除了 `DEADLINE_NODE`、`STATE_DONE`、`STATE_ESCALATED`、`WORK_NODE` 和 `operation_key`。这些定义由 PAC 内部持有，旧 Python 导入路径已退役。

| 现有用法 | 调整 |
| --- | --- |
| 外部代码导入四个常量 | 将外部逻辑中的节点与状态判断改为所用 Daemon Request 契约的字段和值。若是外部程序自己的本地常量，可继续使用对应的 `deadline`、`done`、`escalated`、`work` 值。 |
| 外部代码调用 `operation_key` 构造 PAC routine 的内部操作键 | PAC 在处理 routine occurrence 时自行生成操作键，调用方可直接使用现有的 routine 请求。已存储的键字符串可以继续使用。 |
| 仓内 PAC 代码消费这些定义 | 改用 `mobe.core.domain.pac.contracts.dispatch_vocab` 的内部定义。 |
| Python pickle 以旧定义路径保存了 `operation_key` 函数 | 升级前用原版本读取可信的旧数据并将函数引用改存为应用定义的标识，或从源数据重建。升级后加载旧函数引用会因 `mobe.kernel.impl.facts.pac_dispatch_vocab` 消失而失败。 |

四个字符串值和现有 routine 操作键的拼写保持原样。旧 pickle 定义路径随 Python 接口一并退役。Daemon Request 请求字段、线路错误和已存储的键字符串继续适用各自的现行契约。
