"""Exact resident inventory and fail-closed scan regression checks."""

from pathlib import Path

import pytest

from . import resident_scan
from .resident_metadata import (
    HISTORICAL_ROWS,
    _SERVICE_CONNECT_RESIDENT_ORIGIN,
    _SERVICE_CONNECT_RESIDENT_STUBS,
)
from .resident_scan import (
    _LOGIN_PATTERN,
    ambiguous_shared_root,
    declared_legacy_path,
    exact_non_daemon_sources,
    exact_shared_root_document,
    in_live_resident_scope,
    live_ledger_paths,
    live_origins,
    live_path,
    native_scan_sources as _scan_sources,
    native_resident_offenders as resident_offenders,
)
from .test_native_resident_tripwires import NATIVE_ORIGINS


def test_daemon_inventory_matches_live_tree() -> None:
    root = Path(__file__).resolve().parents[3] / "src" / "mobe"
    live = {
        path.relative_to(root).as_posix()
        for top in ("daemon", "core")
        for path in (root / top).rglob("*.py")
    }
    projected = {
        path for path in live_ledger_paths(NATIVE_ORIGINS, HISTORICAL_ROWS).values()
        if path.startswith(("daemon/", "core/"))
    }
    assert HISTORICAL_ROWS <= set(NATIVE_ORIGINS)
    assert all(not (root / path).exists() for path in HISTORICAL_ROWS)
    assert projected <= live
    origins = live_origins()
    unclassified = {path for path in live - set(origins) if in_live_resident_scope(path, origins)}
    assert unclassified == set()


def test_exact_shared_root_document_schema_and_summary() -> None:
    document = exact_shared_root_document()
    assert document["schema"] == 1
    source = document["source"]
    for field in ("head", "layout_blob"):
        assert len(source[field]) == 40 and all(c in "0123456789abcdef" for c in source[field])
    assert source["generated_by"].endswith("shared_root_sources.py generate")
    for row in document["non_daemon"].values():
        assert set(row) == {"old", "commit"} and len(row["commit"]) == 40
    for row in document["new_package_inits"].values():
        assert set(row) == {"commit"} and len(row["commit"]) == 40
    summary = document["summary"]
    assert summary["non_daemon_renamed"] == len(document["non_daemon"])
    assert summary["new_package_inits"] == len(document["new_package_inits"])
    assert summary["new_modules"] == []
    assert summary["ambiguous"] == (
        summary["daemon_renamed"] + summary["non_daemon_renamed"]
        + summary["new_package_inits"] + len(summary["new_modules"])
    )


def test_forged_exemption_cannot_cover_unambiguous_daemon_landing(tmp_path, monkeypatch) -> None:
    path = tmp_path / "mobe/core/edge/api/ipc/unregistered_reader.py"
    path.parent.mkdir(parents=True)
    path.write_text("VALUE = 1\n")
    monkeypatch.setattr(resident_scan, "_EXACT_NON_DAEMON", {"core/edge/api/ipc/unregistered_reader.py"})
    assert resident_offenders(tmp_path, _LOGIN_PATTERN)[path] == [1]


def test_forged_exemption_cannot_cover_declared_resident_row(tmp_path, monkeypatch) -> None:
    path = tmp_path / "mobe/core/edge/api/ipc/router.py"
    path.parent.mkdir(parents=True)
    path.write_text("value = read_login_credential()\n")
    monkeypatch.setattr(resident_scan, "_EXACT_NON_DAEMON", {"core/edge/api/ipc/router.py"})
    assert resident_offenders(tmp_path, _LOGIN_PATTERN)[path] == [1]


def test_exact_shared_root_sources_match_live_tree_and_ledger() -> None:
    root = Path(__file__).resolve().parents[3] / "src" / "mobe"
    document = exact_shared_root_document()
    exact = exact_non_daemon_sources()
    assert exact == set(document["non_daemon"]) | set(document["new_package_inits"])
    assert exact.isdisjoint(set(live_origins()))
    for path in exact:
        assert (root / path).is_file(), path
        assert ambiguous_shared_root(path), path
    for path, row in document["non_daemon"].items():
        assert not row["old"].startswith("daemon/"), path
        assert row["old"].startswith(("identity/", "shell/", "biz/")), path
    for path in document["new_package_inits"]:
        assert path.endswith("/__init__.py"), path


def test_live_projection_is_complete_one_to_one_with_original_attribution() -> None:
    root = Path(__file__).resolve().parents[3] / "src" / "mobe"
    rows = live_ledger_paths(NATIVE_ORIGINS, HISTORICAL_ROWS)
    assert len(set(rows.values())) == len(rows), "no collisions and no new identities"
    projected = live_origins()
    for old, new in rows.items():
        if new.startswith(("daemon/", "core/")):
            assert (root / new).is_file(), old
        if not old.startswith("core/"):
            assert declared_legacy_path(new) == old
        assert projected[new] == NATIVE_ORIGINS[old]


def test_user_delivery_initializer_retires_only_with_exact_replacement_and_history(monkeypatch) -> None:
    from . import resident_metadata, test_native_resident_tripwires

    legacy = "daemon/impl/adapters/user_delivery/"
    old = legacy + "__init__.py"
    new = "core/domain/messaging/user_delivery/__init__.py"
    neighbor = legacy + "unrelated.py"
    prior = ("other-original", ("src/mobe/squire/",))
    replacement = ("resident", ("src/mobe/core/domain/messaging/user_delivery/",))
    history = frozenset(legacy + name for name in ("actor.py", "ledger_actor.py", "receiver.py"))
    origins = {old: prior, new: replacement}
    monkeypatch.setattr(test_native_resident_tripwires, "NATIVE_ORIGINS", origins)
    monkeypatch.setattr(resident_metadata, "HISTORICAL_ROWS", frozenset())
    with pytest.raises(ValueError, match="relocation collision"):
        live_origins()
    monkeypatch.setattr(resident_metadata, "HISTORICAL_ROWS", history)
    assert live_ledger_paths({old: prior}, history) == {old: new}
    assert live_ledger_paths(origins | {new: prior}, history)[old] == new
    assert live_ledger_paths(origins, history) == {new: new}
    assert live_origins() == origins
    assert _scan_sources({new: "value = read_login_credential()\n"}, _LOGIN_PATTERN) == {new: [1]}
    origins.update({neighbor: prior, live_path(neighbor): replacement})
    with pytest.raises(ValueError, match="relocation collision"):
        live_origins()


def test_projected_current_paths_stay_fail_closed() -> None:
    path = live_path("daemon/impl/ipc/router.py")
    assert path == "core/edge/api/ipc/router.py"
    assert _scan_sources({path: "value = read_login_credential()\n"}, _LOGIN_PATTERN) == {path: [1]}
    unknown = "core/edge/api/ipc/unregistered_reader.py"
    assert _scan_sources({unknown: "VALUE = 1\n"}, _LOGIN_PATTERN) == {unknown: [1]}


def test_unregistered_file_at_daemon_landing_fails_real_file_scan(tmp_path) -> None:
    path = tmp_path / "mobe/core/edge/api/ipc/unregistered_reader.py"
    path.parent.mkdir(parents=True)
    path.write_text("VALUE = 1\n")
    assert resident_offenders(tmp_path, _LOGIN_PATTERN)[path] == [1]


def test_unregistered_new_identity_without_any_landing_fails_closed(tmp_path) -> None:
    path = tmp_path / "mobe/core/edge/adapters/provider/magpie/unregistered.py"
    path.parent.mkdir(parents=True)
    path.write_text("VALUE = 1\n")
    assert resident_offenders(tmp_path, _LOGIN_PATTERN)[path] == [1]


def test_unregistered_shared_root_file_fails_real_file_scan(tmp_path) -> None:
    top = tmp_path / "mobe/core/app/unregistered_shared.py"
    top.parent.mkdir(parents=True)
    top.write_text("VALUE = 1\n")
    nested = tmp_path / "mobe/core/app/bootstrap/nested/unregistered_shared.py"
    nested.parent.mkdir(parents=True)
    nested.write_text("VALUE = 1\n")
    offenders = resident_offenders(tmp_path, _LOGIN_PATTERN)
    assert offenders[top] == [1]
    assert offenders[nested] == [1]


def test_exact_non_daemon_shared_root_files_stay_out_of_resident_scope(tmp_path) -> None:
    proven = [
        tmp_path / "mobe/core/app/identity/impl/identity_slug.py",
        tmp_path / "mobe/core/app/pac/__init__.py",
    ]
    unknown = tmp_path / "mobe/core/app/unregistered_shared.py"
    for path in proven + [unknown]:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("VALUE = 1\n")
    offenders = resident_offenders(tmp_path, _LOGIN_PATTERN)
    assert all(path not in offenders for path in proven)
    assert offenders[unknown] == [1]


def test_non_daemon_landing_neighbor_stays_out_of_resident_scope(tmp_path) -> None:
    shell = tmp_path / "mobe/core/app/login/unregistered_shell.py"
    shell.parent.mkdir(parents=True)
    shell.write_text("VALUE = 1\n")
    daemon = tmp_path / "mobe/core/edge/api/ipc/unregistered_reader.py"
    daemon.parent.mkdir(parents=True)
    daemon.write_text("VALUE = 1\n")
    offenders = resident_offenders(tmp_path, _LOGIN_PATTERN)
    assert shell not in offenders
    assert offenders[daemon] == [1]


def test_service_connect_stubs_have_exact_resident_manifest_role() -> None:
    # The P0 stubs are filled by the slices; they keep their exact resident
    # role (so the strict resident scan applies) and must still exist.
    source_root = Path(__file__).resolve().parents[3] / "src" / "mobe"
    for path in _SERVICE_CONNECT_RESIDENT_STUBS:
        assert NATIVE_ORIGINS[path] == ("resident", _SERVICE_CONNECT_RESIDENT_ORIGIN)
        assert (source_root / live_path(path)).is_file()


def test_service_connect_manifest_stays_fail_closed() -> None:
    path = "daemon/impl/service_connect/unclassified.py"
    assert _scan_sources({path: ""}, _LOGIN_PATTERN) == {path: [1]}


def test_missing_native_resident_file_cannot_reduce_the_tripwire(tmp_path):
    missing = tmp_path / "mobe/core/edge/api/ipc/router.py"
    assert missing in resident_offenders(tmp_path, _LOGIN_PATTERN)


@pytest.mark.parametrize(
    "path",
    [
        "daemon/impl/composition/agent_pins/__init__.py",
        "daemon/impl/composition/agent_pins/facade.py",
        "daemon/impl/request_catalog/adapter/pins.py",
        "daemon/impl/request_catalog/agent/authority/__init__.py",
    ],
)
def test_retired_pin_files_are_historical_rows_with_append_only_origins(path):
    assert path in HISTORICAL_ROWS
    assert path in NATIVE_ORIGINS
    assert not (Path(__file__).resolve().parents[3] / "src" / "mobe" / path).exists()


@pytest.mark.parametrize("cluster", ["kernel/impl/facts", "kernel/impl/processes"])
def test_physical_new_lower_cluster_files_are_not_hidden_by_known_origin_paths(tmp_path, cluster):
    path = tmp_path / "mobe" / cluster / "new_auth.py"
    path.parent.mkdir(parents=True)
    path.write_text("VALUE = 1\n")
    assert resident_offenders(tmp_path, _LOGIN_PATTERN)[path] == [1]


def test_gui_resident_modules_reject_login_credential_reads():
    for path in (
        'daemon/impl/harnesses/runtime/native_auth.py',
        'daemon/impl/request_catalog/agent/destroy/__init__.py',
        'daemon/impl/request_catalog/agent/destroy/specs.py',
        'daemon/impl/request_catalog/agent/destroy/examples.py',
        'daemon/impl/adapters/lark/credentials/chat_names.py',
        'daemon/impl/composition/agent_pins/__init__.py',
        'daemon/impl/composition/agent_pins/facade.py',
        'daemon/impl/operations/adapter_removal/__init__.py',
        'daemon/impl/operations/adapter_removal/journal.py',
        'daemon/impl/operations/adapter_removal/service.py',
        'daemon/impl/operations/adapter_removal/transaction.py',
        'daemon/impl/request_catalog/adapter/removal/__init__.py',
        'daemon/impl/request_catalog/adapter/removal/specs.py',
        'daemon/impl/request_catalog/adapter/removal/examples.py',
        'daemon/impl/adapters/lark/credentials/authorization/receipts.py',
        'daemon/impl/adapters/lark/credentials/onboard/__init__.py',
        'daemon/impl/adapters/lark/credentials/onboard/journal.py',
        'daemon/impl/adapters/lark/credentials/onboard/service.py',
        'daemon/impl/adapters/lark/credentials/onboard/worker.py',
        'daemon/impl/request_catalog/adapter/authorization.py',
        'daemon/impl/request_catalog/adapter/identities.py',
        'daemon/impl/request_catalog/adapter/registration.py',
        'daemon/impl/request_catalog/adapter/routes/__init__.py',
        'daemon/impl/request_catalog/adapter/routes/examples.py',
        'daemon/impl/request_catalog/agent/provider_auth/__init__.py',
    ):
        assert _scan_sources({path: "value = read_login_credential()\n"}, _LOGIN_PATTERN) == {path: [1]}


def test_identity_binding_request_modules_remain_resident_and_fail_closed() -> None:
    paths = [
        "daemon/impl/request_catalog/identity/binding/__init__.py",
        "daemon/impl/request_catalog/identity/binding/examples.py",
        "daemon/impl/request_catalog/identity/binding/specs.py",
        "daemon/impl/request_catalog/identity/binding/unclassified.py",
    ]
    for path in paths[:3]:
        assert NATIVE_ORIGINS[path][0] == "resident"
    assert _scan_sources({path: "value = read_login_credential()\n" for path in paths}, _LOGIN_PATTERN) == {
        path: [1] for path in paths
    }


def test_workflow_context_modules_are_resident_and_unknown_neighbors_fail_closed() -> None:
    paths = ["daemon/impl/request_catalog/workflow/__init__.py",
             "daemon/impl/request_catalog/workflow/examples.py",
             "daemon/impl/request_catalog/workflow/unclassified.py"]
    for path in paths[:2]:
        assert NATIVE_ORIGINS[path][0] == "resident"
    assert _scan_sources({path: "value = read_login_credential()\n" for path in paths}, _LOGIN_PATTERN) == {
        path: [1] for path in paths
    }
    assert _scan_sources({paths[2]: "value = 1\n"}, _LOGIN_PATTERN) == {paths[2]: [1]}


@pytest.mark.parametrize('filename', ['__init__.py', 'specs.py', 'examples.py'])
def test_grant_simulation_catalog_modules_remain_resident(filename):
    path = f'daemon/impl/request_catalog/agent/grant_simulation/{filename}'
    assert NATIVE_ORIGINS[path] == ('resident', ('new-module: grant simulation daemon requests',))
    assert _scan_sources({path: 'value = read_login_credential()\n'}, _LOGIN_PATTERN) == {path: [1]}


def test_unknown_grant_simulation_catalog_module_is_not_exempt():
    path = 'daemon/impl/request_catalog/agent/grant_simulation/unreviewed.py'
    assert _scan_sources({path: 'value = 1\n'}, _LOGIN_PATTERN) == {path: [1]}
    assert _scan_sources({path: 'value = read_login_credential()\n'}, _LOGIN_PATTERN) == {path: [1]}

@pytest.mark.parametrize('filename', ['__init__.py', 'examples.py'])
def test_pac_gc_preview_catalog_modules_remain_resident(filename):
    path = f'daemon/impl/request_catalog/pac_gc/{filename}'
    assert NATIVE_ORIGINS[path] == ('resident', ('new-module: PAC GC preview request',))
    assert _scan_sources({path: 'value = read_login_credential()\n'}, _LOGIN_PATTERN) == {path: [1]}


def test_unknown_pac_gc_catalog_module_is_not_exempt():
    path = 'daemon/impl/request_catalog/pac_gc/unreviewed.py'
    assert _scan_sources({path: 'value = 1\n'}, _LOGIN_PATTERN) == {path: [1]}
    assert _scan_sources({path: 'value = read_login_credential()\n'}, _LOGIN_PATTERN) == {path: [1]}


@pytest.mark.parametrize("path,origin", [
    ("daemon/impl/harnesses/model_routes/__init__.py", "new-module: configured model service launch admission"),
    ("daemon/impl/request_catalog/setup/routes.py", "new-module: configured model service operator requests"),
])
def test_model_service_modules_remain_resident(path, origin):
    assert NATIVE_ORIGINS[path] == ("resident", (origin,))
    assert _scan_sources({path: "value = 1\n"}, _LOGIN_PATTERN) == {}
    assert _scan_sources({path: "value = read_login_credential()\n"}, _LOGIN_PATTERN) == {path: [1]}


@pytest.mark.parametrize("module", ["harnesses/model_routes", "request_catalog/setup"])
def test_unknown_model_service_neighbors_are_not_exempt(module):
    path = f"daemon/impl/{module}/unreviewed.py"
    assert _scan_sources({path: "value = 1\n"}, _LOGIN_PATTERN) == {path: [1]}


@pytest.mark.parametrize("path", [
    "daemon/impl/model_probe/__init__.py",
    "daemon/impl/model_probe/network.py",
    "daemon/impl/model_probe/request.py",
    "daemon/impl/request_catalog/setup/probe.py",
])
def test_temporary_model_probe_modules_are_resident_and_cannot_read_login(path):
    assert NATIVE_ORIGINS[path] == ("resident", ("new-module: temporary model credential probe",))
    assert _scan_sources({path: "value = 1\n"}, _LOGIN_PATTERN) == {}
    assert _scan_sources({path: "value = read_login_credential()\n"}, _LOGIN_PATTERN) == {path: [1]}


def test_unknown_model_probe_module_remains_fail_closed():
    path = "daemon/impl/model_probe/unreviewed.py"
    assert _scan_sources({path: "value = 1\n"}, _LOGIN_PATTERN) == {path: [1]}


@pytest.mark.parametrize("filename", ["__init__.py", "errors.py", "launch.py"])
def test_pi_model_binding_modules_remain_resident(filename):
    path = f"daemon/impl/harnesses/pi/bindings/{filename}"
    assert NATIVE_ORIGINS[path] == ("resident", ("new-module: exact Pi model connection launch",))
    assert _scan_sources({path: "value = 1\n"}, _LOGIN_PATTERN) == {}
    assert _scan_sources({path: "value = read_login_credential()\n"}, _LOGIN_PATTERN) == {path: [1]}


def test_unknown_pi_model_binding_module_remains_fail_closed():
    path = "daemon/impl/harnesses/pi/bindings/unreviewed.py"
    assert _scan_sources({path: "value = 1\n"}, _LOGIN_PATTERN) == {path: [1]}
