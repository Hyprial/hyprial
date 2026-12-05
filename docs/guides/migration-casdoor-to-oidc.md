# 从 Casdoor 升级到 OIDC

Casdoor 已退役。识别到 `settings.json` 中的旧 `identityMode: "casdoor"` 时，mobe 以 `IDENTITY_SOURCE_UNAVAILABLE` 拒绝旧 home。错误的 `data.reason` 是 `casdoor-retired`，`data.guide` 指向本文。准入、启动恢复、重新登录和退出登录都在使用或删除旧身份资料前拒绝。新版本不转换旧 home。

## 升级前

1. 用旧版本导出需要保留的数据，并验证导出文件可读。旧 user key 加密的内容升级后不能用新版本解开，包括使用旧密钥加密的历史数据。需要这些内容时，必须在升级前用旧版本自行解密并导出。妥善保存导出文件和旧 home 的备份。
2. 为同一组织的所有节点安排同一次切换。设备证书及关联记录中的签名 URI SAN 命名空间从 `auth.hyprial.com` 改为 `auth.hyprial.ai`。旧证书在新版本中不再有效。升级采用新命名空间重新签发设备证书；同一组织不支持新旧版本混跑。

## 切换到新 home

1. 停止该组织运行旧版本的节点，保留原 home 作归档。安装新版本并为每个节点选择一个新的私有 `MOBE_HOME`。
2. 在选定的新 home 依次运行 `mobe init` 和 `mobe login`，走完设备初始化，确认设备取得新证书。按需要重新配置本机资源，并通过显式邀请链接加入组织。
3. 恢复所需的导出数据，使用同一版本验证组织访问、设备连接和消息往返，再恢复常规运行。

## 更新调用方

- `org.create` 的成功结果已删除 `casdoorGroup`。部署新版本时一起更新客户端和响应校验规则。
- `mobe login --json` 已删除 `pending`。脚本应停止读取 `pending` 或 `pending.status`。组织邀请通过显式链接和 `mobe org join` 处理。
