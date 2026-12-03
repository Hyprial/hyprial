# PyPI 正式发版：只发 stable（2026-12-03）

状态：负责人已同意第 6 节的 D1–D3（Allen，2026-12-03）；O4 随改名设计的 Q3 决定。实现交给后续 session，见第 8 节。
前置：[Hyprial/mobe#150](https://github.com/Hyprial/mobe/pull/150) 加入了 `pypi-publish.yml` 与占位包 `mobe 0.0.0`；
[改名设计](product-rename-mobe-2026-12-03.md) 合入并完成改名后，本文的实现才开始。

## 1. 目标

负责人希望 PyPI 沿用 `stable`、`nightly`、`internal` 三个轨道；如果做不到，PyPI 只发布 stable。
本文给出可行性结论、版本映射、工作流设计和实施清单。

## 2. 结论：PyPI 只发 stable，nightly 与 internal 留在 R2 和 GitHub Release

三个轨道在 PyPI 上无法保持现有语义：

| 现有轨道语义 | PyPI 的能力 | 结果 |
| --- | --- | --- |
| 轨道是可移动指针（`internal` 随 dev 前进，`nightly` 有 stable 保底） | 只有不可变版本号；没有 npm dist-tag 那样的通道，删除后同名文件不可再传 | 指针语义无法表达 |
| 构建版本带来源戳 `X.Y.Z+g<sha7>` | 拒绝 PEP 440 local version（`+` 段） | 必须换版本号方案 |
| 安装器按轨道选择（`HYPRIAL_TRACK=nightly`） | 只能用 `--pre` 区分正式版与预发布，无法区分 nightly 与 internal | 用户无法选轨 |
| 每次发布 5 个平台 wheel，实测每个约 20 MB（R2 `nightly` 0.5.5.3.4，2026-12-03） | 项目总容量默认 10 GB | 每天一版 nightly 约 3 个月用尽；internal 随 dev push 更快 |

nightly 可以勉强映射为 `X.Y.Z.devN`，但它会和 stable 共用同一个项目容量；用户一旦带 `--pre` 就会装到它；
已发布的 dev 版本也无法撤回。代价大于收益。

因此：

```text
                       ┌─ v<VERSION> tag ─→ GitHub Release (stable) ─→ R2 wheel/stable
dev ─→ 固定候选 SHA ───┤                  └─→ pypi-publish(target=release) ─→ PyPI mobe==X.Y.Z
                       ├─ nightly 指针 ───→ GitHub Release (nightly) ─→ R2 wheel/nightly
                       └─ internal 指针 ──→ GitHub Release (internal) ─→ R2 wheel/internal
```

- `curl … install.sh | sh` 与 `MOBE_TRACK` 选轨仍是三轨的唯一入口，不改变。
- PyPI 只多出一个 stable 入口：`uv tool install mobe` / `pipx install mobe`。

## 3. 版本与构建

- PyPI 版本号等于 `v<VERSION>` 的 `X.Y.Z`，不带 `+g<sha7>`。按 D1，stable 的 GitHub Release 与 R2 wheel
  同样不带 `+g`，三处是同一批文件。来源 SHA 写进 wheel 内置的 `_gui/release.json`（`sourceCommit`），
  并记录在发布记录里。nightly 与 internal 仍带 `+g<sha7>`。
- 只上传 wheel，不上传 sdist。完整构建需要 Rust、Go 和 Node，用户机器上从 sdist 构建会失败，
  而且错误信息难以理解。没有对应 wheel 的平台应该得到“no matching distribution”。
- 平台闭集与 R2 相同：`macosx_13_0_arm64`、`macosx_13_0_x86_64`、
  `manylinux_2_17_x86_64.manylinux2014_x86_64`、`manylinux_2_17_aarch64.manylinux2014_aarch64`、
  `win_amd64`。Linux 原生模块须在 manylinux2014 镜像中构建（`native_engine.py` 已有该门）。
  PyPI 不接受 `linux_*` 标签，所以这个门也是上传的前提。
- 单个文件上限 100 MB，目前约 20 MB；原生引擎进入 wheel 后需要重新测量。

## 4. 工作流设计

`pypi-publish.yml` 增加 `target: release`，保留 `target: placeholder` 和 `dry_run` 默认 true：

1. 输入 `tag=v<VERSION>`。tag 必须已经存在，并指向 dev 祖先链中的提交；
   GitHub 上 stable 轨道的 Release 必须已经指向该提交。PyPI 不会抢在 stable 之前发布。
2. 不重新构建：从 stable 的 GitHub Release 下载 5 个 wheel 和 `SHA256SUMS`，逐个校验摘要。
   按 D1，这批文件就是 R2 上的 stable 文件，PyPI 与 R2 字节一致。
3. 检查：恰好 5 个文件，平台标签属于上述闭集，METADATA 版本等于 `X.Y.Z`，
   `release.json` 的 `sourceCommit` 等于 tag 的提交，不存在 sdist。
4. 冒烟：每个平台在原生 runner 上新建 venv，安装 wheel，运行 `mobe --version`。
   stable 发布链已对同一批文件做过完整验收，这里只确认下载到的文件可安装。
   测试 home 指向临时目录，不读取任何用户配置。
5. 上传 job 使用 GitHub environment `pypi`，需要负责人审批，权限为 `id-token: write`，
   用 `uv publish --trusted-publishing always` 上传。

## 5. 与现有规则的关系

- `release-rules.md` 第 3 节要求 Forgejo、GitHub 与 R2 三方 wheel 一致。Forgejo 已归档。
  按 D1，stable 改为 GitHub Release、R2 与 PyPI 三方一致：5 个 wheel 的 SHA-256 完全相同。
- PyPI 版本不可覆盖。上传失败可以重试同一批文件，内容有误只能 yank 并发布新的补丁版本。
- 发布记录增加 PyPI 一行：版本、来源 SHA、workflow run ID、5 个文件的 SHA-256。

## 6. 决定（Allen，2026-12-03）

- **D1** stable 的 GitHub Release、R2 与 PyPI 使用同一批不带 `+g<sha7>` 的 wheel，三处字节一致。
  stable 的来源已由 `v*` tag 唯一确定，`+g` 只对 nightly 和 internal 有区分作用。
  安装器、`SHA256SUMS` 解析和升级逻辑须接受 stable 文件名中没有 `+g` 段。
- **D2** PyPI publisher 的 Environment 从 `(Any)` 改为 `pypi`。GitHub 上建立同名 environment，
  设置负责人为必需审批人；`pypi-publish.yml` 的上传 job 声明 `environment: pypi`。
  这样只有经过审批的 job 能换取上传凭证。PyPI 的 trusted publisher 不能编辑，只能新增绑定 `pypi`
  的 publisher，再删除 `(Any)` 那个。2026-12-03 已完成：负责人建好 environment 并替换了 publisher，
  工作流声明见 [Hyprial/mobe#153](https://github.com/Hyprial/mobe/pull/153)（合入前 `dev` 上的工作流无法上传）。
- **D3** 从 PyPI 安装的用户没有安装器写下的 `install.json` 回执。`mobe daemon upgrade` 与自动升级
  遇到这类安装时只提示 `uv tool upgrade mobe`，不自行切换到 R2 轨道。
- **O4**（仍待定）第一个正式版本号，随改名设计的 Q3（破坏性版本号）决定。

## 7. 实施清单

- [ ] 改名合入（`hyprial` → `mobe`，`HYPRIAL_TRACK` → `MOBE_TRACK`）。
- [ ] GitHub 上重建分平台 wheel 构建工作流（5 个原生 runner + manylinux2014 镜像）；stable 构建不加 `+g`（D1）。
- [ ] GitHub 上重建 `release-tag` 与 stable Release 发布（原工作流在已归档的 Forgejo 上）。
- [ ] 安装器、`SHA256SUMS` 解析与升级逻辑接受不带 `+g` 的 stable 文件名，并有测试（D1）。
- [ ] `pypi-publish.yml` 增加 `target: release`，实现第 4 节的下载校验与冒烟。
- [ ] 升级逻辑识别 PyPI 安装并只提示 `uv tool upgrade mobe`，并有测试（D3）。
- [x] D2：GitHub environment `pypi`、PyPI publisher 替换（负责人，2026-12-03）；工作流声明见 #153。
- [ ] `release-rules.md` 与 `wheel-distribution.md` 写入 PyPI 入口与一致性规则。
- [ ] 第一个正式版本：先 dry-run，再审批上传，并按第 5 节记录。

## 8. 交接给后续 session

- 本文 D1–D3 已定，实现前不必再问。O4 未定：实现不依赖它，但第一次正式上传前必须定。
- 开工前检查改名是否已合入 `dev`（[Hyprial/mobe#152](https://github.com/Hyprial/mobe/pull/152)）。
  未合入时只能做与名字无关的部分，不要用 `hyprial` 名字写新的发布代码。
- D2 已完成。session 的 `gh api` 不能读写 environments；需要改 environment 时交给负责人。
- 占位包 `mobe 0.0.0` 已于 2026-12-03 上传（run `47131650153`，记录见 `release-rules.md` 的 PyPI 小节），
  `target: placeholder` 保留以备复查，不再上传。
