# mobe model gateway（CF Worker）

会员入口 **`model.hyprial.ai`** 接收成员的 OIDC 访问令牌，由本 Worker 验签 →
（AI Gateway binding）转发 → 记录用量。设计见 `hq/notes/impl-gateway-worker-skeleton-2026-10-12.md`（§9 = binding 定稿）与
`hq/notes/impl-gateway-quota-and-harness-wiring-2026-10-12.md`（P2 额度 / P4 harness）。

## 两个兼容面
| 路径 | 面向 | 说明 |
|---|---|---|
| `POST /v1/chat/completions`（+ `GET /v1/models`） | pi / codex 的 OpenAI 模式 | 模型 id 必须 `<provider>/<model>` |
| `POST /anthropic/v1/messages` | claude code | 必须透传 `anthropic-version` |

## ⛔ 三条硬约束（都来自已有实测，改代码时别绕过）
1. **Worker 不持任何 CF 凭据**：转发走 **AI Gateway binding**（预认证）；那把 `wrangler` token 只用于**部署**。
2. **关 CF 缓存**：binding 传 **`skipCache: true`**（§16 实测：CF 回放会连上一次 `usage` 一起回放）。
3. **metadata 由我们盖章**：`gateway.metadata = {org,user,req,...}`（≤5 项，⛔ 不得含 `cf.*`）；客户端给的 `x-mobe-*` 只作标注、⛔ 不作授权。

## 本地测试

```bash
npm test
npm run typecheck
```

测试无需 CF 或安装依赖。TypeScript 检查需要 `devDependencies` 中的 `typescript` 和 `@types/node`；Worker 的 `ExecutionContext` 与 `ExportedHandler` 声明在 `test/worker-globals.d.ts` 中，不依赖下载 Cloudflare 类型包。

测试覆盖 JWT 校验、身份、路由、用量和 Worker 请求处理。配置集成测试读取 `wrangler.toml`，用本地生成的密钥和 JWKS 桩验证 OIDC 接线。

## OIDC 配置

`wrangler.toml` 中的 `OIDC_ISSUER` 为 `https://auth.hyprial.ai`，`OIDC_JWKS_URL` 为 `https://auth.hyprial.ai/.well-known/jwks`，`OIDC_AUDIENCE` 沿用现有客户端 ID。

网关检查 RS256 签名、`iss`、已配置的 `aud`（支持字符串或数组）和 `tokenType: "access-token"`，并从已验签的 `owner`、`affiliation` 或 `org` 声明中提取组织。真实 issuer 的兼容性为 **BLOCKED**，等待脱敏部署样本。

## 部署（归 infra-ops）
`npx wrangler deploy`（或 `--dry-run` 校验）；binding 要求 gateway 与 Worker **同账户**。

## 部署后探针（`probe.sh`）

```sh
MOBE_TOKEN='<成员的 OIDC 访问令牌>' ./probe.sh [base-url]
```

探针检查非流式请求的验签、转发和用量记录，并检查流式响应是否逐块到达。

## 历史身份验证证据（2026-10-13，Casdoor）

- 当时的 `jwks_uri` 为 `https://auth.hyprial.com/.well-known/jwks`，实测返回一把 RSA/RS256 密钥，`kid=cert-built-in`。发现文档还列出 ES256 和 RS512，观测到的密钥使用 RS256。
- 当时 `mobe login` 使用 `app-mobe`。infra-ops 从 refresh token 只读解出的 `aud` 为数组 `["2cdd1defc1a0e219fafb"]`，其值是该应用的 `clientId`。
- 当时的 P1 版本接受同一密钥签发的 refresh token。P2 根据实测的 `tokenType` 区分 `access-token` 和 `refresh-token`，网关只允许前者。

## ⚠️ 两个实测硬事实（2026-10-13，生产）

1. **模型 id 必须用网关目录里真实存在的那个**：`anthropic/claude-sonnet-4-6`（连字符）**不存在** ⇒ 网关返回 `404`，而日志里表现为 **`provider=unknown` + `status_code=404`**。
   ✅ 正确写法是 **`anthropic/claude-sonnet-4.6`（点）**。判定口诀：**`provider=unknown` ⇒ 不是上游故障、是模型名没对上目录**。
2. ⭐⭐ **更正（2026-10-13 晚）：binding **会**返回流 —— 是我的 Worker 把它弄没了。**
   实测（一次性探针 Worker 直测 `env.AI.run`）：`stream: true` 时返回 **`ReadableStream`**
   （`isStream:true, ctor:"ReadableStream"`，内容为 `chat.completion.chunk`）。
   早先观测到的"HTTP 200 + 空对象 `{}`"**是本 Worker 的缺陷**：我对结果做了 `JSON.stringify(out)`，
   而 `JSON.stringify(ReadableStream)` 恰好是 `"{}"` ⇒ 静默空成功的来源在此，⛔ 不在 binding。
   ⇒ 现已改为**原样透传**（`new Response(stream)`，`text/event-stream`），并把基于错误结论加的 501 拒收**去掉**；
   流式下 usage 在末块（本片不解析，成本以 CF 网关日志为准）。
   ⇒ **设计 §9-C（Access 服务令牌）因此不必做**，Worker"零 CF 凭据"的属性保住。

