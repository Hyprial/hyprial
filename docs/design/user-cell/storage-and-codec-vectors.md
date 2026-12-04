# UC03 的 codec 样本与 Storage 接口约定

UC03a 固定一份零设备的目标文档和 17 个输入。UC03 接入 user kind 时以同一批输入验收本机写入和副本读取。首版暂按单一受信 issuer 编排样本，D1 的裁定归 jjkysy 与身份接口负责人。启用 user kind 还需在 dev 登记原生凭据退役和新模型绑定的实现。#147 的计划复核记录见评论 `7384153119`。#152 合入后，按该版本 kernel 的 `subject_cell_id("user", uid)` 复算零设备样本的 cellId。#163 搬迁后，类型声明落在 `core/domain/cells/kinds/user`，现有领域端口、空间组装和副本读取的入口见下文。

## 如何使用样本

[zero-member.json](../../../tests/daemon/cells/user/fixtures/zero-member.json) 是已提交身份、尚未登记设备时的完整目标文档。[cases.json](../../../tests/daemon/cells/user/fixtures/cases.json) 单独给出可信输入与存储观察值。每个用例从这两份原始对象开始，以用例内的 `document` 和 `context` 分别覆盖同名顶层字段。对象与数组字段整体替换，每例重新开始。所有身份和域名仅用于测试。

| 阶段 | UC03 的验收入口与判断 |
|---|---|
| `codec` | 直接解码候选 JSON。接受时再编码、解码，两次产生相同的逻辑文档和规范字节。拒绝项包括改动 cellId、authority 与 subject 不一致、组织 scope、重复设备、私密参数和顶层登录材料。重复 ref 在构造成员集合以前检查。 |
| `writer` | 对同一合法候选文档分别使用表内的 writer 绑定、空间归属、角色及作者序列。检查副本实际作者的全集。无绑定时即便显示名与 writer 相同也拒绝，且后续读取仍可核对原副本。`writerReason` 记录现有内部诊断。 |
| `adoption` | 从已验证的身份事实取 issuer 与原始 sub，复算被读取主体的 uid、authority 和 cellId；再检查空间和作者。材料里申请认领的名字不能提供绑定。对其他主体的副本，受信证据必须指向该主体。改显示名只改变 name，其他 issuer 复用同一 sub、或者受信 sub 与文档不符时拒绝。 |

编写产品测试时，把每个 `reject` 用例与同一入口的未修改正例配对。否则当前 codec 仅凭未知 kind 就拒绝所有输入，会掩盖 writer 或字段校验的缺失。零设备不需要构造签名或提供私钥。单设备正例只验公开成员的编码，设备持有证明在 UC06 验收。

当前自动化用真实 kernel 函数复算 cellId、校验设备 ref，并把 writer 组的上下文送入现有通用 `codec.verify`。通用检查使用受支持且同为 owner scope 的 Agent Cell。User Cell 的完整 codec 往返、issuer 采纳和正常副本入口由 UC03 对此样本库重新执行。[准备片焦点测试](../../../tests/daemon/cells/user/test_design_vectors.py)

## User Cell 向 Storage 取得的事实

| 操作 | 输入、结果和恢复条件 |
|---|---|
| 发现与读取 | 以受信 writer 取得属于该 owner 的私有空间，核对当前有效 ACL 中的 owner 集合只有本人。只读不创建空间；多个合格空间读并集。快照带内容、稳定位置、版本和作者证据。缺文档、正文尚未同步、权限拒绝、存储暂不可用分别处理。副本准入由 cells 按身份、位置、空间和作者复核。 |
| 首次写入与条件提交 | 按 writer 选择合格空间中最小的 space id。首次需要写且无合格空间时创建或打开 owner-home，初始 ACL 只含该 owner。同一空间内以期望不存在或期望版本提交。并发冲突后重读并核对绑定；两个设备各建空间时，重启仍可读到两者，写端重新选择最小合格 id。 |
| 本地提交与复制 | 本地持久化须能一起恢复 revision 和待复制写。断网或复制失败保留原提交；核对同一 Cell、版本与提交意图后重试。只在取得对应复制证据后登记远端已复制。变更游标丢失由重读快照恢复。UC04 分别验收写后崩溃、重新打开和副本追平。 |
| 访问范围 | 未加入组织也可使用 owner-home。其他 owner 加入对话时由 Messaging 另选该参与者集合的 chat space。服务授权在组织空间由授权方负责的段，段根及组织准入归 Org Cell。存储只实施已验证的访问描述。 |

现有实现以 `CellSpacesPort.read_spaces` / `write_spaces` 和 `CellMirror` 为核对点。现有 `SpaceRef` 带角色和 owner，UC04 还要证明单 owner ACL，并与 Storage 核定证明格式和失效时机。上表是领域对端口的输入输出约定，实际存储实现及跨机复制验收由后续 PR 登记。[现有空间选择](../../../src/mobe/core/app/composition/cells/spaces.py) · [副本读取与验证](../../../src/mobe/core/domain/cells/runtime/mirror.py)。#144 的 Storage Port 语义可用 `git show dc0b63f13c0b24fe150a6db85012cd5f1c84c210:docs/design/org-cell-2026-12-03.md` 查阅。

在仓库根目录运行准备片和已有的空间、持久化、writer 回归。

```sh
uv run --frozen pytest -q tests/daemon/cells/user tests/daemon/cells/runtime/bindings tests/daemon/cells/runtime/test_cell_trust.py tests/daemon/cells/runtime/test_cell_persistence.py tests/daemon/composition/cells/test_cell_spaces.py
```
