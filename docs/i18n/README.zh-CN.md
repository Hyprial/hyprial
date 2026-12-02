<div align="center">

<img alt="mobe" src="../assets/brand/mobe-lockup.svg" width="320">

### mesh of beings — 面向 Agent 与人的组织层

[![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-3776AB?logo=python&logoColor=white)](../../pyproject.toml)
[![License: Apache 2.0](https://img.shields.io/badge/License-Apache_2.0-D22128)](../../LICENSE)
[![Platforms](https://img.shields.io/badge/platform-macOS%20%7C%20Linux%20%7C%20Windows%20(install%20only)-0048A8)](#-安装)
[![Website](https://img.shields.io/badge/web-hyprial.com-17171B)](https://www.hyprial.com/)

[English](../../README.md) · **简体中文**

[官网](https://www.hyprial.com/) ·
[快速上手](https://www.hyprial.com/quickstart/) ·
[文档](../README.md) ·
[变更记录](../../CHANGELOG.md)

</div>

> [!NOTE]
> **GitHub 仓库 [`Hyprial/hyprial`](https://github.com/Hyprial/hyprial) 是只读的发布镜像。**
> 开发在内部 Forgejo 上进行，GitHub 上暂不接受 pull request；问题与建议请提
> [issue](https://github.com/Hyprial/hyprial/issues)。

> 本文是 [README.md](../../README.md) 的中文译本；两者不一致时以英文版为准。

## ✨ mobe 是什么

<img align="right" width="180" alt="mobe 吉祥物 mobé，正在漂浮、眨眼" src="../assets/brand/mobe-alive.svg">

mobe（原名 HyprialOS）是面向 AI agent 与其运行 harness 的去中心 durable 通信层。
它让每个人和每个 agent 都有持久身份、可靠的收件箱、共享的工作流，以及关掉终端后仍会继续运行的
routine。产品名是 mobe；命令行工具、Python 包和本仓库仍叫 `hyprial`。

你继续使用已有的工具：**connector** 把 Claude Code、Codex、Pi、DSH 等 harness 接进来，
**adapter** 把 Lark（飞书）等人的沟通渠道接到同一张网络。每台机器运行一个 **daemon**，
负责落盘消息、跨机路由和跟踪共享工作。协调者、worker 或聊天通道暂时不可用时，任务目标与消息
仍然可发现、可恢复、可核验。

## 🚀 功能

- 🪪 **持久的 agent 身份**：agent 不等于运行它的那个进程。重启、换模型或换 harness 之后，
  地址、收件箱和历史都保留。
- 📬 **跨机器的 durable 投递**：消息先落盘再投递，带回执和重试；离线托管与死信状态可查
  （`hyprial message status`、`hyprial message trajectory`）。
- 🔌 **自带 harness**：Claude Code、Codex、Pi、DSH，交互或 headless 均可；agent 通过内置
  MCP 工具接入网络。
- 💬 **人在回路中**：Lark adapter 把人和群聊映射到同一套寻址模型，Lark 里的人和 Codex 里的
  agent 以同样方式接收工作。
- 🧩 **PAC 工作流**：声明谁接哪项任务、顺序与并行、审批关口和完成证据。PAC 只派单和跟踪，
  干活的是 harness 和人（`hyprial workflow`）。
- ⏱️ **Routine**：有健康状态、历史、可暂停/恢复的持久周期职责（`hyprial routine`）。
- 🏢 **组织与 OrgFS**：带成员和访问策略的组织，以及复制同步的共享文件空间，用于文档和工作项
  （`hyprial org`、`hyprial org fs`）。
- 🛡️ **默认私有**：daemon 之间在你的 tailnet 内组成 Zenoh 对等网；随包分发的 Tailcat sidecar
  负责设备密钥和跨网络转发。

## 🏗️ 架构

<p align="center">
  <img alt="mobe 架构：adapter 与 connector 接入每台机器上的 daemon，daemon 之间通过 Zenoh 对等网通信" src="../assets/brand/architecture.svg" width="860">
</p>

| 概念 | 作用 |
| --- | --- |
| **daemon** | 每台机器上的长驻进程，持有传输会话、durable inbox、路由和受管运行时状态，是消息与恢复的权威边界。 |
| **connector** | 把一个 harness 会话（Claude Code、Codex、Pi、DSH）接到 daemon，承接其输入、输出与生命周期。 |
| **adapter** | 连接外部平台（目前是 Lark），把平台身份和消息映射到 mobe 的寻址与投递模型。 |
| **PAC** | 声明式派单与跟踪：任务图、条件与等待规则；不替 worker 执行任务。 |
| **routine** | 声明式周期职责，按看板标注产生 PAC run。 |
| **OrgFS** | 组织赖以建立的复制式共享文件空间。 |
| **sidecar** | 由 mobe 校验并控制的辅助进程（Tailcat，随 wheel 分发），负责设备密钥与转发。 |

完整术语见 [GLOSSARY.md](../../GLOSSARY.md)，设计文档入口见
[docs/design/design.md](../design/design.md)。

## 📦 安装

### 一行安装（推荐）

macOS 与 Linux：

```bash
curl -fsSL https://dl.hyprial.com/install.sh | sh
```

Windows（x64），在 PowerShell 中：

```powershell
powershell -c "irm https://dl.hyprial.com/install.ps1 | iex"
```

安装脚本下载预构建 wheel，按发布的 `SHA256SUMS` 校验 SHA-256，再用
[uv](https://docs.astral.sh/uv/) 安装。没有 uv 时会先把 uv 装到 `~/.local/bin`，不改 shell
配置文件。看到 `Installed hyprial <版本>` 后打开新终端，让 `hyprial` 进入 `PATH`
（如果没有，运行 `uv tool update-shell`）。

### 发布轨道

| 轨道 | 跟随 | 选择方式 |
| --- | --- | --- |
| `stable`（默认） | 正式发布 | — |
| `nightly` | 最近一次通过定时 E2E 的构建，否则跟随 `stable` | `HYPRIAL_TRACK=nightly` |
| `internal` | 开发分支最新提交 | `HYPRIAL_TRACK=internal` |

```bash
curl -fsSL https://dl.hyprial.com/install.sh | HYPRIAL_TRACK=nightly sh
```

安装后用 `hyprial daemon upgrade` 升级。自动升级默认关闭，需运行
`hyprial config set autoUpgrade true` 开启。

### 平台支持

| 平台 | 安装 | daemon 与 agent |
| --- | --- | --- |
| macOS 13+（Apple 芯片、Intel） | ✅ | ✅ launchd 用户服务 |
| Linux，glibc（x86_64、aarch64） | ✅ | ✅ systemd 用户服务 |
| Windows（x64） | ✅ | 🚧 开发中 |

### 其他安装方式

<details>
<summary>用 uv 从公网仓库安装</summary>

跟随公网发布仓上的 `internal` 轨道 tag：

```bash
uv tool install git+https://github.com/Hyprial/hyprial.git@internal
hyprial daemon upgrade --tag internal
```

第二条命令按该提交的 `uv.lock` 重新安装，钉住依赖版本。这种方式从源码构建，还需要
Node.js 24+ 与 npm（网页 GUI）以及 Go 1.27（Tailcat sidecar）；一行安装器都不需要。

源码安装会在本机构建 wheel。提交携带 native actor 引擎（`crates/`）后，除 Go 与 Node.js 外还需要
Rust 1.93.1（`rustup toolchain install 1.93.1`），见贡献一节的工具链表。

</details>

<details>
<summary>历史安装（v0.4.0 与已退役的 TypeScript 版）</summary>

从已消失的旧 `harness-bridge-py` 来源装过 v0.4.0 的机器，升级前需先用同版本刷新来源。`v0.4.0` tag
不在公网仓库上，恢复命令请向 maintainer 索取。

旧 TypeScript 版不提供迁移。若机器上仍有旧版，先停止并删除、归档其状态目录，再全新安装。
步骤见[退役 TS 安装处理](../guides/cutover-runbook.md)。

</details>

## ⚡ 快速上手

1. **准备这台机器，然后登录。** `init` 创建 home 并启动 daemon，不登录；`login` 显示验证网址与代码并打开浏览器，
   登录由 daemon 自行完成。

   ```bash
   hyprial init
   hyprial login
   ```

   加 `--service` 会把 daemon 注册为用户服务（macOS 用 launchd，Linux 用 systemd），登录系统后
   自动启动。以后也可以再运行 `hyprial init --service`。

2. **检查安装。**

   ```bash
   hyprial version
   hyprial doctor
   ```

3. **创建第一个 agent。** 首次运行不会替你创建任何 agent：名字、provider、模型与 harness
   都由你自己选择。

   ```bash
   hyprial agent create --name <name> --provider <provider> --model <model> --preferred-harness <harness>
   hyprial agent start <harness> --name <name> --headless
   hyprial agent list
   ```

   `agent create --json` 会给出该 agent 的权威 URI `agent:<owner>:<machine>:<actor>`，
   后面给 adapter 钉选时要用。

接入飞书 App 是另一组显式步骤：添加 adapter、授权租户 scope、观察入站会话、添加出站 route、
把 adapter 钉到这个 agent 的权威 URI，再用真实消息验证往返。
[快速上手一节](../guides/onboarding-checklist.md)列出了具体命令与仍需人工完成的步骤；
App 创建与权限说明见 [Lark App onboarding](../guides/lark-app-onboarding.md)。

[完整快速上手](https://www.hyprial.com/quickstart/)还包括 Pi + DeepSeek 路线、连接飞书和发送第一条
消息。加入已有网络请按[节点入网清单](../guides/onboarding-checklist.md)操作。

### 命令一览

| 命令 | 用途 |
| --- | --- |
| `hyprial init` · `login` · `doctor` · `version` | 初始化、登录与诊断 |
| `hyprial daemon …` | 启停、重启、升级；`daemon service` 管理用户服务 |
| `hyprial agent …` | 创建、启停、查看 agent；provider、凭据与授权 |
| `hyprial message …` | 发送、读取、确认与追踪消息 |
| `hyprial adapter …` | 接入和管理 Lark App、路由与身份 |
| `hyprial workflow …` · `routine …` | PAC 工作流与周期 routine |
| `hyprial org …` | 组织、成员、OrgFS、服务与工作项 |
| `hyprial gui` | 打开随包分发的网页 GUI（预览） |

所有命令都支持 `--help`，多数支持 `--json` 便于脚本调用。

## 📚 文档

| 主题 | 位置 |
| --- | --- |
| 安装、首次启动、升级、profile、登录与设备 key | [运维指南](../guides/operator-guide.md) |
| 发布轨道 | [升级轨道](../guides/upgrade-tracks.md) · [发布规则](../guides/release-rules.md) |
| 入网 · 双机部署 | [节点入网清单](../guides/onboarding-checklist.md) · [Zenoh 双机指南](../guides/zenoh-two-machine.md) |
| 接入飞书 | [Lark App onboarding](../guides/lark-app-onboarding.md) |
| daemon 生命周期 · harness provider | [P2 daemon](../reference/p2-daemon.md) · [Harness provider 模型](../reference/harness-model-providers.md) |
| PAC 工作流 | [PAC workflow](../design/design-pac-workflow.md) · [PAC v2 图/flag 反应器](../design/design-pac-graph-flag-reactor.md) |
| 网络 | [Tailcat cutover 与边车协议](../design/tailnet-cutover-architecture-2026-10-03.md) |
| 已知问题 | [已知问题](../reference/known-problems.md) |
| 其他 | [文档索引](../README.md) |

## 🗺️ 状态与路线图

mobe 仍在积极开发中。版本号见 [`VERSION`](../../VERSION)，每次发布记录在
[CHANGELOG.md](../../CHANGELOG.md)；长期目标与发版义务见 [ROADMAP.md](../../ROADMAP.md)。

正在进行的工作：

- 🖥️ **网页 GUI**：`hyprial gui` 提供随包分发、逐文件校验的共享网页 GUI（源码在
  [`gui/`](../../gui/)）。目前是预览版：经同源会话 host 连接 daemon（`hyprial gui` 会在 daemon 没运行时启动它，关闭 GUI 不停止它），设置、聊天与首次设置
  页面仍在接入 daemon 的 request API。
- 🪟 **Windows**：安装可用；原生 daemon 启动与服务正在修复。
- 💬 **更多渠道**：目前只有 Lark adapter，更多 IM adapter 在规划中。
- 🧬 **Agent 模型**：cell、thread、conversation 的新模型正在设计，将取代现有的 link 模型。

## 🎨 品牌

mobe 是产品；Hyprial（拟像未来）是出品公司，也是本仓库背后的法律主体。mobe 有自己的品牌
**Living Cells**，不使用 Hyprial 的 HYP 标志。

<table>
  <tr>
    <th>应用 logo</th>
    <th>mobé</th>
  </tr>
  <tr>
    <td align="center">
      <picture>
        <source media="(prefers-color-scheme: dark)" srcset="../assets/brand/mobe-symbol-dark.svg">
        <img alt="mobe 应用 logo：Living Cells 标志" src="../assets/brand/mobe-symbol-light.svg" width="112">
      </picture>
    </td>
    <td align="center">
      <img alt="mobe 吉祥物 mobé，正在漂浮、眨眼" src="../assets/brand/mobe-alive.svg" width="160">
    </td>
  </tr>
  <tr>
    <td>Cream on Deep Green 配色的 Living Cells 标志。应用内（窗口标题行、导航、应用图标、
      favicon）只单独使用标志；本页顶部的 lockup 用于入口与品牌场合。</td>
    <td>吉祥物 mobé 是一个会变形的 Living Cell，尖音符（´）是它的芽。mobé 只用于品牌插画，
      不作界面图标或头像。系统要求减少动态效果时，动画会停止。</td>
  </tr>
</table>

- **名称**：一律小写 `mobe`，句首也小写。吉祥物写作 **mobé**，副标为 *mesh of beings*。
- **文件**：按原样使用 [`docs/assets/brand/`](../assets/brand/) 中的文件，不重绘、不改色、
  不拉伸，也不要在标志旁用字体排出 `mobe`。
- **状态**：Living Cells 标志与动态 mobé 目前是候选稿。维护来源是内部仓库
  `Hyprial/mobe-design-system`（本仓库副本取自提交 `398ed85`），正文配图使用
  `mobe-living-cells-illustrations` skill。

## 🤝 参与贡献

感谢关注！开发目前在内网进行：

- 🐛 **所有人**都可以在 [GitHub issues](https://github.com/Hyprial/hyprial/issues) 报告问题、提出需求。
- 🔧 **提交代码需要开发内网权限**，请联系 maintainer 申请。GitHub 镜像暂不接受 pull request。

阅读代码和运行测试可以直接 clone 公网镜像；有开发内网权限时，改用 maintainer 提供的内网地址，其余步骤相同。

```bash
git clone https://github.com/Hyprial/hyprial.git
cd hyprial
uv sync --extra test
uv run --with libcst==1.9.0 pytest tests/
uv run ruff check .
./contract/run-all.sh --isolated-only
```

功能分支先合入当前的 `release/v*` 集成分支；`dev` 只接受 `release/*` 与 `hotfix/*` 的 PR。
测试要求、PR 清单与分支模型见 [CONTRIBUTING.md](../../CONTRIBUTING.md)；通过 coding agent
贡献请读 [AGENTS.md](../../AGENTS.md)。

| 工具链 | 版本 | 用途 |
| --- | --- | --- |
| Python + [uv](https://docs.astral.sh/uv/) | 3.12+ | 全部 |
| Node.js + npm | 24+ / 11+ | 网页 GUI 与 wheel 构建 |
| Go | 1.27 | Tailcat sidecar |
| Rust（rustup） | 1.93.1 | wheel 与源码安装中的 native actor 引擎（`crates/`） |

## 🔒 安全

请不要在公开 issue 中报告安全问题。请通过私有渠道联系 maintainer，只附复现所需的最小、已脱敏证据，
不要附带真实凭据或生产数据。

## 📄 许可证

mobe 采用 [Apache License 2.0](../../LICENSE) 授权。Copyright 2026 Hyprial Tech.
