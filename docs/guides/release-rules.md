# 发布规则

分支、候选和轨道角色的机器可读规定见
[`.github/git-flow.json`](../../.github/git-flow.json)；CI planner 实际读取该配置，
本文定义对应的发布操作、验收和冻结规则。

Allen 于 2026-11-08 确认改为 dev-first：所有完成的修改先经 PR 进入 `dev`，
再从已验证的固定提交发布。本文取代 2026-10-28 的 main-push 发布入口及
2026-10-31 的 release-first 集成要求。旧发布记录保留，不作为继续旧流程的依据。

## 1. 单一集成主线与发布候选

- `dev` 接受完成的 feature、fix、docs、ci、hotfix 与 integration PR；WIP 保持 Draft，
  目标可以改为 dev，但 retarget 不等于已审查或可合并。
- `intg/*` 可以暂时承载有依赖的开发；不再要求先进入长期 `release/v*` 集成分支。
  现存 release/main 的独有功能、修复及祖先历史须在收敛时保留，不以覆盖分支代替合并。
- `release/v<版本>` 可以作为发布准备 WIP，目标仍为 dev；说明、升级安排和修复先进入
  dev，再选择候选。该分支不承接另一条功能集成流程，也不自动触发发布。
- 发布候选必须是受保护 dev 历史中的完整 40 位 SHA，可以落后于持续前进的 dev tip。
  证据绑定该 SHA；后续修改产生新候选，不能沿用旧 SHA 的通过结论。
- `v<VERSION>` 是不可变版本锚点，`stable` 是正式分发轨道；不新增名为 `release` 或
  `releases/v<VERSION>` 的发布 tag。GitHub 是候选提交与标签的权威来源，`main` 保留历史角色。

## 2. 从候选到正式发布

在 GitHub 默认分支 `dev` 手动派发。记录工具所在的 workflow SHA、候选 SHA 和每次的 run ID。以下命令中的 `SHA` 为已评估的完整提交，`TAG` 为候选的 `v<VERSION>`。每次 dispatch 后到 Actions 读取对应 run，等待它结束再继续。

1. 运行 `gh workflow run release-tag.yml --ref dev -f tag="$TAG" -f sha="$SHA" -f dry_run=true`。静态门从候选对象读取 VERSION、CHANGELOG，检查 dev 祖先、版本 tag 唯一性和 stable 前进方向。另行记录该 SHA 在 push 事件上的 CI 结果，包括失败、取消及未运行的检查。
2. 运行 `gh workflow run wheel-release.yml --ref dev -f track=stable -f sha="$SHA" -f dry_run=true`。要求五个平台全部通过，并保存该 run 的聚合产物 ID、run attempt 和 SHA256SUMS。产物过期须重新演练。
3. 用 `dry_run=true` 派发 `release-install-scripts.yml`，检查四个待上传对象。再运行 `gh workflow run pypi-publish.yml --ref dev -f target=candidate -f tag="$TAG" -f sha="$SHA" -f staged_run_id="$WHEEL_RUN_ID" -f dry_run=true`，其中 `WHEEL_RUN_ID` 取自第二步。该演练只读同一批五个 wheel，在五台宿主隔离安装。
4. 确认上述四个工作流的演练均成功后，以 `dry_run=false` 派发 `release-install-scripts.yml`，等上传与公网字节检查成功。
5. 将第一步的 `dry_run` 改为 `false`。正式入口找到该 SHA 成功的 stable 演练后，用 release App 在一个带 lease 的 Git push 中创建版本 tag、推进 stable 并为 nightly 保底。已领先的 nightly 保留。版本 Release 提供发布说明，五个 wheel 与清单位于 stable Release。
6. 从正式入口的摘要读取显式派发的 wheel run ID。它按预演 run 和 attempt 下载同一批字节，校验版本、来源、平台与摘要，依次写 R2 与 GitHub 附件。等该 run 成功再开始 PyPI 演练。
7. 运行 `gh workflow run pypi-publish.yml --ref dev -f target=release -f tag="$TAG" -f dry_run=true`。它从 stable Release 下载产物、对照 R2，并在五个宿主隔离安装。通过后以 `dry_run=false` 重跑，负责人在 `pypi` environment 审批。上传步骤会核对该环境已配置 Required reviewers，且本次 run 的批准记录指向同一个环境 ID。两项都通过后使用 OIDC 上传这五个 wheel。批准后继续跟踪公网摘要和安装两个 job。
8. 任一服务部分写入时记录 FAIL 和已成功的对象。验证同名文件摘要后复用原产物，从失败阶段续跑。PyPI 已发布文件不能替换；修订字节需要新版本。不要重建已存在的版本 tag。

`internal` 的自动推进及 `nightly` 的 isolated/credentialed 双 E2E 自动晋升留待后续迁移。手动构建这两个轨道使用 `+g<sha7>`；首发的 nightly 保底只说明 Git 指针状态。

### PyPI 占位包发布记录

| 版本 | 来源 SHA | workflow run | UTC 时间 | 结果 |
| --- | --- | --- | --- | --- |
| `0.0.0` 占位包（dry run） | `04540630f0a34f487af9ef632dd2b01ca62b7871` | `47131465340` | 2026-12-03T14:51Z | PASS |
| `0.0.0` 占位包（上传） | `04540630f0a34f487af9ef632dd2b01ca62b7871` | `47131650153` | 2026-12-03T14:52Z | PASS：`pypi.org/pypi/mobe/json` 列出 `mobe-0.0.0-py3-none-any.whl` 与 `mobe-0.0.0.tar.gz`；从公网安装后 `mobe` 退出码 1 |

## 3. 不变量与分发一致性

- `v*` 不可变；已存在不能覆盖、删除重建或借重跑替换内容。
- stable 只接受现有 stable 的后代。首次切换 dev-first 时必须保留旧 main/stable
  的祖先历史；相同文件树或 cherry-pick 等价不能替代祖先关系。
- 每个轨道保留单一 writer，使用 lease 防并发覆盖；可移动 tag 绝不先删再建。
- wheel 构建使用显式 source SHA，并在对象/清单写入前复核远端轨道仍指向它。
  发布串行、`cancel-in-progress: false`；不取消自动发布，除非 Allen 明确批准。
- Actions token 推 tag 不触发下一条 workflow，因此显式 dispatch 及启动回读必须保留。
  HTTP 204 不代表任务启动，任务启动不代表完成。
- stable 使用无本地版本段的五个 `cp312-abi3` wheel；GitHub Release、R2 与 PyPI 逐文件计算的 SHA-256 必须相同。wheel 内 `release.json` 中的 `sourceCommit` 与不可变版本 tag 指向同一提交，`sourceRemote` 为公开仓库。
- 临时轨道的 `+g<sha7>` 标识来源。提交的新旧使用 Git 祖先关系判断。

## 4. 0.5.5.4 发布前的边界

冻结的候选必须完成 Python/Go/GUI/契约及相关真实 E2E 验证，不能用某个 PR 的绿
替代合并结果。Rust native engine 随候选进入后，五平台 wheel 需要各自可运行的
构建工具链和真实构建记录，不能假设 Tailcat 的交叉编译能力等于 native engine
也支持跨宿主构建；缺平台为 BLOCKED，不能编造 runner label 或省略平台。

UUID P4 寻址和 PAC schema 迁移为单向升级。`daemon upgrade`/自动升级不会在 P4
前自动备份；保留迁移后的数据直接运行旧版本不受支持。解除 internal 冻结之前就须
明确备份、验证过的恢复步骤和升级安排，不能等 stable 发布时才处理。
详见 0.5.5.4 CHANGELOG 的 Upgrade notes、发布检查模板及 ROADMAP 的真实 Lark 义务。

## 5. 操作员验收清单

每次记录版本、源仓完整 SHA、track、workflow run ID、UTC 时间和 PASS/FAIL/BLOCKED。
以下检查均为只读；未测项写 UNKNOWN/BLOCKED，不用 skip 代替结论。

1. 执行 `uv run --no-project --python 3.12 python scripts/ci/check-release-tracks.py <VERSION>`，核对 stable 等于版本 tag，nightly 等于它或领先。
2. 记录 GitHub 与 R2 两份相同的 SHA256SUMS。用 PyPI 版本 JSON 获取文件下载地址，匿名下载三处共 15 份文件，逐文件名计算并比对五个摘要。把五行清单及验证 run ID 写入本页发布记录。
3. 分别记录五台原生宿主的 R2 和 PyPI 公网安装结果，核对 `mobe version --json` 的 `packageVersion`。R2 入口应写安装回执；PyPI 入口的 `mobe daemon upgrade` 应提示 `uv tool upgrade mobe`。
4. 验收结束后再次核对指针。候选变化或公网文件缺失时重新采样，如实记 FAIL/BLOCKED。

## 0.5.5.5 发布记录

当前为发布准备阶段。正式候选 SHA、Actions run、五个 wheel 摘要与公网验收结果待实测。开发与门禁记录见[阶段记录](release-0.5.5.5-preparation.md)。本版本按负责人决定接受候选 CI 红；发布记录须保留失败检查及其来源，五平台实装和三方一致性仍逐项验收。
