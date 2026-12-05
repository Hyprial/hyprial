"""login: boundaries scenarios.

Reduced import-probe environments preserve an ambient SYSTEMROOT when present;
PYTHONPATH selection and deliberate credential/environment omissions are unchanged.
"""

from __future__ import annotations
import ast
import json
import os
import subprocess
import sys
import time
from importlib.util import resolve_name
from pathlib import Path
import pytest
from tests.fixtures.network.fake_oidc import FakeOidcConfig, fake_oidc  # noqa: E402
from mobe.core.app.login.flow import (
    USER_AGENT,
    LoginError,
    credential_path,
    refresh_access_token,
)
from mobe.core.app.configuration.identity import (
    node_owner_or_none,
    resolve_node_owner,
    write_settings_identity,
    write_settings_owner,
)

from .support import (
    _FORBIDDEN,
    _ForwardingProxy,
    _ISSUER_LITERAL,
    _SRC_ROOT,
    _home,
    _profile_for,
    _seed_credential,
)


def _probe_environment(*, source_path: bool = False) -> dict[str, str]:
    environment = {
        "PATH": "/usr/bin:/bin",
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    if source_path:
        environment["PYTHONPATH"] = str(_SRC_ROOT)
    if "SYSTEMROOT" in os.environ:
        environment["SYSTEMROOT"] = os.environ["SYSTEMROOT"]
    return environment


def test_t11_daemon_tree_never_imports_login_or_names_the_credential() -> None:
    """The original resident daemon scope follows its finite native owners.

    Relocated old-root join/profile providers and auditable pure public
    bindings are not resident implementations. Unclassified additions fail
    closed; native resident auth imports, readers or calls still go red.
    """

    from tests.integration.native_harnesses.resident_scan import native_resident_offenders

    offenders = native_resident_offenders(_SRC_ROOT, _FORBIDDEN)
    assert offenders == {}, (
        "src/mobe/daemon must not import login or read secrets/login.json "
        f"(offline identity is MOBE_OWNER > settings > error): {offenders}"
    )


@pytest.mark.parametrize(
    "path",
    (
        "daemon/impl/onboarding/first_run.py",
        "daemon/impl/request_catalog/onboarding/first_run.py",
        "daemon/impl/application/onboarding/first_run/port.py",
        "daemon/impl/application/onboarding/first_run/selection.py",
        "daemon/impl/application/onboarding/first_run/service.py",
        "daemon/impl/inbox/correlation.py",
        "daemon/impl/onboarding/first_run_attempt.py",
    ),
)
def test_first_run_receipt_owners_reject_login_credential_reads(path: str) -> None:
    from tests.integration.native_harnesses.resident_scan import (
        _LOGIN_PATTERN,
        native_scan_sources,
    )

    assert native_scan_sources({path: "def receipt():\n    return None\n"}, _LOGIN_PATTERN) == {}
    mutated = "def receipt():\n    return read_login_credential()\n"
    assert native_scan_sources({path: mutated}, _LOGIN_PATTERN) == {path: [2]}


def test_r2h_suppression_owner_rejects_login_credential_reader_mutation() -> None:
    """The new resident state owner remains on settings, never login secrets."""

    from tests.integration.native_harnesses.resident_scan import (
        _LOGIN_PATTERN,
        native_scan_sources as _scan_sources,
    )

    path = "daemon/impl/identity/mutation/suppression.py"
    mutated = "def resident_entry():\n    return read_login_credential()\n"
    assert _scan_sources({path: mutated}, _LOGIN_PATTERN) == {path: [2]}


def test_h1_hook_daemon_files_are_native_and_reject_login_credential_reads() -> None:
    from tests.integration.native_harnesses.resident_scan import (
        _LOGIN_PATTERN,
        native_scan_sources as _scan_sources,
    )
    from tests.integration.native_harnesses.test_native_resident_tripwires import NATIVE_ORIGINS

    for path in (
        "daemon/impl/hooks/__init__.py",
        "daemon/impl/hooks/service.py",
    ):
        assert NATIVE_ORIGINS[path][0] == "resident"
        assert _scan_sources(
            {path: "def injected():\n    return read_login_credential()\n"},
            _LOGIN_PATTERN,
        ) == {path: [2]}


def test_t11_login_docstring_anchor_exists() -> None:
    """The invariant's anchor: the login module docstring must keep the T11
    paragraph — note and tripwire point at each other (U1 T9's pattern)."""

    import mobe.core.app.login.flow as login

    doc = login.__doc__ or ""
    assert "T11 anchor" in doc, (
        "login's docstring must keep the T11 anchor paragraph (daemon must "
        "not import this module nor read secrets/login.json)"
    )
    assert "settings.owner" in doc


def test_t11_daemon_identity_from_settings_without_network_or_credential(
    tmp_path: Path,
) -> None:
    """Offline proof: with no fake OIDC running at all, daemon identity
    resolution reads settings only; the daemon application module imports
    without the login module ever loading (checked in a clean subprocess —
    this test file itself imports login, so the parent's sys.modules would
    lie)."""

    import subprocess

    home = _home(tmp_path)
    write_settings_owner("offline-owner", environ={"MOBE_HOME": str(home)})
    probe = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys, mobe.core.app.application\n"
            "forbidden = [\n"
            "    'mobe.login',\n"
            "    'mobe.core.domain.cells.kinds.user.onboarding.worker',\n"
            "    'mobe.core.domain.cells.kinds.user.onboarding.credentials',\n"
            "]\n"
            "loaded = [name for name in forbidden if name in sys.modules]\n"
            "assert loaded == [], loaded\n",
        ],
        capture_output=True,
        text=True,
        env=_probe_environment(),
        cwd=str(_SRC_ROOT.parent),
        timeout=120,
    )
    assert probe.returncode == 0, probe.stderr
    assert resolve_node_owner({"MOBE_OWNER": ""}, mobe_home=home) == "offline-owner"
    assert not credential_path({"MOBE_HOME": str(home)}, mobe_home=home).exists()


def test_persisted_reserved_owner_loads_at_startup(tmp_path: Path) -> None:
    home = _home(tmp_path)
    (home / "settings.json").write_text(
        '{"version": 1, "owner": "a.persisted"}\n', encoding="utf-8"
    )
    assert node_owner_or_none({}, mobe_home=home) == "a.persisted"


@pytest.mark.parametrize(
    "owner",
    [
        "u.ou_" + "b" * 32,
        "u.6f8b1d21-33a8-4688-a32e-b1b23e87d5d9",
        "d." + "b" * 32,
        "a." + "a" * 26,
        # Case-insensitive reservation (APFS): uppercase variants are refused too.
        "U.OU_" + "B" * 32,
        "D." + "B" * 32,
        "A." + "A" * 26,
    ],
)
def test_settings_write_boundaries_reject_exact_identity_id_shapes(
    tmp_path: Path, owner: str
) -> None:
    home = _home(tmp_path)
    with pytest.raises(ValueError, match="identity id shape"):
        write_settings_owner(owner, mobe_home=home)
    with pytest.raises(ValueError, match="identity id shape"):
        write_settings_identity(
            owner,
            mode="casdoor",
            issuer="https://issuer.example",
            mobe_home=home,
        )


@pytest.mark.parametrize("owner", ["d.lane@example.com", "a.smith@x", "u.zhang"])
def test_settings_write_boundaries_accept_id_prefix_lookalikes(
    tmp_path: Path, owner: str
) -> None:
    first = tmp_path / "one"
    second = tmp_path / "two"
    first.mkdir(mode=0o700)
    second.mkdir(mode=0o700)
    write_settings_owner(owner, mobe_home=first)
    write_settings_identity(
        owner,
        mode="casdoor",
        issuer="https://issuer.example",
        mobe_home=second,
    )
    assert node_owner_or_none({}, mobe_home=first) == owner
    assert node_owner_or_none({}, mobe_home=second) == owner


# -- T13: no issuer literal in the new code ---------------------------------------------


def test_t13_no_issuer_literal_outside_default_profile() -> None:
    """U1 T9 already scans all of src/; this pins the new/edited files by
    name so the tripwire visibly covers them (spec T13).

    The default profile may name the issuer host exactly once; the login
    code may not name it at all.
    """

    profile = "mobe/core/app/configuration/network_profile.py"
    for relative in (
        "mobe/core/app/login/flow.py",
        "mobe/core/app/login/oidc.py",
        profile,
        "mobe/cli/commands/login/commands.py",
    ):
        text = (_SRC_ROOT / relative).read_text(encoding="utf-8")
        if relative == profile:
            assert text.count(_ISSUER_LITERAL) == 1
        else:
            assert _ISSUER_LITERAL not in text, relative


# -- U2b: every outbound request identifies itself ----------------------------------------


def test_u2b_every_request_carries_the_mobe_user_agent(tmp_path: Path) -> None:
    """The Cloudflare edge in front of the real issuer rejects urllib's default
    ``Python-urllib/3.x`` with HTTP 403 (error 1010).  Discovery, device-auth,
    every token poll, userinfo and refresh must all carry the one module
    constant — removing the header from ``_request_json`` turns this red."""

    assert USER_AGENT.startswith("mobe-login/")
    assert "urllib" not in USER_AGENT.lower()
    home = _home(tmp_path)
    with fake_oidc() as server:
        _seed_credential(home, server.issuer)
        refresh_access_token(
            _profile_for(server),
            environ={"MOBE_HOME": str(home), "MOBE_OWNER": ""},
            mobe_home=home,
        )
        records = server.records
    assert {record.path for record in records} >= {
        "/.well-known/openid-configuration",
        "/api/token",
    }
    assert len(records) >= 2
    assert [record.user_agent for record in records] == [USER_AGENT] * len(records)


def test_u2b_discovery_403_names_the_user_agent_and_writes_nothing(
    tmp_path: Path,
) -> None:
    """A 403 with an HTML body at discovery is what the edge filter returns;
    the report must say HTTP 403, point at an edge filter and name the
    User-Agent that was sent, instead of a bare DISCOVERY_UNAVAILABLE."""

    home = _home(tmp_path)
    with fake_oidc(FakeOidcConfig(discovery_status=403)) as server:
        target = _seed_credential(home, server.issuer)
        before = target.read_bytes()
        with pytest.raises(LoginError) as caught:
            refresh_access_token(
                _profile_for(server),
                environ={"MOBE_HOME": str(home), "MOBE_OWNER": ""},
                mobe_home=home,
            )
    assert caught.value.code == "DISCOVERY_UNAVAILABLE"
    message = str(caught.value)
    assert "HTTP 403" in message
    assert "edge filter" in message
    assert USER_AGENT in message
    assert target.read_bytes() == before
    assert not (home / "settings.json").exists()


def test_all_proxy_only_shell_routes_the_whole_login_through_the_proxy(
    tmp_path: Path, monkeypatch
) -> None:
    import urllib.request

    for name in (
        "HTTP_PROXY", "http_proxy", "HTTPS_PROXY", "https_proxy",
        "ALL_PROXY", "all_proxy", "NO_PROXY", "no_proxy",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(urllib.request, "_opener", None)
    home = _home(tmp_path)
    proxy = _ForwardingProxy()
    try:
        monkeypatch.setenv("ALL_PROXY", proxy.url)
        with fake_oidc() as server:
            _seed_credential(home, server.issuer)
            access = refresh_access_token(
                _profile_for(server),
                environ={"MOBE_HOME": str(home), "MOBE_OWNER": ""},
                mobe_home=home,
            )
    finally:
        proxy.close()
    assert access == "fake-access-token-1"
    token_polls = [line for line in proxy.seen if line.startswith("POST ") and line.endswith("/api/token")]
    assert len(token_polls) == 1, proxy.seen
    assert any("/.well-known/openid-configuration" in line for line in proxy.seen), proxy.seen


# -- M2 T11: identity credential worker boundaries --------------------------------------


_IDENTITY_CREDENTIAL_CALLS = frozenset(
    {
        "read_login_credential",
        "read_identity_credential",
        "write_login_credential",
        "write_identity_credential",
        "identity_credential_path",
    }
)


def _identity_credential_offenders(sources: dict[str, str]) -> dict[str, list[int]]:
    from tests.integration.native_harnesses.resident_scan import (
        _literal,
        ambiguous_shared_root,
        exact_shared_root_document,
        legacy_path,
    )

    shared_origins = exact_shared_root_document()["non_daemon"]

    def forbidden(target: str) -> bool:
        parent, _, name = target.rpartition(".")
        if parent in {"mobe.identity", "mobe.identity.interface"} and name in _IDENTITY_CREDENTIAL_CALLS:
            return True
        if target == "mobe.identity.impl" or target.startswith("mobe.identity.impl."):
            return True
        if not target.startswith("mobe."):
            return False
        path = target.removeprefix("mobe.").replace(".", "/") + ".py"
        if ambiguous_shared_root(path):
            return shared_origins.get(path, {}).get("old", "").startswith("identity/impl/")
        return legacy_path(path).startswith("identity/impl/")

    offenders: dict[str, list[int]] = {}
    for relative, source in sorted(sources.items()):
        module = "mobe." + relative.removesuffix(".py").replace("/", ".")
        package = module.rpartition(".")[0]
        lines: set[int] = set()
        for node in ast.walk(ast.parse(source, filename=relative)):
            if isinstance(node, ast.Import):
                if any(forbidden(alias.name) for alias in node.names):
                    lines.add(node.lineno)
            elif isinstance(node, ast.ImportFrom):
                provider = node.module or ""
                if node.level:
                    provider = resolve_name("." * node.level + provider, package)
                if forbidden(provider) or any(forbidden(f"{provider}.{alias.name}") for alias in node.names):
                    lines.add(node.lineno)
            elif isinstance(node, ast.Call):
                function = node.func
                name = (
                    function.id
                    if isinstance(function, ast.Name)
                    else function.attr
                    if isinstance(function, ast.Attribute)
                    else None
                )
                if name in _IDENTITY_CREDENTIAL_CALLS:
                    lines.add(node.lineno)
            elif isinstance(node, (ast.Assign, ast.AnnAssign)) and isinstance(node.value, ast.Dict):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                if not any(
                    isinstance(target, ast.Name) and target.id in {"_FACADE_EXPORTS", "_EXPORTS"}
                    for target in targets
                ):
                    continue
                for key, value in zip(node.value.keys, node.value.values, strict=True):
                    if not isinstance(value, ast.Tuple) or len(value.elts) != 2:
                        continue
                    public_name = _literal(key)
                    provider, symbol = map(_literal, value.elts)
                    if not isinstance(provider, str):
                        continue
                    if (
                        forbidden(provider)
                        or (isinstance(symbol, str) and (
                            symbol in _IDENTITY_CREDENTIAL_CALLS or forbidden(f"{provider}.{symbol}")
                        ))
                        or (isinstance(public_name, str) and public_name in _IDENTITY_CREDENTIAL_CALLS)
                    ):
                        lines.add(value.lineno)
        if lines:
            offenders[relative] = sorted(lines)
    return offenders


def _daemon_credential_sources(root: Path) -> dict[str, str]:
    from tests.integration.native_harnesses.resident_scan import in_live_resident_scope, live_origins

    origins = live_origins()
    sources = {}
    for top in ("daemon", "core"):
        for path in sorted((root / top).rglob("*.py")):
            relative = path.relative_to(root).as_posix()
            if in_live_resident_scope(relative, origins):
                sources[relative] = path.read_text(encoding="utf-8")
    return sources


def test_t11_daemon_never_imports_identity_credential_impl_or_calls_its_readers() -> None:
    sources = _daemon_credential_sources(_SRC_ROOT / "mobe")
    assert "daemon/interface.py" in sources
    assert "core/app/application/onboarding/lifecycle/ownerless.py" in sources
    assert _identity_credential_offenders(sources) == {}
    planted = {
        "daemon/impl/onboarding_probe.py": (
            "from mobe.core.domain.cells.kinds.user.onboarding.credentials import "
            "read_login_credential\n"
            "def resident(home):\n"
            "    return read_login_credential(home)\n"
        )
    }
    assert _identity_credential_offenders(planted) == {
        "daemon/impl/onboarding_probe.py": [1, 3]
    }


def test_t11_identity_credential_ast_rejects_private_imports_and_bindings() -> None:
    sources = {
        "core/app/application/onboarding/lifecycle/ownerless.py": (
            "from .....domain.cells.kinds.user.onboarding.credentials import credential_path\n"
            "import mobe.core.domain.cells.kinds.user.onboarding.credentials.credential_store\n"
            "from mobe.core.domain.cells.kinds.user.onboarding import worker\n"
            "from mobe.core.domain.cells.kinds.user.onboarding import service\n"
            "from mobe.core.app.identity.impl import identity_transaction\n"
            "from mobe.core.domain.cells.kinds.user.device import machine_binding\n"
            "from mobe.identity import write_identity_credential as writer\n"
            "from mobe.identity.impl import onboarding\n"
            "from mobe.identity import IdentityCredentialService\n"
        ),
        "daemon/interface.py": (
            "_FACADE_EXPORTS = {\n"
            "    'service': ('mobe.identity', 'IdentityCredentialService'),\n"
            "    'store': ('mobe.core.domain.cells.kinds.user.onboarding.credentials', None),\n"
            "    'reader': ('mobe.identity', 'read_identity_credential'),\n"
            "    'store_alias': ('mobe.core.domain.cells.kinds.user.onboarding', 'credentials'),\n"
            "}\n"
        ),
        "core/app/__init__.py": (
            "_EXPORTS = {'reader': ('mobe.' + 'identity', 'read_' + 'identity_credential')}\n"
        ),
    }
    assert _identity_credential_offenders(sources) == {
        "core/app/__init__.py": [1],
        "core/app/application/onboarding/lifecycle/ownerless.py": list(range(1, 9)),
        "daemon/interface.py": [3, 4, 5],
    }
    for name in _IDENTITY_CREDENTIAL_CALLS:
        calls = {"daemon/interface.py": f"{name}()\nidentity.{name}()\n"}
        assert _identity_credential_offenders(calls) == {"daemon/interface.py": [1, 2]}


def test_t11_identity_credential_ast_scans_unregistered_daemon_sources(tmp_path: Path) -> None:
    probe = "from mobe.identity import write_identity_credential as writer\n"
    paths = (
        "daemon/new_probe.py",
        "core/app/application/onboarding/new_probe.py",
        "core/runtime/harness/new_probe.py",
        "core/runtime/new_probe.py",
    )
    non_daemon = "core/app/bootstrap/daemon_spawn.py"
    for relative in (*paths, non_daemon):
        path = tmp_path / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(probe, encoding="utf-8")
    sources = _daemon_credential_sources(tmp_path)
    assert set(sources) == set(paths)
    assert _identity_credential_offenders(sources) == dict.fromkeys(paths, [1])


def test_t11_daemon_runtime_reads_settings_not_the_credential_canary(
    tmp_path: Path,
) -> None:
    home = _home(tmp_path)
    secrets = home / "secrets"
    secrets.mkdir(mode=0o700)
    canary = secrets / "login.json"
    canary_text = '{"version": 1, "refreshToken": "canary-refresh-token"}\n'
    canary.write_text(canary_text, encoding="utf-8")
    write_settings_owner("offline-owner", mobe_home=home)
    probe = subprocess.run(
        [
            sys.executable,
            "-c",
            "import os, sys\n"
            "from pathlib import Path\n"
            "home = Path(sys.argv[1])\n"
            "canary = Path(sys.argv[2])\n"
            "canary_real = os.path.realpath(os.fspath(canary))\n"
            "def hook(event, args):\n"
            "    if event not in {'open', 'os.open'} or not args:\n"
            "        return\n"
            "    value = args[0]\n"
            "    if not isinstance(value, (str, bytes, os.PathLike)):\n"
            "        return\n"
            "    if os.path.realpath(os.fsdecode(value)) == canary_real:\n"
            "        raise RuntimeError('daemon read the identity credential')\n"
            "sys.addaudithook(hook)\n"
            "from mobe.daemon import resolve_node_owner\n"
            "assert resolve_node_owner({'MOBE_OWNER': ''}, mobe_home=home) == 'offline-owner'\n"
            "import mobe.core.app.application\n"
            "forbidden = [\n"
            "    'mobe.core.domain.cells.kinds.user.onboarding.worker',\n"
            "    'mobe.core.domain.cells.kinds.user.onboarding.credentials',\n"
            "]\n"
            "loaded = [name for name in forbidden if name in sys.modules]\n"
            "assert loaded == [], loaded\n",
            str(home),
            str(canary),
        ],
        capture_output=True,
        text=True,
        env=_probe_environment(source_path=True),
        cwd=str(_SRC_ROOT.parent),
        timeout=120,
    )
    assert probe.returncode == 0, probe.stderr
    assert canary.read_text(encoding="utf-8") == canary_text


def test_t11_public_identity_proxy_loads_no_worker_credentials_daemon_or_shell() -> None:
    probe = (
        "import sys\n"
        "from mobe.identity import (\n"
        "    AuthProfile,\n"
        "    CommitPermit,\n"
        "    IdentityCredentialService,\n"
        "    IdentityRecordError,\n"
        "    read_identity_admission,\n"
        "    read_identity_snapshot,\n"
        ")\n"
        "assert IdentityCredentialService and AuthProfile and CommitPermit\n"
        "assert IdentityRecordError and read_identity_admission and read_identity_snapshot\n"
        "forbidden = [\n"
        "    'mobe.core.domain.cells.kinds.user.onboarding.worker',\n"
        "    'mobe.core.domain.cells.kinds.user.onboarding.credentials',\n"
        "    'mobe.daemon',\n"
        "    'mobe.shell',\n"
        "]\n"
        "loaded = [name for name in forbidden if name in sys.modules]\n"
        "assert loaded == [], loaded\n"
    )
    probe_result = subprocess.run(
        [sys.executable, "-c", probe],
        capture_output=True,
        text=True,
        env=_probe_environment(source_path=True),
        cwd=str(_SRC_ROOT.parent),
        timeout=120,
    )
    assert probe_result.returncode == 0, probe_result.stderr


def test_t11_bootstrap_runtime_import_loads_no_worker_credentials_or_shell() -> None:
    probe = (
        "import sys\n"
        "from mobe.core.app.onboarding.runtime import (\n"
        "    BootstrapError,\n"
        "    BootstrapRuntime,\n"
        ")\n"
        "assert BootstrapRuntime and BootstrapError\n"
        "forbidden = [\n"
        "    'mobe.core.domain.cells.kinds.user.onboarding.worker',\n"
        "    'mobe.core.domain.cells.kinds.user.onboarding.credentials',\n"
        "    'mobe.shell',\n"
        "]\n"
        "loaded = [name for name in forbidden if name in sys.modules]\n"
        "assert loaded == [], loaded\n"
    )
    probe_result = subprocess.run(
        [sys.executable, "-c", probe],
        capture_output=True,
        text=True,
        env=_probe_environment(source_path=True),
        cwd=str(_SRC_ROOT.parent),
        timeout=120,
    )
    assert probe_result.returncode == 0, probe_result.stderr


def test_t11_bootstrap_admission_never_opens_the_credential_canary(
    tmp_path: Path,
) -> None:
    home = _home(tmp_path)
    secrets = home / "secrets"
    secrets.mkdir(mode=0o700)
    canary = secrets / "login.json"
    canary_text = '{"version": 1, "refreshToken": "canary-refresh-token"}\n'
    canary.write_text(canary_text, encoding="utf-8")
    probe = subprocess.run(
        [
            sys.executable,
            "-c",
            "import os, sys\n"
            "from pathlib import Path\n"
            "home = Path(sys.argv[1])\n"
            "canary = Path(sys.argv[2])\n"
            "canary_real = os.path.realpath(os.fspath(canary))\n"
            "def hook(event, args):\n"
            "    if event not in {'open', 'os.open'} or not args:\n"
            "        return\n"
            "    value = args[0]\n"
            "    if not isinstance(value, (str, bytes, os.PathLike)):\n"
            "        return\n"
            "    if os.path.realpath(os.fsdecode(value)) == canary_real:\n"
            "        raise RuntimeError('daemon read the identity credential')\n"
            "sys.addaudithook(hook)\n"
            "from mobe.core.app.onboarding.runtime import BootstrapRuntime\n"
            "state = home / 'state'\n"
            "runtime = BootstrapRuntime.admit(\n"
            "    home=home, state_dir=state, socket_path=home / 'ipc.sock'\n"
            ")\n"
            "try:\n"
            "    assert runtime.phase == 'awaiting-auth'\n"
            "finally:\n"
            "    runtime.close()\n"
            "assert not (state / 'bootstrap.json').exists()\n"
            "forbidden = [\n"
            "    'mobe.core.domain.cells.kinds.user.onboarding.worker',\n"
            "    'mobe.core.domain.cells.kinds.user.onboarding.credentials',\n"
            "    'mobe.shell',\n"
            "]\n"
            "loaded = [name for name in forbidden if name in sys.modules]\n"
            "assert loaded == [], loaded\n",
            str(home),
            str(canary),
        ],
        capture_output=True,
        text=True,
        env=_probe_environment(source_path=True),
        cwd=str(_SRC_ROOT.parent),
        timeout=120,
    )
    assert probe.returncode == 0, probe.stderr
    assert canary.read_text(encoding="utf-8") == canary_text


def test_t11_worker_protocol_output_and_receipts_carry_no_credential_secrets(
    tmp_path: Path, monkeypatch
) -> None:
    from dataclasses import asdict
    from mobe.core.app.identity.impl.identity_transaction import IdentityTransactionLock
    from mobe.core.domain.cells.kinds.user.onboarding.ports import (
        AuthProfile,
        CommitPermit,
        IdentitySnapshot,
    )
    from mobe.core.domain.cells.kinds.user.onboarding.service import IdentityCredentialService

    class RecordingService(IdentityCredentialService):
        def __init__(self) -> None:
            super().__init__()
            self.outputs: list[dict[str, object]] = []

        def begin(self, **kwargs):
            response = super().begin(**kwargs)
            self.outputs.append(asdict(response))
            return response

        def poll_public(self, operation_id: str):
            response = super().poll_public(operation_id)
            self.outputs.append(asdict(response))
            return response

    monkeypatch.delenv("MOBE_OWNER", raising=False)
    home = _home(tmp_path)
    with fake_oidc(FakeOidcConfig(pending_polls=1)) as server:
        profile = AuthProfile(issuer=server.issuer, client_id="fake-client-id")
        permit = CommitPermit(
            operation_id="op-secret-scan",
            nonce="nonce-secret-scan",
            home=home,
            issuer=profile.issuer,
            client_id=profile.client_id,
            expected_identity=IdentitySnapshot(),
            expires_at=int(time.time()) + 600,
            bootstrap=True,
        )
        lock = IdentityTransactionLock.acquire(home)
        service = RecordingService()
        try:
            begin = service.begin(
                profile=profile, home=home, permit=permit, lock_fd=None
            )
            pending = service.poll_public(begin.operation_id)
            committed = service.poll_public(begin.operation_id)
            stderr = service.stderr_text()
        finally:
            service.close()
            lock.close()
        assert pending.state == "pending"
        assert committed.state == "committed"
        observed = json.dumps(service.outputs)
        observed += json.dumps(
            {
                "pending": pending.receipt,
                "committed": committed.receipt,
                "error": committed.error_message,
            }
        )
        observed += stderr
        for secret in (
            server.config.device_code,
            server.config.access_token,
            server.config.refresh_token,
            server.config.id_token,
        ):
            assert secret not in observed
    credential = json.loads((home / "secrets" / "login.json").read_text(encoding="utf-8"))
    assert credential["refreshToken"] == server.config.refresh_token
    assert "accessToken" not in credential
