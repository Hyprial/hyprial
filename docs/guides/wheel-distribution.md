# Wheel 分发链路

GitHub Actions 将一个固定提交构建为五个原生 wheel。stable 的 GitHub Release、R2 与 PyPI 复用同一批文件；nightly/internal 使用带提交戳的版本。操作顺序及已完成运行见[发布规则](release-rules.md)。

## Public one-line install

macOS (arm64/x86_64) and Linux (x86_64/aarch64):

```sh
curl -fsSL https://dl.hyprial.com/install.sh | sh
```

Windows amd64, from PowerShell:

```powershell
irm https://dl.hyprial.com/install.ps1 | iex
```

The default track is `stable`. Select another track explicitly:

```sh
curl -fsSL https://dl.hyprial.com/install.sh | MOBE_TRACK=nightly sh
```

```powershell
$env:MOBE_TRACK = 'nightly'; irm https://dl.hyprial.com/install.ps1 | iex
```

Only `stable`, `nightly`, and `internal` are accepted. Stable follows formal
releases; nightly is E2E-passed or follows stable; internal follows dev. The scripts
contain no package version pin. They fetch `wheel/<track>/SHA256SUMS`, require
exactly one platform match, and verify SHA-256 before `uv tool install --force`.
Missing manifests (including an unpopulated track), ambiguous matches, bad hashes
and failed installs stop the script. There is no source or alternate-track fallback.
The current wheel tags require macOS 13+ or glibc-based Linux; Windows uses amd64.

If uv is absent, the script first prints its official installer URL and target
folder, then bootstraps uv from `astral.sh`. The target is `UV_INSTALL_DIR`, or
`~/.local/bin` by default. `UV_UNMANAGED_INSTALL` avoids modifying shell profiles.
Re-running replaces the tool environment, even if a different version is installed;
it does not restart a running daemon. `uv tool list` must confirm the selected
version. A schema:1 receipt is written to
`${XDG_CONFIG_HOME:-$HOME/.config}/mobe/install.json` (same convention on Windows).
If needed, run `uv tool update-shell` and open a new terminal to expose the CLI.
The last output line is `Next: run "mobe init", then "mobe login".`; the
scripts only print it and never execute either command (`init` starts the daemon and may register
a service; `login` opens a browser).

`MOBE_DL_BASE` is an isolated-test override, not a production mirror selector.
Changing it changes the trusted source of both the manifest and wheels. SHA-256
checks consistency with that source; it is not an independent release signature.
The public script itself can also be downloaded and inspected before execution;
its companion `.sha256` object contains the script hash.

## 从 PyPI 安装 stable

正式上传后可执行 `uv tool install mobe==0.5.5.5`。使用 `mobe version --json` 查看完整的 `packageVersion`。索引安装由 uv 管理；手动和自动升级都会提示 `uv tool upgrade mobe`。

## Direct R2 publication and drift check

`release-install-scripts.yml` runs on relevant `dev` changes and manual `dev` dispatches.
It generates and uploads only `install.sh`, `install.sh.sha256`, `install.ps1`,
and `install.ps1.sha256`, each script before its checksum. The final drift check runs after a write attempt even if publication failed; it compares anonymous public reads
with the checkout bytes. The drift command needs no R2 credentials:

```sh
uv run --no-project --python 3.12 python scripts/ci/publish_installers.py --check
```

Checkout still uses the CI job's repository token; the drift HTTP requests are
unsigned. A mismatch or inaccessible object fails with `dl out of sync with repo`.
No periodic schedule is configured; use an explicit dev dispatch for a fresh check.

`wheel-release.yml` calls `publish_wheels.py` after downloading and validating the staged dry-run files, before attaching the same files to the GitHub track Release. It rejects
incomplete, mixed-version, duplicate-platform or bad-hash sets before touching R2.
Publication requires `--source-sha` (the full immutable build commit). Before any
upload and immediately before each manifest PUT attempt, including retries, the
publisher resolves the track's peeled commit from source remote `origin`. Missing,
unreadable or superseded refs fail closed; mismatch reports
`stale run: <track> now at <sha>`. No local tag or GitHub mirror is used as authority.
A mid-run move can leave candidate wheels, but the stale run does not switch SUMS.
These checks are not an atomic Git-ref/R2 transaction; a move after the final
check remains a race window.

Each of the five wheels is uploaded and read back anonymously before
`wheel/<track>/SHA256SUMS` is uploaded and verified. Old wheels remain available;
there is no automatic deletion. This replaces infra-ops' GitHub-to-R2 wheel mirror
as the normal publication path. Until the new CI succeeds for a track, that track
can still be absent and installation must fail rather than choose another track.

Both lanes use `scripts/ci/r2_upload.py` (stdlib SigV4) and the existing CI secrets
`R2_ENDPOINT`, `R2_BUCKET`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`. Missing values
fail with `R2 credentials not configured`. No credentials enter argv, logs or files.
Objects use `Cache-Control: max-age=60, must-revalidate`; shell scripts use
`text/x-shellscript`, PowerShell/checksums use `text/plain`.

A paginated full-bucket ListObjectsV2 snapshot precedes and follows every upload
attempt, including partial failures. The guard compares keys, ETags and sizes;
only the four installer keys, or the current `wheel/<track>/` prefix, may change.
This is detection, not a bucket transaction: concurrent writers outside the scope
also fail the guard, and failures do not roll back uploaded objects. Do not run
concurrent publication lanes if a clean guard result is required. Rerun after
resolving the cause. Each request has a 15-second socket timeout and at most three
attempts (10s/60s delays); workflow deadlines bound the full job. Public read-back
uses fresh unsigned requests and checks exact bytes, not S3 ETags as SHA-256.

Real R2 publication and real installations on each OS require separate acceptance;
local S3/uv fixtures do not establish those results.

## 版本、构建与发布

- 指定 `MOBE_RELEASE_TRACK=stable` 构建时，版本来自候选树的 VERSION。nightly/internal 保留 `+g<sha7>`。每个 wheel 的内置清单还包含完整提交 SHA。
- `wheel-release.yml` 分别在 macOS arm64、macOS x86_64、Linux x86_64、Linux aarch64、Windows amd64 宿主运行。Linux 的原生模块在对应架构的 manylinux2014 镜像构建，审计 GLIBC ≤ 2.17 及动态库依赖。macOS 两架构均使用 13.0 部署目标。
- stable dry-run 产生五个 `cp312-abi3` wheel。聚合 job 校验原生载荷、平台、版本、公开 sourceRemote、完整 sourceCommit 和摘要。正式 writer 通过演练 run ID 与 attempt 选择这套产物，依次发布到 R2 和 stable Release，最后切换各自的清单。安装器继续支持历史轨道上的 `py3-none`。
- PyPI 独立审批；上传前从已发布的 stable Release 再取这五份文件。上传目标只接收 wheel。匿名公网比对与 Windows、Linux、macOS 安装结果随版本留档。

### GUI source remote（2026-11-16）

wheel 内 `mobe/_gui/release.json` 记录 `sourceCommit` 与 `sourceRemote`，已安装的
`mobe gui dev` 用它取精确提交，`mobe gui --json` 也会打印 `source_remote`。
checkout 构建默认记录 `remote.origin.url`，内网构建者因此会把内网地址写进 wheel。

- 发布构建设置 `MOBE_BUILD_SOURCE_REMOTE=https://github.com/Hyprial/mobe.git`
  （`wheel-release.yml` 的构建步骤已设置）。钩子只接受这一个值
  （`PUBLIC_SOURCE_REMOTE`，`src/mobe/gui/install/resources.py`）；
  空值、带凭据或其他值是构建错误；在无 `.git` 的快照树上设置同样是构建错误，因为
  快照由 `gui/gui-source.json` 的 stamp 决定（其 remote 即 `github_publish.py` 的
  `DEFAULT_TARGET_REMOTE`，测试钉成同值）。`sourceCommit` 不受影响。
- 本地构建（含 `scripts/build/build-wheel.sh`）不设置：记录 checkout remote，保证内部
  开发者的 `mobe gui dev` 可用，钩子在 stderr 打印“仅限本地使用、不得分发”的 notice。
- 发布守卫：`scripts/ci/wheel_source_remote.py` 在 `verify_tailcat_wheels.py`、
  `publish_wheels.py` 与 `attach_wheel_assets.py` 中检查 wheel 的 `release.json`，
  `sourceRemote` 不是公开地址即拒绝发布/附加。
- 已决定的行为（2026-11-16）：发布 wheel 不支持 `mobe gui dev`。清单的 `sourceCommit` 指向构建所用的 GitHub 提交。清单 `sourceRemote` 为公开地址且未给
  `--gui-home`、`MOBE_DEV_GUI_HOME`、也无可验证源 checkout 时，`gui dev` 在任何拉取或受管缓存
  操作之前（本地源 checkout 探测仍先执行，checkout 保持优先）以 `INVALID_ARGUMENT` 拒绝，提示“发布版不含 GUI 源码，请在源 checkout 运行或传
  `--gui-home <path>`；`mobe gui` 可用”。清单为其他 remote 的内部/本地构建行为不变。
  本条变更不改 `sourceCommit`。

<a id="native-engine"></a>
### 原生 actor 引擎阶段（actor-rustify 线）

Hatch hook（`src/mobe/gui_build_hook.py`）在 tailcat 与 GUI 之后运行 native 阶段，
逻辑在 `src/mobe/cli/packaging/native_engine.py`
（[构建/分发 ADR](../design/actor-rustify-build-distribution-adr-2026-10-24.md) 第 3 节，模块路径按 HQ R5）：

- wheel：执行 `cargo build --release --locked --manifest-path crates/Cargo.toml -p mobe-py --features extension-module`，
  `PYO3_PYTHON` 为构建解释器 `sys.executable` 的绝对路径（`os.path.abspath`，不做 realpath；editable 路径另见下文），`RUSTUP_TOOLCHAIN` 默认 `1.93.1`
  （调用方自设的值优先；`MOBE_CARGO` 可指定 cargo）。产物在临时构建目录中审计（ELF 不得
  `DT_NEEDED` libpython）、由构建解释器导入并要求 `ENGINE_ABI_VERSION == 1`，再 force_include 为
  `mobe/_core/actors.abi3.so`（Windows `mobe/_core/actors.pyd`），wheel 标签为 `cp312-abi3-<plat>`，
  `<plat>` 沿用 tailcat 目标表。
- macOS：`macosx_13_0_<arch>` 标签把 `MACOSX_DEPLOYMENT_TARGET` 固定为 `13.0`（覆盖继承值）。
- 可复现：经 `CARGO_ENCODED_RUSTFLAGS` 追加 `--remap-path-prefix=<源码根>=/src` 与
  `--remap-path-prefix=<CARGO_HOME>=/cargo`（调用方的 `CARGO_ENCODED_RUSTFLAGS`/`RUSTFLAGS` 保留在前；
  配置文件里的 `build.rustflags` 因此不再生效），hook 在 stderr 打印模块 SHA-256。同一 commit 在不同
  源码根、`CARGO_HOME`、target 目录下构建出的模块逐字节一致。
- glibc 底线：模块需要的 glibc 高于 `manylinux_2_17` 时（例如在 Ubuntu 24.04 主机上构建需要
  `GLIBC_2.34`），构建按 ADR 失败（不贴虚假的 2_17 标签，也不偷偷提高底线）；发布 wheel 必须在
  manylinux2014 镜像内构建（`scripts/build/manylinux_native_evidence.sh`）。仅本地开发可显式设
  `MOBE_BUILD_ALLOW_GLIBC_RAISE=1`（只认值 `1`）得到如实标为 `manylinux_2_34_x86_64` 的 wheel，
  hook 在 stderr 声明它不得发布。
- 只为构建主机构建：`MOBE_TAILCAT_TARGET` 指向其他平台时 native 阶段失败（尚无交叉构建矩阵）。
- worker 精简 wheel（`MOBE_BUILD_WORKER_WHEEL=1`）保留 native 阶段，只省 GUI 与 sidecar。
- sdist 按 Hatch 默认携带 `crates/`（排除 `crates/target*` 与开发暂存模块），hook 校验 manifest 与 lockfile 存在。
- editable（`uv sync`）默认不编译：若 `src/mobe/_core/actors.abi3.so`（Windows 为 `actors.pyd`）已暂存，按
  `actors.stamp.json`（`scripts/build/build_native_engine.sh` 写入的 crates/ 摘要与模块 SHA-256）和
  ABI 版本校验，过期/不符即失败；错误信息提示用 `MOBE_BUILD_NATIVE=1 uv sync` 或该脚本重建；未暂存只提示。
  源码开发者可显式设置 `MOBE_BUILD_NATIVE=1`，让 hook 在进程内调用 `native_editable.build_editable`（不再执行 `.sh`，KP-135），自动构建缺失或过期的本机模块后再校验；`scripts/build/build_native_engine.sh` 的默认路径委托给同一个 `native_editable.py build`，`--free-threaded` 仍只在脚本里。debug 或 free-threaded 解释器会明确报错，不暂存。
  editable 路径的 `PYO3_PYTHON` 是稳定 realpath（优先 `sys._base_executable`，避免一次性 uv build 路径）；
  wheel 路径不变，仍用 `sys.executable` 的绝对路径。
  摘要只覆盖 cargo 输入（`Cargo.toml`、`Cargo.lock`、`*.rs`，不含顶层 `crates/target*`）；`pyproject.toml`
  的 `[tool.uv] cache-keys` 覆盖同一组输入、暂存模块/stamp、开关与 `scripts/build/native-engine.epoch`，
  所以改动 Rust 源、替换模块或切换开关后 `uv sync` 会重跑相应流程。
- 删除暂存模块后的重建：uv 在 hook 运行前记录 cache key 状态，并把所有匹配文件归约为最新 mtime。
  只监视暂存模块时，首次构建后删除它（`rm -rf src/mobe/_core`、`git clean -fdX -e .venv`）会回到
  “无模块”的已记录状态，`uv sync` 只打印 `Checked`，模块永久缺失。opt-in hook 因此在构建前触碰
  已跟踪的 `scripts/build/native-engine.epoch`（只改 mtime，不改内容，`git status` 不变），暂存文件
  比它新；删除后 epoch 成为最新被监视文件，这个值之前从未被记录，下一次 `uv sync` 会重跑 hook 并重建。
  修复前已经卡在 `Checked` 的环境，一次性恢复：`MOBE_BUILD_NATIVE=1 uv sync --reinstall-package mobe`。
  运行时 `mobe._core.actors` 不可导入的错误信息也给出该命令。
- `MOBE_BUILD_NATIVE` 只接受值 `1`；`0`、`true`、`yes` 等值会在安装阶段拒绝，和
  `MOBE_BUILD_SKIP_NATIVE=1` 同时设置也拒绝。首次构建的详细输出使用 `uv sync -v` 查看；长期开发
  可以执行 `export MOBE_BUILD_NATIVE=1`。脚本不猜 target 目录：它让 cargo 输出
  `--message-format=json`，从 `compiler-artifact` 取 cdylib 路径（与 wheel 路径共用
  `native_engine.library_from_messages`），所以 `CARGO_TARGET_DIR`、`CARGO_BUILD_TARGET_DIR` 与
  `.cargo/config.toml` 的 `build.target-dir` 都生效，`crates/target` 中的旧库不会被暂存。
- 没有 rustup 或固定版本 Rust：wheel 路径的错误信息指出 Rust 1.93.1、`MOBE_CARGO` 与退出开关；
  editable 脚本的错误信息包含 `rustup toolchain install 1.93.1`，并说明不设 `MOBE_BUILD_NATIVE`
  即可跳过 native 构建。脚本不读取 `MOBE_CARGO`（只有 wheel 路径使用它）。显式退出开关
  `MOBE_BUILD_SKIP_NATIVE=1`（只认值 `1`）构建不含 native 引擎的 wheel 并在 stderr 警告；这种 wheel
  不得发布。`MOBE_TAILCAT_ALLOW_MISSING` 不是 native 退出开关。

## 旧版发布审计

以下记录保留早期实验的版本和来源；当前发布入口、分发位置和凭据范围以上文为准。

### 0.5.4 `g14e3281` 的来源审计

已验证:`14e3281a392fa5ccfad2bb1f5926888dab18cef4` 是 2026-10-18 的
GitHub snapshot commit,其 commit message 记录原仓 source 为
`c5e0598ea2d662aceb2cc36e5ba3539d438f69b1`,并存在本地保留的
`wheel-probe-1792457744` tag;当前五个 internal wheel 的版本戳正是
`0.5.4+g14e3281`。同时,自动 attach 脚本到 2026-10-20 的 `b045b51c0`
才加入,且加入后的 workflow 只允许 `stable|nightly`,所以这些文件**不是**
当前 `wheel-release → github-publish attach` 自动路径产生。由 `wheel-probe`
命名与时间只能推断它们来自一次以公网 snapshot 为源的人工/probe 构建与
上传;仓库历史没有保存具体命令或 run id,不得把这一点写成已验证自动发布。
本次改动用显式 internal dispatch 取代该不可复现路径。

## 实验规程(不污染正式版本空间)

- 实验 wheel 一律 `0.0.x+<试验标记>` 版本(如 `0.0.1+spike1.g<hash>`),
  与正式 `X.Y.Z+g<hash>` 空间无交集。
- 实验包用完即删。**删除注意**:pypi 包版本含 `+`,curl 手拼 URL 的
  `+`/`%2B` 均会 404;用 `tea api --method DELETE
  /packages/HyprialOS/pypi/mobe/<version>` 让客户端正确转义
  (2026-08-20 spike 实证)。
- 删后核验 `.../pypi/simple/mobe/` 复空。

## Spike 判据存档(2026-08-20)

- 实验包 `mobe-0.0.1+spike1.g8cd97b4`(dev @ 8cd97b4)上传/装回/删除全通;
- registry 版本字符串 `0.0.1+spike1.g8cd97b4` 一字未动;
- 装回用隔离 venv + 精确 pin,命中 Forgejo(实验版 PyPI 不存在,回落
  会直接 unsatisfiable,判据天然自证无假绿);
- 上传前置:发布账号须在具 packages write 的 team 内(否则 401
  reqPackageAccess)——不只 CI,手工上传同样需要。

## Open question(留 Allen 裁定)

正式发版的不可变 `vX.Y.Z` tag + release 对象是否另开一条 wheel 发布轨
(如在过滤中加 `v*` 或单独 workflow)?当前 `wheel-release.yml` 只服务
nightly/stable 轨;`v*` 不在其过滤内,up-gate 侧 `e2e-macos-isolated.yml` 的 `v*` 闸与
本链路面无交集。
