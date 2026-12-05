# Shell facade 的七个 Python 导出退役

本次只移除 `mobe.shell` 的七个转发导出，不保留同名 shim。`mobe.shell` 包和升级预热入口尚未整体退役；`prime_post_install_imports` 继续由现有升级流程在覆盖安装前调用，不是新的外部扩展接口。

## 调整入口

| 旧导入 | 调整方式 |
| --- | --- |
| `from mobe.shell import main` | 改为 `from mobe.cli import main`。命令行入口仍是 `mobe`。 |
| `from mobe.shell import daemon_request, daemon_request_once` | GUI adapter 内部改用原提供者 `mobe.gui.adapter.operations.client` 中的同名函数；请求仍走唯一 Daemon Request 路径。 |
| `from mobe.shell import routine_app` | 仓内 Typer 装配使用 `mobe.cli.commands.routine.commands:routine_app`；外部调用使用 `mobe routine`，不依赖 Typer 对象。 |
| `from mobe.shell import workflow_app` | 仓内 Typer 装配使用 `mobe.cli.commands.workflow.run:workflow_app`；外部调用使用 `mobe workflow`，不依赖 Typer 对象。 |
| `from mobe.shell import cli_identity` | 不再提供公开 Python 身份捷径。CLI 内部仍由 workflow 命令的现有 `_identity` 处理；外部调用方使用相应 Daemon Request 返回的可信身份，不改为 import Core/backend，也不自报 actor。 |
| `from mobe.shell import worker_session_binding` | 不再提供公开 Python 读取口。worker 的 actor/sessionRef 继续由所属 harness 与现有 runtime context 交接；仓内 App 的原读取路径不变，外部代码不得穿透 `mobe.core.*.impl`。 |

七个对象仍留在各自实现模块，本次没有搬动其实现，因此没有改变它们的 pickle 定义路径、Daemon Request 方法、线路字段、错误码、CLI 输出或历史 digest。仅旧的 `mobe.shell.<name>` import 与属性访问按退场裁决失败。

其余 Shell 升级预热和跨安装 restart/restore 续程不在本次删除范围内。后续整包退役需要独立的生命周期等价证据，不能由本次导入调整推断已经完成。
