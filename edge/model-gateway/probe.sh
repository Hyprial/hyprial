#!/usr/bin/env bash
# 部署后探针：检查非流式请求和流式响应是否逐块到达。
# MOBE_TOKEN 需提供网关配置的 OIDC issuer 签发的成员访问令牌。
#
# 用法
#   MOBE_TOKEN='<OIDC 访问令牌>' ./probe.sh [base-url]
#   可选： MOBE_MODEL='anthropic/claude-sonnet-4.6'
set -euo pipefail

BASE="${1:-https://model.hyprial.ai}"
TOKEN="${MOBE_TOKEN:?MOBE_TOKEN must contain a member OIDC access token}"
MODEL="${MOBE_MODEL:-anthropic/claude-sonnet-4.6}"

hr() { printf '\n=== %s ===\n' "$1"; }

hr "0) /healthz（应 200；不需要令牌）"
curl -sS -o /dev/null -w '  HTTP %{http_code}\n' "$BASE/healthz"

hr "1) 非流式（应 200；证明 验签→binding 转发→用量记录 整条通）"
code=$(curl -sS -D /tmp/probe-h.txt -o /tmp/probe-b.json -w '%{http_code}' \
  -X POST "$BASE/v1/chat/completions" \
  -H "authorization: Bearer $TOKEN" -H 'content-type: application/json' \
  -d "{\"model\":\"$MODEL\",\"max_tokens\":16,\"messages\":[{\"role\":\"user\",\"content\":\"reply with the single word: ok\"}]}")
echo "  HTTP $code"
grep -iE '^(cf-aig-|content-type)' /tmp/probe-h.txt 2>/dev/null | sed 's/^/  hdr /' || true
head -c 240 /tmp/probe-b.json 2>/dev/null; echo
if [ "$code" != "200" ]; then
  echo "  ⚠️ 非 200：401 = 访问令牌未通过网关身份验证；"
  echo "     400 = 模型 id 缺 '<厂商>/<模型>' 前缀；5xx = 上游/绑定问题。"
  exit 1
fi

hr "2) ⭐ 关键问题：流式是否**逐块**到达"
echo "  判读：首块明显早于末块 ⇒ binding 支持流式（留 A 案）；"
echo "        所有块同一时刻到达 ⇒ binding 把整体一次性返回 ⇒ 走 §9-C 兜底。"
curl -sS -N -X POST "$BASE/v1/chat/completions" \
  -H "authorization: Bearer $TOKEN" -H 'content-type: application/json' \
  -d "{\"model\":\"$MODEL\",\"max_tokens\":32,\"stream\":true,\"messages\":[{\"role\":\"user\",\"content\":\"count from 1 to 10, one per line\"}]}" \
  | python3 -c '
import sys, time
t0 = time.time(); n = 0; first = None
for line in sys.stdin:
    line = line.rstrip("\n")
    if not line.strip():
        continue
    n += 1
    dt = time.time() - t0
    if first is None:
        first = dt
    if n <= 3 or n % 10 == 0:
        print(f"  块 {n} @{dt:.2f}s: {line[:80]}")
print(f"  共 {n} 块；首块 @{first if first is not None else -1:.2f}s")
'
echo
echo "  ⚠️ 非流式那一步若是 200，请顺带在 CF 网关日志里确认 **我们盖章的 metadata**"
echo "     出现了（org/user/req ≤5 项）—— 那是后端归属与计费对账的锚点。"