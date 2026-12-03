# L6 · 持久化与数据边界

L6 回答重启或副本冲突后哪份事实有效。本地账号绑定、设备私钥、owner scope 文档、组织共享段和消息回执分别有自己的写者。SQLite、私有文件或 OrgFS 是介质；判断一条记录能否授权还要看主体、作者、空间及代次。

代码清单来自 [历史快照 `9bc60dfa`](https://github.com/Hyprial/hyprial/tree/9bc60dfabdfa55e8101d39ceed7db1267a5ea182)。User Cell 的目标与[完整设计](../../design/user-cell/architecture-and-implementation.md)一致。

## 持久化目标（#147 提案）

```text
Account commit       -> local homeAccount binding
User Cell            -> owner scope / subject-bound cell document
Device registration  -> (uid, deviceUid) / proof generation
Service grant        -> protected org segment / grantor writer
Device secrets       -> local key store
Delivery / receipt   -> messaging inbox / ledger
```

User Cell 使用 `subject_cell_id("user", uid)` 和 owner scope。首登可以零成员；固定 `user.issuer`，按需配置 `user.delivery`。设备登记分记录按代次合并，不能用整份较新 revision 覆盖另一台设备的登记。旧讨论中的 `keyed/account` 及通用个人 consent 账本不作为该提案的 wire 格式。

服务授权写在组织空间的 `directory/service-grants/<owner>/<grantId>.json`。设备重新联网和收到可信撤销是两个时点。现行协议允许授予方在后续 grant/revoke 时清理已撤销或到期满七天的记录；长期离线端在清理后重放旧快照是否可能恢复权限，仍需实施验证。对话、队列和投递回执由 messaging 写入；跨 owner 对话另选参与者 chat space，保持原私有空间 ACL。

## 当前物理存储与源码

| 数据 | 当前权威或位置 |
| --- | --- |
| 本机登录及账号绑定 | H/settings.json 的 homeAccount 记录 issuer、userId、owner；H/secrets/login.json 保存登录 credential；S/users.sqlite3 是本地用户目录。<br>[identity/onboarding/home_binding.py · 78](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/identity/impl/onboarding/home_binding.py#L78) [identity/onboarding/ports.py · 40](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/identity/impl/onboarding/ports.py#L40) [daemon/request_catalog/identity/writes.py · 31](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/request_catalog/identity/writes.py#L31) |
| 设备与签名身份 | H/state/tailcat 下两份设备记录，H/secrets/tailcat 下设备密钥；用户签名材料按本地用户与设备状态维护。<br>[identity/device/store.py · 35](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/identity/impl/device/store.py#L35) [identity/device/store.py · 106](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/identity/impl/device/store.py#L106) [identity/user_key/store.py · 120](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/identity/impl/user_key/store.py#L120) [daemon/user_key/login_key.py · 54](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/user_key/login_key.py#L54) |
| Cell 声明 | S/cells.sqlite3 保存本机已提交文档和待镜像状态；CellMirror 将适用 scope 的文档写到 OrgFS 的 cells/<kind>/<c.id>.json。<br>[daemon/cells/runtime/cache.py · 81](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/cells/runtime/cache.py#L81) [daemon/cells/runtime/service.py · 403](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/cells/runtime/service.py#L403) [daemon/cells/runtime/mirror.py · 125](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/cells/runtime/mirror.py#L125) [daemon/cells/runtime/layout.py · 28](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/cells/runtime/layout.py#L28) |
| 本机模型凭据与成员绑定 | 现有 provider secrets 可按 owner 或 Agent 存放；成员模型绑定由 desired-state SQLite 提交，(agentId, memberId) 为成员稳定键。<br>[daemon/provider_keys/storage/local.py · 535](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/provider_keys/storage/local.py#L535) [identity/agents/secret_store/store.py · 230](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/identity/impl/agents/secret_store/store.py#L230) [daemon/desired_state/bindings/store.py · 16](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/desired_state/bindings/store.py#L16) [contract/daemon-request/model-binding-storage.md · 8](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/contract/daemon-request/model-binding-storage.md#L8) |
| 组织、通信与任务 | OrgFS 空间、消息 S/inbox.sqlite3、conversation recorder 索引、PAC 图库有各自的提交点。<br>[daemon/orgfs/state/files.py · 182](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/orgfs/state/files.py#L182) [daemon/inbox/contracts/api.py · 315](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/inbox/contracts/api.py#L315) [daemon/conversations/record/contracts.py · 105](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/conversations/record/contracts.py#L105) [daemon/pac/storage/store.py · 291](https://github.com/Hyprial/hyprial/blob/9bc60dfabdfa55e8101d39ceed7db1267a5ea182/src/hyprial/daemon/impl/pac/storage/store.py#L291) |

![当前物理存储图](figures/L6-storage.svg)

[六层索引与原始证据包](README.md)
