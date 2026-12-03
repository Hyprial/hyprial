# macOS 手动签名参考代码（存档记录）

记录 PR #76（内部编号 `#2907`，2026-11-17）的去向。代码不合入 dev，保留在分支
`wip/shell-signing-reference`（提交 `5d8f4d8884`）。本页说明它是什么、为什么不合入，以及其中仍有价值的实测结果。

## 它是什么

2026-11-17，签名与公证按负责人的决定推迟到 GUI 改造完成后再规划。当时已写的手动签名工作从一台 Mac 的本地分支推到远端存档，避免丢失：

| 内容 | 状态 |
|---|---|
| `packaging/clients/sign_release.py` | 只是旧的临时 keychain 脚本改了名字，新的手动签名流程没有实现；迁往 GitHub 时未能应用，分支里没有这个文件 |
| `test_sign_release_flow.py`、`test_sign_release_macos.py` | 先写的测试，描述手动签名命令应有的行为，存档时是红的 |
| `placeholder_keychain.py`、`test_placeholder_keychain.py` | 仅供测试的占位证书与临时 keychain，已带审查要求的修正（上锁超时、工作目录权限检查） |
| `test_no_signing_in_ci.py` | 较早版本。dev 上已没有这个文件；签名决定反转后，同类检查由 `test_signing_only_by_switch.py` 与 `policy/test_repository_scan.py` 承担 |

以上文件都在 `tests/tooling/release/shell/signing/` 下。分支不含凭据、真实证书、Team ID、Apple ID 或公证 profile；证书名（如 `Fake Person`）都是测试假值，占位证书在测试运行时生成。

## 为什么不合入

1. **当时**：PR 自述「存档用的 WIP，不请求审查，不要合入」。签名已被推迟，代码未完成，测试是红的。
2. **之后被取代**：2026-11-19 负责人反转「签名不进 CI」（`docs/reference/known-problems.md`「决定反转」一条），签名改为另一条已实现的路径：
   - 唯一入口：`scripts/build/package-macos-shell.sh --developer-id`；
   - 实现：`packaging/clients/sign_bundle.py` 及 `packaging/clients/signing/`；
   - 触发：只有 `workflow_dispatch` 的 `shell-macos-signed.yml` 会传这个开关；
   - 测试：dev 上 `tests/tooling/release/shell/signing/` 已有 26 个文件。

   #76 的 `sign_release.py` 方案因此不会再实现。如果合入它的测试，它们会针对一个不存在的命令，在 dev 上一直是红的。

## 仍有价值的实测结果

以下是停工前在 `a81c3aa78` 构建的候选包副本上、用占位自签名证书实测的结果（macOS 26.5.2，arm64）。dev 的签名文档没有记录这些：

- 包内共 59 个 Mach-O（runtime 下 58 个，加主可执行文件）。
- `codesign` 只通过 `HOME` 下的 keychain 搜索列表找签名身份：`Library/Keychains` 为空时，只传 `--keychain <文件>` 会得到 "no identity found"。
- `codesign -d --extract-certificates` 取出的叶证书哈希等于所选身份的 SHA-1，可用于事后核对。
- hardened runtime 且不加任何 entitlement 时，在占位或 ad-hoc 签名（没有 Team ID）下，第三方扩展模块会因 library validation 失败（"different Team IDs"），`verify_runtime` 的 version 步骤失败。
- 只加 `disable-library-validation`（仅为测量）后，`verify_runtime` 与冒烟测试通过，没有遇到其他 hardened runtime 限制。
- 清单处理顺序如下，结果只有 Mach-O 的哈希变化，其余键不变，之后 `codesign --verify --deep --strict` 通过：
  1. 签名前校验清单；
  2. 签内部 Mach-O；
  3. 用 `stage_runtime.build_manifest` 按旧清单的元数据重建清单；
  4. 再签应用。

### 未知

- 真实 Developer ID 下是否仍需要 `disable-library-validation`：同一 Team ID 签名后理论上不需要，但存档时未实测。
- 分支上的测试套件在最终状态下没有完整跑过，与当前 dev 的冲突没有处理。

## 取用方式

```sh
git fetch origin wip/shell-signing-reference
git show 5d8f4d8884 --stat
```

分支保留，不删除。
