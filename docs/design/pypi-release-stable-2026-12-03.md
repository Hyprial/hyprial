# PyPI 正式发版：只发 stable（2026-12-03，WIP）

状态：WIP 设计，待负责人确认第 6 节的开放问题。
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

- PyPI 版本号等于 `v<VERSION>` 的 `X.Y.Z`，不带 `+g<sha7>`。来源 SHA 写进 wheel 内置的
  `_gui/release.json`（`sourceCommit`），并记录在发布记录里。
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
2. 从该 tag 的提交构建 5 个平台 wheel。复用 GitHub 上重建的分平台 wheel 构建工作流
   （reusable workflow），并选择不加 local 段的版本样式。
3. 检查：恰好 5 个文件，平台标签属于上述闭集，METADATA 版本等于 `X.Y.Z`，
   `release.json` 的 `sourceCommit` 等于 tag 的提交，不存在 sdist。
4. 冒烟：每个平台在原生 runner 上新建 venv，安装 wheel，运行 `mobe --version`。
   测试 home 指向临时目录，不读取任何用户配置。
5. 上传 job 使用 GitHub environment `pypi`，需要负责人审批，权限为 `id-token: write`，
   用 `uv publish --trusted-publishing always` 上传。

## 5. 与现有规则的关系

- `release-rules.md` 第 3 节要求 Forgejo、GitHub 与 R2 三方 wheel 一致。Forgejo 已归档。
  PyPI 的 wheel 版本字符串与 R2 不同（没有 `+g<sha7>`），所以字节一定不同。
  一致性改为：同一来源 SHA，同一平台闭集，`release.json` 的 `sourceCommit` 相同。
  见开放问题 O1。
- PyPI 版本不可覆盖。上传失败可以重试同一批文件，内容有误只能 yank 并发布新的补丁版本。
- 发布记录增加 PyPI 一行：版本、来源 SHA、workflow run ID、5 个文件的 SHA-256。

## 6. 开放问题（待负责人决定）

- **O1** stable 的 R2/GitHub wheel 是否也改为不带 `+g<sha7>`，使 PyPI 与 R2 的 stable 字节完全一致？
  建议：改。stable 的来源已由 `v*` tag 唯一确定，`+g` 只对 nightly 和 internal 有区分作用。
- **O2** PyPI publisher 目前的 Environment 是 `(Any)`。建议在 PyPI 端改为 `pypi`，同时在 GitHub
  建立同名 environment，并设置必需审批人。这样只有经过审批的 job 能换取上传凭证。
- **O3** PyPI 安装的用户没有安装器写下的 `install.json` 回执。`mobe daemon upgrade` 或自动升级遇到
  这类安装时，建议只提示 `uv tool upgrade mobe`，不自行切换到 R2 轨道。
- **O4** 第一个正式版本号由改名设计的 Q3（破坏性版本号）决定。

## 7. 实施清单

- [ ] 改名合入（`hyprial` → `mobe`，`HYPRIAL_TRACK` → `MOBE_TRACK`）。
- [ ] GitHub 上重建分平台 wheel 构建工作流（5 个原生 runner + manylinux2014 镜像），增加版本样式输入。
- [ ] GitHub 上重建 `release-tag` 与 stable Release 发布（原工作流在已归档的 Forgejo 上）。
- [ ] `pypi-publish.yml` 增加 `target: release`，实现第 4 节的检查与冒烟。
- [ ] 负责人完成 O2：GitHub environment `pypi` 与 PyPI publisher 的 environment 设置。
- [ ] `release-rules.md` 与 `wheel-distribution.md` 写入 PyPI 入口与一致性规则。
- [ ] 第一个正式版本：先 dry-run，再审批上传，并按第 5 节记录。
