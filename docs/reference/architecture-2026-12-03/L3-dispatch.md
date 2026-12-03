# L3 · 请求分派

L3 回答方法能否在当前阶段被调用、由谁分派。首登进入 bootstrap，普通在线操作进入 serving。注册的方法可以复用同一 MethodSpec；阶段准入、HTTP 暴露和 handler 内的授权检查分别生效。bootstrap gateway 是 daemon 侧供编排使用的端口实现。历史快照记有 235 个 serving 名称，其中 173 个经注册表、60 个只经 router、2 个进程控制；125 个对 HTTP 暴露。

代码清单来自 [历史快照 `9bc60dfa`](https://github.com/Hyprial/hyprial/tree/9bc60dfabdfa55e8101d39ceed7db1267a5ea182)。User Cell 的目标与[完整设计](../../design/user-cell/architecture-and-implementation.md)一致。

```text
┌─ Serving IPC server -> Request router ──┬─> Registry -> Handler
Request (method, params) ┤                                         ├─> Router-only branch
                         │                                         └─> Direct control reply
                         └─ Bootstrap wire host -> Dispatcher ─────┬─> Allowed method -> Registry
                                                                   ├─> Phase reply / waiting
                                                                   └─> Refusal (no handler)
```

## User Cell 对接的入口

| 调用面 | #147 中的职责 |
| --- | --- |
| `auth.login.begin`、`auth.operation.get/cancel`、`auth.relogin` | 登录提交后，以可信 issuer/sub 和当前登录代次幂等 ensure 本地 User Cell。复制、设备就绪与进入 serving 各有各的回执。 |
| `onboarding.device.ensure` | 已验证用户与设备持有证明就绪后登记。等待认证或没有 owner 时保持零设备成员。 |
| `identity.whoami` / `identity.users.*` | 前者只经 IPC 查询调用方 actor/session。后者操作人员目录。两者均不能提供登录主体的权威来源。 |
| `service.grant/revoke/grants` | 既有服务授权命令。调用者经账号校验后操作属于该授予方的组织受保护段。 |
| `agent.model.*`、provider/harness 方法 | 成员模型绑定由 Agent Runtime 解析。Provider Management 持有模型账号与密钥生命周期。 |
| `message.*` / `agent.cell.*` | 消息归 messaging；现有隐藏用户 Agent 的配置和回执要交接，再退役旧入口。领域 ensure 不要求新增同名公开 RPC。 |

## 与用户相关的方法在历史快照中的登记情况

| 方法 | Serving | Bootstrap | HTTP / 实现 |
| --- | --- | --- | --- |
| agent.cell.get | method registry | ACCOUNT_REQUIRED | True · [cell_get](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/request_catalog/agent/cell/__init__.py#L63) |
| agent.cell.update | method registry | ACCOUNT_REQUIRED | True · [cell_update](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/request_catalog/agent/cell/__init__.py#L76) |
| agent.model.cancel | method registry | ACCOUNT_REQUIRED | True · [handle](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/request_catalog/model/__init__.py#L37) |
| agent.model.configure | method registry | ACCOUNT_REQUIRED | True · [handle](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/request_catalog/model/__init__.py#L37) |
| agent.model.status | method registry | ACCOUNT_REQUIRED | True · [handle](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/request_catalog/model/__init__.py#L37) |
| agent.provider.allow | method registry | ACCOUNT_REQUIRED | True · [handle](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/provider_keys/ipc.py#L250) |
| agent.provider.auth.list | method registry | ACCOUNT_REQUIRED | True · [auth_list](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/request_catalog/agent/provider_auth/__init__.py#L44) |
| agent.provider.default | method registry | ACCOUNT_REQUIRED | True · [provider_default](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/request_catalog/agent/provider.py#L322) |
| agent.provider.login | method registry | ACCOUNT_REQUIRED | True · [provider_login](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/request_catalog/agent/provider.py#L335) |
| agent.provider.logout | method registry | ACCOUNT_REQUIRED | True · [provider_logout](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/request_catalog/agent/provider.py#L348) |
| agent.provider.revoke | method registry | ACCOUNT_REQUIRED | True · [handle](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/provider_keys/ipc.py#L250) |
| agent.provider.status | method registry | ACCOUNT_REQUIRED | True · [handle](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/provider_keys/ipc.py#L250) |
| agent.secret.grant | method registry | ACCOUNT_REQUIRED | True · [secret_write](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/request_catalog/setup/__init__.py#L15) |
| agent.secret.list | method registry | ACCOUNT_REQUIRED | True · [agent_secret_list](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/request_catalog/agent/__init__.py#L289) |
| agent.secret.provider-configure | method registry | ACCOUNT_REQUIRED | True · [handle](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/request_catalog/setup/routes.py#L62) |
| agent.secret.provider-list | method registry | ACCOUNT_REQUIRED | True · [secret_catalog](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/request_catalog/setup/__init__.py#L23) |
| agent.secret.provider-test | method registry | ACCOUNT_REQUIRED | True · [handle](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/request_catalog/setup/probe.py#L87) |
| agent.secret.provider-write | method registry | ACCOUNT_REQUIRED | True · [secret_write](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/request_catalog/setup/__init__.py#L15) |
| agent.secret.revoke | method registry | ACCOUNT_REQUIRED | True · [secret_write](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/request_catalog/setup/__init__.py#L15) |
| auth.login.begin | method registry | admitted to registry; handler checks apply | True · [auth_login_begin](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/request_catalog/onboarding/handlers.py#L252) |
| auth.logout | method registry | admitted to registry; handler checks apply | True · [auth_logout](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/request_catalog/onboarding/handlers.py#L359) |
| auth.operation.cancel | method registry | admitted to registry; handler checks apply | True · [auth_operation_cancel](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/request_catalog/onboarding/handlers.py#L311) |
| auth.operation.get | method registry | registry; active driven login also supports a parked wait | True · [auth_operation_get](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/request_catalog/onboarding/handlers.py#L283) |
| auth.relogin | method registry | admitted to registry; handler checks apply | True · [auth_relogin](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/request_catalog/onboarding/handlers.py#L379) |
| identity.users.add | method registry | ACCOUNT_REQUIRED | True · [users_add](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/request_catalog/identity/writes.py#L60) |
| identity.users.list | method registry | ACCOUNT_REQUIRED | True · [users_list](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/request_catalog/identity/__init__.py#L24) |
| identity.whoami | method registry | ACCOUNT_REQUIRED | False · [whoami](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/request_catalog/identity/binding/__init__.py#L6) |
| message.ack | router-only | ACCOUNT_REQUIRED | — · [route](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/request_catalog/migration.py#L237) |
| message.history | method registry | ACCOUNT_REQUIRED | True · [message_history](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/request_catalog/message/history.py#L79) |
| message.pending.batch | method registry | ACCOUNT_REQUIRED | False · [pending_batch](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/request_catalog/message/batch.py#L171) |
| message.pending.list | router-only | ACCOUNT_REQUIRED | — · [route](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/request_catalog/migration.py#L238) |
| message.pending.wait | router-only | ACCOUNT_REQUIRED | — · [route](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/request_catalog/migration.py#L239) |
| message.query | method registry | ACCOUNT_REQUIRED | True · [message_query](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/request_catalog/message/query.py#L73) |
| message.read_body | router-only | ACCOUNT_REQUIRED | — · [route](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/request_catalog/migration.py#L240) |
| message.reply | router-only | ACCOUNT_REQUIRED | — · [route](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/request_catalog/migration.py#L241) |
| message.send | method registry | ACCOUNT_REQUIRED | True · [message_send](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/request_catalog/message/send/specs.py#L355) |
| message.send.key_lookup | method registry | ACCOUNT_REQUIRED | True · [message_send_key_lookup](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/request_catalog/message/send/specs.py#L444) |
| message.send.lookup | method registry | ACCOUNT_REQUIRED | True · [message_send_lookup](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/request_catalog/daemon/message_lookup.py#L95) |
| message.settle_hint | router-only | ACCOUNT_REQUIRED | — · [route](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/request_catalog/migration.py#L242) |
| message.status | method registry | ACCOUNT_REQUIRED | False · [message_status](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/request_catalog/message/status.py#L187) |
| onboarding.device.ensure | method registry | admitted to registry; handler checks apply | True · [onboarding_device_ensure](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/request_catalog/onboarding/handlers.py#L327) |
| onboarding.firstRun.begin | method registry | ACCOUNT_REQUIRED | True · [onboarding_first_run_begin](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/request_catalog/onboarding/handlers.py#L417) |
| onboarding.firstRun.bind | method registry | ACCOUNT_REQUIRED | True · [onboarding_first_run_bind](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/request_catalog/onboarding/handlers.py#L435) |
| onboarding.firstRun.cancel | method registry | ACCOUNT_REQUIRED | True · [onboarding_first_run_cancel](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/request_catalog/onboarding/handlers.py#L476) |
| onboarding.firstRun.confirm | method registry | ACCOUNT_REQUIRED | True · [onboarding_first_run_confirm](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/request_catalog/onboarding/handlers.py#L456) |
| onboarding.firstRun.skip | method registry | ACCOUNT_REQUIRED | True · [onboarding_first_run_skip](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/request_catalog/onboarding/handlers.py#L495) |
| onboarding.initialize | method registry | registry when promotion enabled | True · [onboarding_initialize](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/request_catalog/onboarding/handlers.py#L343) |
| onboarding.status | method registry | admitted to registry; handler checks apply | True · [onboarding_status](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/request_catalog/onboarding/handlers.py#L218) |
| user.provider.list | method registry | ACCOUNT_REQUIRED | True · [handle](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/provider_keys/ipc.py#L250) |
| user.provider.login | method registry | ACCOUNT_REQUIRED | True · [handle](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/provider_keys/ipc.py#L250) |
| user.provider.logout | method registry | ACCOUNT_REQUIRED | True · [handle](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/provider_keys/ipc.py#L250) |
| user.provider.rotate | method registry | ACCOUNT_REQUIRED | True · [handle](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/provider_keys/ipc.py#L250) |
| userKey.renew | method registry | ACCOUNT_REQUIRED | False · [handle](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/user_key/ipc.py#L50) |
| userKey.revoke | method registry | ACCOUNT_REQUIRED | False · [handle](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/user_key/ipc.py#L50) |
| userKey.rotate | method registry | ACCOUNT_REQUIRED | False · [handle](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/user_key/ipc.py#L50) |
| userKey.sign | method registry | ACCOUNT_REQUIRED | False · [handle](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/user_key/ipc.py#L50) |
| userKey.status | method registry | ACCOUNT_REQUIRED | False · [handle](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/user_key/ipc.py#L50) |

[六层索引与原始证据包](README.md)
