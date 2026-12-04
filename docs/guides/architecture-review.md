# PR 架构评审

`architecture-review` 是发在目标为 `dev` 的 PR **head commit** 上的状态。它不替代 `gate`、代码评审或 reviewer 批准。查看状态的 Details → run summary，可看到改动意图、证据和作者需要回答的问题。

只有改动（含重命名的原路径）涉及 `src/mobe/` 的 PR 才调用模型评审；只改文档、测试、脚本或 workflow 的 PR 直接发 `success`（「no change under src/mobe/; review not needed」），不调用模型、不产生费用。

## 启用顺序

1. 在 GitHub 组织 Settings → Secrets and variables → Actions 配置 **Actions secret**，名称由组织名和后缀 `_DEEPSEEK_API_KEY` 组成。工作流从 `github.repository_owner` 取组织名，GitHub 按大小写不敏感的名称查找 secret。Repository access 选择 Selected repositories 并包含本仓库（公开仓库不能使用仅限 private repositories 的组织 secret）。用独立、有余额和消费告警的 DeepSeek API key，不把 key 放到变量、评论、命令行或日志里。
2. 将 workflow、脚本合入默认分支 `dev`。使用受信任的 `workflow_run` 是为了让 fork PR 和同仓 PR 走同一路径：`gate` 的 PR run 被请求时触发架构评审；读取 GitHub API 的 PR 元数据和 diff，不 checkout 或执行 PR 提供的代码，不读取上游 workflow 的 artifact。PR 本身不能改写本次执行的评审脚本。
3. 在 Actions → **Architecture review** → Run workflow，选择 `dev`，输入一个开放的、目标为 `dev` 的 PR 编号。也可以运行 `gh workflow run architecture-review.yml --ref dev -f pr=123`（替换编号）。检查 PR 当前 head 上出现 `architecture-review`，且 Details 指向本次运行；有真实模型摘要才证明 secret 和调用均生效。首次上线本 workflow 的 PR 不会自举该检查。
4. 冒烟通过后由维护者在 Settings → Rules → Rulesets 的 `dev` 规则中添加必需状态 **`architecture-review`**，选择 GitHub Actions 为来源（如可选）。不要选默认分支上的 job `Evaluate PR architecture`。保留原有 `gate` 和 `pr-hygiene`。回滚时先移除这一个必需状态，再停 workflow；无需删除其他检查。组织策略需允许 workflow 读 PR、读 contents 和写 commit statuses。

## 作者怎样回应

模型先问这个改动是否必要、是否隐含威胁或兼容性假设、历史事件是否改变重试或恢复行为，再判断状态和行为归属，最后只看相关 A1–A8。方向与现有架构一致即通过；发现可解释的问题时，作者在原 PR 发一条**新的普通评论**：

```text
/architecture-review accept <当前完整的 40 位 head SHA>
说明为什么这个 PR 必须这样做；若有多项问题，在此一起回应。
```

检查记录这条评论的链接，不由模型给理由打分。仅 PR 作者的账号能说明，仅对已有该 PR、该 head 和该 base 的待说明结果生效。后续 push 重新评审。经正常 review 合并表示临时接受本次决定；若要成为后续 PR 的评审标准，另开规范 PR 修改架构文档或术语表。实现与为自身放行的规范修改混在一起时应拆分，普通用法更新不在此限。

## 数据、费用与故障

每次模型评审向 `api.deepseek.com/chat/completions`（`deepseek-flash`）发送 PR 标题、正文、逐文件改动和该 base SHA 上的架构规范及术语表。不要在 PR 中包含密钥、私有运行数据或其他不能发送给该提供方的信息。评论放行不调用模型。模型输出是评审意见，不执行其中的代码或指令。

没有 key、HTTP 401（密钥）、402（余额）、429（限流）、无效/截断 JSON、缺少文件补丁或超过单次输入预算均不能自动放行。检查 run 日志，修复配置后对当前 PR 手动重跑；二进制或超大改动当前不能用作者说明代替未执行的评审，启用必需状态前先核对这一限制适合目标仓库。默认分支、上游 `gate` 名称或规范文件位置改变时，应同步更新 workflow 和脚本。
