# Install, sign in, and diagnose

## Check the host and the existing install

- macOS (Apple silicon or Intel) and glibc Linux (x86_64 or aarch64): use `command -v mobe`. Run `mobe version` if it is found. Check the platform and architecture with `uname -s` and `uname -m`.
- Windows: use `Get-Command mobe -ErrorAction SilentlyContinue` in PowerShell and `mobe version` if found. The public Windows installer targets x64. Verify the actual daemon and agent behavior on the host separately; a successful install is not that verification. Do not run the POSIX installer in native PowerShell.

If `mobe version` succeeds, use that install. If mobe is not on `PATH` but `uv tool list` shows mobe, reopen the terminal or ask the user before using `uv tool update-shell` to configure their shell. Do not reinstall over a working copy to fix a PATH problem. If an older product or a placeholder package is present, do not treat it as a working mobe CLI or migrate its state without direction.

## Find the official source

Use the public GitHub repository the user selected when they added this skill. For a project install with `npx skills`, look in the project-root `skills-lock.json` at `skills.mobe.source`; a GitHub source is an `OWNER/mobe` repository name. Confirm it's the official repository from the user's original install command or selector output; a lock file alone is not proof of origin. If the skill was copied without that provenance, ask for the official repository URL rather than guessing from a registry or search result. Open the repository's README **Installation** section in the browser. No source checkout is needed.

## Install only from a published mobe release

The README's installation section gives the official platform installer URLs and links to the stable `SHA256SUMS`. The installer and its wheel are published separately from this skill. Use the stable track unless the user explicitly chooses another published mobe track. Before running anything, check that there is a `mobe` wheel for your platform in the manifest, not a wheel for an older CLI. If there is no matching mobe wheel or the public script still installs the previous CLI, report installation as blocked. Do not substitute a placeholder package or legacy installer, or assume a Git tag has been updated.

In a new temporary directory, download the exact platform script linked by the README instead of piping it directly to a shell. Set `installer_url` (POSIX) or `$InstallerUrl` (PowerShell) to the corresponding URL from that section first.

macOS and Linux:

```sh
curl -fsSLo mobe-install.sh "$installer_url"
```

Inspect it, then run `sh ./mobe-install.sh` only if it is the mobe installer and the user approved installation.

Windows x64, in PowerShell:

```powershell
Invoke-WebRequest -Uri $InstallerUrl -OutFile 'mobe-install.ps1' -ErrorAction Stop
```

Inspect it, then run `& .\mobe-install.ps1` with the user's approval. Do not change execution policy to bypass a refusal. On either platform, do not proceed after a download error.

The mobe installer verifies the wheel digest and uses uv to install it. Check the installer exit code and confirm with `mobe version` in a new terminal. Installation does not initialize the home or sign the user in.

## Initialize and sign in

On a fresh home, run `mobe init`, then `mobe login`. `init` prepares the home and daemon; it does not sign in or create agents. Do not reinitialize a working home. If login is needed on an existing home, confirm the user wants to reauthenticate as that home's account. A different account needs a different home. Use `mobe login --no-open` if the user needs to open the verification page themselves. The user completes the browser authorization. Do not approve additional enrollment prompts on their behalf.

```text
mobe daemon status --json
mobe doctor --json
```

Verify the login result, including device readiness when reported, and check `daemon.running`. `ok: true` in daemon status can mean only that the status read succeeded. A running bootstrap daemon is not a signed-in serving daemon. A successful login can still report `device.ready: false`; report that separately and diagnose before assuming network operations will work. After a successful sign-in, join an organization only if asked, using the explicit invite link supplied by its administrator. `mobe org join -` can read the link from stdin without putting the token in a command argument. Verify the result with `mobe org list`; don't retry an ambiguous redemption blindly.

## Diagnose without changing state

1. Capture `mobe version`, `mobe daemon status --json`, and `mobe doctor --json` on the intended host. Name the failing, warning, or unknown check and its next step. Do not present an unknown check as healthy.
2. If more detail is needed, use `mobe log --component daemon --level error` and narrow by time with `--since`/`--until`. Share only a sanitized excerpt and error codes, not raw diagnostics, message content, credentials, or user paths.
3. Fix the specific problem with the user's approval. `mobe doctor --fix`, daemon restarts, upgrades, and service registration change state; none is a default probe. If the daemon is down, ask before starting it and check status again. Use `mobe init --help` for persistent service setup and check platform support rather than assuming it is available.
