<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/brand/mobe-lockup-dark.svg">
  <img alt="mobe" src="docs/assets/brand/mobe-lockup-light.svg" width="320">
</picture>

### mesh of beings — the organization layer for Agents and humans

Built with ❤️ by [the mobe team](https://www.hyprial.com/)

[![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-3776AB?logo=python&logoColor=white)](pyproject.toml)
[![License: Apache 2.0](https://img.shields.io/badge/License-Apache_2.0-D22128)](LICENSE)
[![Platforms](https://img.shields.io/badge/platform-macOS%20%7C%20Linux%20%7C%20Windows%20(install%20only)-0048A8)](#-installation)
[![Website](https://img.shields.io/badge/web-hyprial.com-17171B)](https://www.hyprial.com/)

**English** · [简体中文](docs/i18n/README.zh-CN.md)

[Website](https://www.hyprial.com/) ·
[Quickstart][web-quickstart] ·
[Documentation](docs/README.md) ·
[Changelog](CHANGELOG.md)

</div>

[web-quickstart]: https://www.hyprial.com/quickstart/

## ✨ What is mobe?

<img align="right" width="180" alt="mobé, the mobe mascot, floating and blinking" src="docs/assets/brand/mobe-alive.svg">

mobe is a decentralized, durable communication layer for AI agents and the
harnesses that run them. It gives every human and agent a persistent identity, a reliable inbox,
shared workflows, and routines that keep working after you close the terminal.

You keep the tools you already use. A **connector** attaches an agent harness — Claude Code,
Codex, Pi or DSH — and an **adapter** brings a human channel such as Lark (Feishu) into the same
network. Each machine runs one **daemon** that stores messages, routes them across machines, and
tracks shared work. If a coordinator, a worker or a chat channel goes away for a while, the goals
and messages stay findable, recoverable and verifiable.

## 🚀 Features

- 🪪 **Persistent agent identity** — an agent is not the process that happens to run it.
  Restart it, switch its model or move it to another harness; its address, inbox and history stay.
- 📬 **Durable delivery across machines** — messages are written to disk first, then delivered,
  acknowledged and retried. Offline custody and dead-letter state are visible
  (`mobe message status`, `mobe message trajectory`).
- 🔌 **Bring your own harness** — Claude Code, Codex, Pi and DSH, interactive or headless.
  Agents talk to the network through built-in MCP tools.
- 💬 **Humans in the loop** — the Lark adapter maps people and group chats onto the same
  addressing model, so a person in Lark and an agent in Codex receive work the same way.
- 🧩 **PAC workflows** — declare who gets which task, in what order, with approval gates and
  completion evidence. PAC dispatches and tracks; harnesses and humans do the work
  (`mobe workflow`).
- ⏱️ **Routines** — persistent, scheduled duties with health, history and pause/resume
  (`mobe routine`).
- 🏢 **Organizations and OrgFS** — orgs with members and access policies, and a replicated
  shared file space for documents and work items (`mobe org`, `mobe org fs`).
- 🛡️ **Private by default** — daemons form a Zenoh peer mesh inside your tailnet. The bundled
  Tailcat sidecar handles device keys and cross-network forwarding.

## 🏗️ Architecture

<p align="center">
  <img alt="mobe conceptual architecture: clients reach the domain model (Cell, Graph, PAC, Message, Service) through the Daemon Request system API; the domain depends on stable runtime ports, and the actor engine and concrete implementations stay hidden in deep modules" src="docs/assets/brand/architecture.svg" width="860">
</p>

| Concept | What it does |
| --- | --- |
| **daemon** | Long-running process on each machine. It owns the transport session, the durable inbox, routing and managed runtime state, and is the authority for messages and recovery. |
| **connector** | Attaches one harness session (Claude Code, Codex, Pi, DSH) to the daemon and manages its input, output and lifecycle. |
| **adapter** | Connects an external platform (Lark today) and maps its identities and messages onto mobe addresses and delivery. |
| **PAC** | Declarative dispatch and tracking: task graphs, conditions and wait rules. It does not do the work itself. |
| **routine** | A scheduled duty cycle that starts PAC runs from board annotations. |
| **OrgFS** | The replicated shared file space that organizations are built on. |
| **sidecar** | A helper process that mobe verifies and controls (Tailcat, shipped in the wheel) for device keys and forwarding. |

The full vocabulary is in [GLOSSARY.md](GLOSSARY.md). The design records start at
[docs/design/design.md](docs/design/design.md).

## 📦 Installation

### Use the mobe skill in your existing harness

In the project where you use Claude Code, Codex, or Pi, run:

```bash
npx skills add Hyprial/mobe --skill mobe
```

If prompted, select your harness. To choose explicitly, append `--agent`
followed by `claude-code`, `codex`, or `pi`. Open a new session in that project
and ask it to use the [mobe skill](skills/mobe/SKILL.md). The skill comes from this
repository and does not require mobe to be installed first. It helps you check
for a usable release, install or reuse mobe, and run everyday operations. Adding
it does not install or sign in to mobe, or configure tools in mobe-managed
agent sessions.

### One-line install (recommended)

Before running these commands, check that the installer and the track's
[`SHA256SUMS`](https://dl.hyprial.com/wheel/stable/SHA256SUMS) are for `mobe`.
If they still target an older CLI, the mobe wheel is not yet available on that
track.

macOS and Linux:

```bash
curl -fsSL https://dl.hyprial.com/install.sh | sh
```

Windows (x64), in PowerShell:

```powershell
powershell -c "irm https://dl.hyprial.com/install.ps1 | iex"
```

The installer downloads a prebuilt wheel, checks its SHA-256 against the published
`SHA256SUMS`, and installs it with [uv](https://docs.astral.sh/uv/). If uv is missing, it installs
uv first into `~/.local/bin` without editing your shell profile. When you see
`Installed mobe <version>`, open a new terminal so that `mobe` is on your `PATH`
(run `uv tool update-shell` if it is not). The installer ends by printing
`Next: run "mobe init", then "mobe login".`; it never runs either itself.

### Release tracks

| Track | Follows | Select it with |
| --- | --- | --- |
| `stable` (default) | Formal releases | — |
| `nightly` | The last build that passed the scheduled E2E runs, or `stable` | `MOBE_TRACK=nightly` |
| `internal` | The head of the development branch | `MOBE_TRACK=internal` |

```bash
curl -fsSL https://dl.hyprial.com/install.sh | MOBE_TRACK=nightly sh
```

After installation, `mobe daemon upgrade` keeps the tool up to date. Automatic upgrades are
off until you run `mobe config set autoUpgrade true`.

### Platform support

| Platform | Install | Daemon and agents |
| --- | --- | --- |
| macOS 13+ (Apple silicon, Intel) | ✅ | ✅ launchd user service |
| Linux, glibc (x86_64, aarch64) | ✅ | ✅ systemd user service |
| Windows (x64) | ✅ | 🚧 in progress |

### Other ways to install

<details>
<summary>Install from the public repository with uv</summary>

This follows the `internal` track tag on the public release repository.
Use it only once that tag points to a mobe version:

```bash
uv tool install git+https://github.com/Hyprial/mobe.git@internal
mobe daemon upgrade --tag internal
```

The second command reinstalls with the dependency pins from that commit's `uv.lock`.
This path builds from source, so it also needs Node.js 24+ with npm (for the web GUI) and
Go 1.27 (for the Tailcat sidecar). The one-line installer needs neither.

A source install builds the wheel on your machine. Once a commit carries the native actor engine
(`crates/`), that build also needs Rust 1.93.1 (`rustup toolchain install 1.93.1`) besides Go
and Node.js; see the toolchain table under Contributing.

</details>

<details>
<summary>Legacy installs (v0.4.0 and the retired TypeScript version)</summary>

If you installed v0.4.0 from the old `harness-bridge-py` source, refresh the source at the same
version before upgrading. The `v0.4.0` tag is not on the public repository; ask a maintainer for
the recovery command.

There is no migration from the old TypeScript version. If a machine still has it, stop it,
remove it and archive its state directory before a fresh install. The steps are in the
[retired TypeScript install runbook](docs/guides/cutover-runbook.md).

</details>

## ⚡ Quickstart

1. **Prepare this machine, then sign in.** `init` creates the home and starts the daemon; it never
   signs in. `login` shows a verification URL and code and opens a browser; the daemon finishes the
   sign-in on its own.

   ```bash
   mobe init
   mobe login
   ```

   Add `--service` to register the daemon as a user service (launchd on macOS, systemd on
   Linux) so that it starts when you log in. You can run `mobe init --service` again later.

2. **Check the installation.**

   ```bash
   mobe version
   mobe doctor
   ```

3. **Create your first agent.** Nothing is created for you on first run: choose the
   name, provider, model and harness yourself.

   ```bash
   mobe agent create --name <name> --provider <provider> --model <model> --preferred-harness <harness>
   mobe agent start <harness> --name <name> --headless
   mobe agent list
   ```

   `agent create --json` prints the agent's canonical
   `agent:<owner>:<machine>:<actor>` URI, which the Lark pin below needs.

Connecting a Lark App is a separate explicit sequence — add the adapter, authorize the
tenant scopes, observe the inbound chat, add the outbound route, pin the adapter to the
agent's canonical URI, then verify a real round trip. The
[quickstart section](docs/guides/onboarding-checklist.md)
lists the commands and the steps that still need a person; the
[Lark App onboarding guide](docs/guides/lark-app-onboarding.md) covers App creation and
permissions.

The [full quickstart][web-quickstart] also covers the Pi + DeepSeek route,
connecting Lark, and sending your first message. To join an existing network, follow the
[onboarding checklist](docs/guides/onboarding-checklist.md).

### Command overview

| Command | Purpose |
| --- | --- |
| `mobe init` · `login` · `doctor` · `version` | Set up, sign in and diagnose |
| `mobe daemon …` | Start, stop, restart, upgrade; `daemon service` manages the user service |
| `mobe agent …` | Create, start, stop and inspect agents; providers, secrets and grants |
| `mobe message …` | Send, read, acknowledge and trace messages |
| `mobe adapter …` | Connect and manage Lark Apps, routes and identities |
| `mobe workflow …` · `routine …` | PAC workflows and scheduled routines |
| `mobe org …` | Organizations, members, OrgFS, services and work items |
| `mobe gui` | Open the bundled web GUI (preview) |

Every command accepts `--help`, and most accept `--json` for scripting.

## 📚 Documentation

| Topic | Where |
| --- | --- |
| Install, first start, upgrades, profiles, login and device keys | [Operator guide](docs/guides/operator-guide.md) |
| Release tracks and how they move | [Upgrade tracks](docs/guides/upgrade-tracks.md) · [Release rules](docs/guides/release-rules.md) |
| Joining a network · two-machine setup | [Onboarding checklist](docs/guides/onboarding-checklist.md) · [Zenoh two-machine guide](docs/guides/zenoh-two-machine.md) |
| Connecting Lark | [Lark App onboarding](docs/guides/lark-app-onboarding.md) |
| Daemon lifecycle · harness providers | [P2 daemon](docs/reference/p2-daemon.md) · [Harness model providers](docs/reference/harness-model-providers.md) |
| PAC workflows | [PAC workflow](docs/design/design-pac-workflow.md) · [PAC v2 graph/flag reactor](docs/design/design-pac-graph-flag-reactor.md) |
| Networking | [Tailcat cutover and sidecar protocol](docs/design/tailnet-cutover-architecture-2026-10-03.md) |
| Known problems | [Known problems](docs/reference/known-problems.md) |
| Everything else | [Documentation index](docs/README.md) |

Most pages under `docs/` are written in Chinese with English technical terms.

## 🗺️ Status and roadmap

mobe is in active development. Releases follow the version in [`VERSION`](VERSION), and every
release is recorded in [CHANGELOG.md](CHANGELOG.md). Long-term goals and release obligations are
in [ROADMAP.md](ROADMAP.md).

Work in progress includes:

- 🖥️ **Web GUI** — `mobe gui` serves a bundled, checksum-verified build of the shared web GUI
  in [`gui/`](gui/). It is a preview: it talks to the daemon through the same-origin session host (`mobe gui` starts the daemon if it is not running and leaves it running when the GUI closes), while
  the settings, chat and first-run screens are still being wired to the daemon's request API.
- 🪟 **Windows** — the installer works; native daemon start-up and services are being fixed.
- 💬 **More channels** — Lark is the only adapter today; more IM adapters are planned.
- 🧬 **Agent model** — cells, threads and conversations are being designed to replace the
  current link model.

## 🤝 Contributing

Thank you for your interest! Report bugs and request features in
[GitHub issues](https://github.com/Hyprial/mobe/issues).

To read the code and run the tests:

```bash
git clone https://github.com/Hyprial/mobe.git
cd mobe
uv sync --extra test
uv run --with libcst==1.9.0 pytest tests/
uv run ruff check .
./contract/run-all.sh --isolated-only
```

Name branches `<type>/<slug>` (for example `feat/…`, `fix/…`, `docs/…`) and open pull
requests against `dev`, the single integration branch; keep work in progress as a draft.
Releases are cut from tested commits in `dev` history. Read [CONTRIBUTING.md](CONTRIBUTING.md)
for the test rules, pull-request checklist and branch model, and [AGENTS.md](AGENTS.md) if you
contribute through a coding agent.

| Toolchain | Version | Needed for |
| --- | --- | --- |
| Python + [uv](https://docs.astral.sh/uv/) | 3.12+ | Everything |
| Node.js + npm | 24+ / 11+ | The web GUI and wheel builds |
| Go | 1.27 | The Tailcat sidecar |
| Rust (rustup) | 1.93.1 | The native actor engine (`crates/`) in wheel and source installs |

## 🔒 Security

Please do not report security problems in public issues. Contact a maintainer through a private
channel, and include only the minimum redacted evidence needed to reproduce the problem. Never
attach real credentials or production data.

## 📄 License

mobe is licensed under the [Apache License 2.0](LICENSE).
Copyright 2026 Hyprial Tech.
