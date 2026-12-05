# Install, sign in, and diagnose

## Check the host and the existing install

- macOS (Apple silicon or Intel) and glibc Linux (x86_64 or aarch64): use `command -v mobe`. Run `mobe version` if it is found. Check the platform and architecture with `uname -s` and `uname -m`.
- Windows: use `Get-Command mobe -ErrorAction SilentlyContinue` in PowerShell and `mobe version` if found. The public Windows installer targets x64. Verify the actual daemon and agent behavior on the host separately; a successful install is not that verification. Do not run the POSIX installer in native PowerShell.

If `mobe version` succeeds, use that install. If mobe is not on `PATH` but `uv tool list` shows mobe, reopen the terminal or ask the user before using `uv tool update-shell` to configure their shell. Do not reinstall over a working copy to fix a PATH problem. If an older product or a placeholder package is present, do not treat it as a working mobe CLI or migrate its state without direction.

## Install only from a published mobe release

Use the [official installation instructions](https://github.com/Hyprial/mobe#-installation). The installer and its wheel are published separately from this skill. Before running the installer, check that the script and the release track's `SHA256SUMS` are for `mobe`, not an older product name. Use the stable track unless the user explicitly chooses another published mobe track. If the public script still installs the old CLI or there is no mobe wheel for this host in the manifest, report installation as blocked. Do not substitute the PyPI placeholder, run a legacy installer, or assume a Git tag has been updated.

macOS and Linux, after checking the [stable manifest](https://dl.hyprial.com/wheel/stable/SHA256SUMS):

```sh
curl -fsSLo mobe-install.sh https://dl.hyprial.com/install.sh
```

Save it in a new temporary directory. Inspect the script, then run `sh ./mobe-install.sh` only if it is the mobe installer and the user approved installation.

Windows x64, in PowerShell, after checking the same manifest:

```powershell
Invoke-WebRequest -Uri 'https://dl.hyprial.com/install.ps1' -OutFile 'mobe-install.ps1' -ErrorAction Stop
```

Save it in a new temporary directory. Inspect it, then run `& .\mobe-install.ps1` with the user's approval. Do not change execution policy to bypass a refusal. Download to a new file and do not run a stale file after a download error.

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
