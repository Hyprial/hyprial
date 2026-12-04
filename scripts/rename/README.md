# hyprial → mobe 改名工具：使用说明

把仓库里的产品名 `hyprial`（含更早的 `harness-bridge`）改成 `mobe`，并防止旧名回流。
决定与依据见[改名设计记录](../../docs/design/product-rename-mobe-2026-12-03.md)；
两者冲突时以设计记录为准。本文件原名是一份执行任务书，改名完成后改写为使用说明（任务书自身的要求）。

本目录在改名中排除自身：工具、清单与本文保留原名和旧名，否则下一次运行就无从对照。

## 它做什么

`scripts/rename/rename.py` 只读写它所在的 git 工作树，不联网、不安装、不起服务。`apply` 按固定顺序执行：

1. **移动路径**：目录与文件名里的旧名换成新名（`src/hyprial` → `src/mobe` 等，清单的 `directory_moves`）。
2. **Python import**：用 `scripts/refactor` 已钉住的 LibCST 1.9.0 做前缀改名。
3. **按规则替换文本**：顺序固定，更具体的规则先执行。公司标识（域名、反向域名前缀、GitHub 组织、
   Forgejo 历史引用等）先遮住，替换完再还原。
4. **残留报告**：每一处不在保护范围内、也不在排除路径里的旧名，写明文件、行、列与上下文。

锁文件不由本工具改写：`apply` 之后用各自的工具重新生成（`uv lock`、`cargo generate-lockfile`、
`npm install --package-lock-only`、`go mod tidy`）。

## 前提

- PATH 上有 `uv`。工具自己用 `uv run --no-project --python 3.12 --with libcst==1.9.0` 调 LibCST，
  不需要预先安装任何东西，也不改动项目的依赖与锁。
- 在仓库根目录运行，或用 `--root <仓库路径>`。`--manifest`、`--report`、`--allowlist` 的相对路径
  按当前目录解析，建议写绝对路径。

## 命令

| 命令 | 作用 | 是否写文件 |
|---|---|---|
| `plan` | 量当前树，把每条规则的实际匹配数与清单比较，报告撞名 | 否 |
| `apply` | 计数与清单一致、无撞名后执行改名 | 是（工作树 + 残留报告） |
| `check` | 证明已改名的树没有待移动、待改写与残留 | 只写残留报告 |
| `allowlist` | 生成防回流门的白名单 | 只写白名单文件 |

```sh
uv run --no-project --python 3.12 python scripts/rename/rename.py <命令>
```

常用选项：

- `--manifest <路径>`：清单文件，默认 `scripts/rename/rename_manifest.json`。
  **不想改动已提交清单的分支必须把它指到别处。**
- `--accept-counts`（只对 `plan`）：不比较计数，而是把当前树的计数写成新的预期；
  记录量的是哪棵树（`measured_on`）。树里有撞名时拒绝。
- `--report <路径>`：残留报告，默认 `rename-report.json`（在工作目录下，不要提交）。
- `--verbose`（只对 `check`）：逐条打印残留。
- `--allowlist <路径>`（只对 `allowlist`）：白名单的输出位置，默认 `scripts/verify/mobe_rename_allowlist.json`。

## 在途分支怎么跑

一个在改名之前切出、还没改名的分支，先在自己身上跑一遍改名，再合并 `dev`。
两侧对同一个旧标识做了相同的改名，产品代码由 git 自动合并。

**顺序：取工具 → plan → 在私有清单上重测 → apply → check → 提交 → 合并 dev → 冲突取 dev 侧 → 再查一次。**

```sh
DEV=origin/dev   # 已含改名的 dev；先 git fetch origin dev

# 1. 取工具，只取 scripts/rename/。改名之前切出的分支里没有它。
#    不要合并整个 dev 来拿工具：那会带着几千个“一边旧名、一边新名”的冲突。
git restore --source="$DEV" -- scripts/rename/

# 2. 用已提交的清单量一遍。在途分支多出的旧名会让计数不符，
#    这一步预期以退出码 1 结束并列出 MISMATCH。它不改任何文件。
uv run --no-project --python 3.12 python scripts/rename/rename.py plan

# 3. 在一份私有清单上重测。不要改仓库里的 scripts/rename/rename_manifest.json：
#    它记录的是 dev 被改名时的计数，别人还要用它。
#    路径放在仓库之外。不要放进 .git/：worktree 里 .git 是文件，不是目录。
MANIFEST="$(mktemp -d)/rename-inflight-manifest.json"
uv run --no-project --python 3.12 python scripts/rename/rename.py plan \
  --accept-counts --manifest "$MANIFEST"

# 4. 用私有清单执行改名，然后确认终态。
uv run --no-project --python 3.12 python scripts/rename/rename.py apply --manifest "$MANIFEST"
uv run --no-project --python 3.12 python scripts/rename/rename.py check
#    check 应输出 "pending moves 0, pending rewrites 0, residues 0"，退出码 0。

# 5. 提交改名结果。与你的功能改动分开提交，便于审阅。
#    scripts/rename/ 下的文件原样来自 dev，不要改。

# 6. 合并 dev。冲突先看一眼清单，属于下面「冲突取 dev 侧」列出的那些就取 dev 侧。
git merge "$DEV"
git diff --name-only --diff-filter=U            # 冲突清单
git diff --name-only --diff-filter=U | xargs -r git checkout --theirs --
git diff --name-only --diff-filter=U | xargs -r git add --
git commit                                      # 有冲突时在这里完成合并提交；没有冲突时 merge 已自行提交，这一步无事可做

# 7. 合并之后不要重跑 apply：树已是终态，计数比较没有意义。用这两条查残留。
uv run --no-project --python 3.12 python scripts/rename/rename.py check
uv run --no-project --python 3.12 python scripts/verify/check_mobe_merge_residuals.py
```

**冲突取 dev 侧。** 实测（2026-12-03）：在 `0ca475467e` 的副本上加一个带旧名的功能，按上面走完再合并
`a2609d2e52`，51 个文件自动合并，13 个冲突——`CHANGELOG.md`、`GLOSSARY.md`、`README.md`、
`docs/i18n/README.zh-CN.md`、`contract/daemon-request/openapi.json`、重录的 golden、
以及残留门和它的测试。它们都是 dev 在改名**之后**做的手修与重录，在途分支上只有机械改名，
所以取 dev 侧就是保留手修。13 个文件全部取 dev 侧后：`check` 残留 0，残留门通过，在途功能完好。

这次演练的在途分支只**新增**了文件，没有修改既有的产品文件。真实分支改过的既有文件，
两侧都只是被机械改名时 git 自动合并；dev 后来又改了同一处时才是真冲突，
那与改名无关，照常判断哪一侧对，不要一律取 dev 侧。

实测记录（同一次演练）：

| 步骤 | 结果 |
|---|---|
| 取工具后 `plan`（已提交清单） | 退出码 1：`MISMATCH env_upper: expected 5495, actual 5497`、`MISMATCH identifier_lower: expected 48527, actual 48529` |
| `plan --accept-counts --manifest <私有>` | 退出码 0，已提交清单未被触碰 |
| `apply --manifest <私有>` | 退出码 0：moved 2022 files，LibCST transformed 5762 of 5762，rewrote 3252 files，residues 0 |
| `check` | 退出码 0 |
| 再跑一次 `apply` | 退出码 0：`nothing to rename … already carries the new name` |
| 合并改名后的 dev，冲突取 dev 侧 | 13 个冲突文件，全部取 dev 侧后 `check` 残留 0、残留门通过 |

注意：

- **空目录。** 被移走的旧目录若被移动清空，工具会删掉它。里面还有文件（未跟踪的 `__pycache__`、
  本地构建产物）时不动：工具不删它没放进去的东西。`apply` 之后 `ls src` 看一眼，旧目录还在就说明
  里面有未跟踪的文件，由你决定。
- 清单里“工具的描述”（规则、保护模式、排除路径、移动）必须等于当前代码导出的描述，
  否则 `apply` 以退出码 5 拒绝、`plan` 报 `STALE <段落>`。改了 `scripts/rename/impl/` 里任何影响描述的东西，
  就要在**未改名**的树上重新 `plan --accept-counts` 并提交新清单。
- **白名单不要手改。** 在途分支带进来的旧名（新文件、新标识）要么改成新名，要么进已知问题；
  `allowlist` 只在改名已完整、树里没有保护范围之外的旧名时才肯生成。合并 dev 之后，白名单
  （`scripts/verify/mobe_rename_allowlist.json`）以 dev 的为准：在途分支没有带来新的受保护旧名时，
  不需要重新生成，残留门会拦下手改。

## 重放 `core` 目录迁移

目录迁移与产品改名是两次独立操作。`core_layout.json` 是旧 Python 模块前缀到新前缀的映射，最长前缀优先；`core_layout.py` 用 Git 跟踪的路径计算移动，用 LibCST 重定位相对 import，然后改写模块名和源码路径引用。已有目标文件时直接拒绝；不会移动未跟踪文件，不改证据、发布历史或锁文件。四个旧深模块的公共面仍是转发层，不能用作新代码的归属依据。

在途分支先在自己的干净工作树重放，再合并含迁移的 `origin/dev`：

```sh
git fetch origin dev
git restore --source=origin/dev -- scripts/rename/core_layout.py scripts/rename/core_layout.json
uv run --no-project --python 3.12 --with libcst==1.9.0 python scripts/rename/core_layout.py plan > /tmp/core-layout-plan.json
uv run --no-project --python 3.12 --with libcst==1.9.0 python scripts/rename/core_layout.py apply
uv run --no-project --python 3.12 --with libcst==1.9.0 python scripts/rename/core_layout.py plan
```

检查第一份计划的目标与撞名。最后一份计划应为空。把机械搬迁单独提交，再 `git merge origin/dev`。对相同搬迁引起的冲突取 dev 侧（`git checkout --theirs -- <路径>`），并核实在途功能改动未丢；有业务改动的真冲突按新位置恢复该改动，不整批覆盖。合并后重新生成受影响的 OpenAPI、GUI client、CLI surface 快照等产物，跑焦点测试与源码编译，不沿用旧路径产物。没有依赖变化时不改锁文件。

## 清单：`rename_manifest.json`

机器可读，由 `plan --accept-counts` 生成，不要手工编辑。内容：

- `rules`、`pre_rules`：规则表与前置规则（Go 模块路径、OIDC issuer）。
- `expected_counts`：每条规则在**被改名的那棵树**上（移动与 LibCST 之前）的匹配数。
  `apply` 只在计数完全相等时才动手。
- `directory_moves`、`excluded_paths`、`protected_patterns`：移动、排除路径、保护模式。
- `identifier_check`：撞名检查的范围与不报告的名字（`mobe`、`Mobe`、`MOBE` 是所有拼写的落点）。
- `judgements`：每项人工判定——依据的原话、判成什么、它的保护在被测树上留下了多少处旧名。

改名的两步是两个提交：`381cced596` 是工具与清单，`e9f0f8758e` 是在 `0ca475467e` 上运行它的结果。
清单最后一次重测在 `0ca475467e` 上（`a2609d2e52`），那棵树就是实际被改名的树。

## 防回流门

`scripts/verify/check_mobe_merge_residuals.py` 在 CI 的 `static` job 里运行（`.github/workflows/gate.yml`），
只依赖标准库，不导入本工具，也不认识任何规则。它读 `scripts/verify/mobe_rename_allowlist.json`：

- `files`：整文件豁免，每条带理由（本目录、设计记录、品牌资源、只追加的证据、归档材料、SHA 钉住的快照）。
- `spans`：按文件与拼写记录的旧名**精确个数**，以及保护它的类别。
- `released`：`CHANGELOG.md` 已发布段落里的旧名个数，按位置保留，不改写。

以下情况都会让门失败：白名单以外的旧名；某处旧名**多于**记录的个数；**少于**记录的个数
（过时的条目会掩盖下一处）；锁文件里的旧名；白名单自己列出自己。

白名单只减不增：`--base-ref <ref>` 给出基线分支时，每个条目都必须已在基线的白名单里且计数不低。
CI 取 pull request 的 base 提交或 push 移动前的提交，按完整 SHA 取到浅克隆里再比较。
基线没有白名单时记为 `absent(first seed)` 并通过；给了基线却取不到则失败。

本地运行：

```sh
uv run --no-project --python 3.12 python scripts/verify/check_mobe_merge_residuals.py
uv run --no-project --python 3.12 python scripts/verify/check_mobe_merge_residuals.py --base-ref origin/dev
```

退出码与摘要行里的 `residues=`、`failures=`、`base_allowlist=` 一并报告。

## 退出码（`rename.py`）

| 码 | 含义 | 写了什么 |
|---|---|---|
| 0 | 完成；或树已是终态（`apply` 报 `nothing to rename`） | 无 |
| 1 | `plan`：计数不符、撞名或清单过期；`check`：仍有待办或残留；`allowlist`：树还没准备好 | 只写报告 |
| 2 | `apply`：计数与清单不符 | 无 |
| 3 | `apply`：改名后的路径与现有路径相撞 | 无 |
| 4 | `apply`：两个标识会变成同一个新名字 | 无 |
| 5 | `apply`：清单描述的是另一个版本的工具 | 无 |

退出码 2–5 都在写第一个字节之前。

## 残留报告

`check` 与 `apply` 写 `rename-report.json`：`tree`（HEAD）、`moves`、`rewritten_files`、`scanned_files`、
`rule_counts` 与 `residues`（路径、行、列、旧名、上下文）。
改名本身的残留报告：白名单（`allowlist`）就是它——每一处保留下来的旧名都在 `spans` 或 `released` 里，
带文件、拼写、个数与保护类别。它不提交到仓库。
