# 存量 agent home routine 隔离演练

升级保留原有 routine 的任务和调度。旧 daemon 创建过名称形如
`agent-home-setup-…` 的 routine，用户也可以创建相同模板，或保留名称并把任务改成业务任务。
这次演练在 pytest 临时目录内构造这些登记历史，检验旧数据的判定、停用与恢复。生产实例的处置由实例 Owner 单独决定。

## 盘点、停用与恢复

1. 在停止派发且只有一个写入者的隔离环境中取得同一时点的 agent 身份记录、routine 登记库和协调器日志。演练用 SQLite backup API 备份两份库，仅在另一份工作副本上修改调度；备份保留原始 YAML、owner、registration ID、版本及启用状态。
2. 从当前 agent 的 entity token 定位旧 daemon 的创建操作，核对已完成的 add、补偿记录中的 actor 和代次、原始登记 ID、owner 以及 YAML 内的目标 URI。在当前配置上逐字比较原始 YAML。无完成凭据、手动登记和同名重新登记的条目留待人工确认。旧 daemon 绕过协调器直接登记的记录也落入此类。
3. 停用前重新盘点。改写过的任务、隔离中的异常配置、仍有关联图、已准入的 PAC 启动或遗留 cycle 的条目保持原状。只对已确认且当前启用的原始登记调用一次 pause。记录本次实际暂停的名称、登记 ID 和暂停后的版本；原已暂停项不会取得恢复凭据。
4. 恢复前再次核对配置、在途状态和暂停凭据。仅对仍处于本次暂停版本的同一登记调用 resume。核对名称、owner、YAML、登记 ID 和原启用状态。版本随一次实际状态变更推进；重复执行维持版本。正常的 resume 按调度规则计算下一次执行时间。

## 复验

在安装测试依赖的 checkout 中运行：

```sh
uv run pytest -q tests/daemon/application/routines/test_legacy_retirement_rehearsal.py
MOBE_BIN="$PWD/.venv/bin/mobe" uv run python contract/e2e/run-selfdrive-routine.py
```

| 隔离样本 | 可复验结果 |
| --- | --- |
| 自动登记且仍启用 | 两次只读盘点一致，停用和恢复各生效一次，源库和备份保留原配置 |
| 手动登记同模板、缺少日志、原已暂停 | 两轮操作均保留原登记与版本 |
| 停用前或恢复前出现同名改写、在途图、遗留 cycle、同名重建 | 重新分类，保留当前任务和在途工作 |
| 演练停用后操作者又恢复并暂停 | 旧恢复凭据因版本变化失效 |
| 在隔离 daemon 创建普通 agent | home census 和 Cell 指向同一 agent，零 routine 时可收信；随后显式业务 routine 经 PAC 派单，跨重启结算并完成清理 |

最后一项使用 Taskwarrior 和隔离 daemon。它的步骤与断言见 [E2E-016](../../contract/e2e/16-selfdrive-routine.md)。本演练的样本量不能用于推断线上可停用的条目数。
