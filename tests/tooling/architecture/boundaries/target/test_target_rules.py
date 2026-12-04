"""Exercise the target architecture through the complete boundary checker."""

import subprocess

import pytest

from .test_pending_face_bypass import GATE, package_tree

CLI = "mobe.shell.impl.cli.x"
PAC = "mobe.core.domain.pac.impl.x"
ADAPTER = "mobe.core.edge.adapters.harness.impl.x"
M1 = "M1/client-core"
M2 = "M2/domain-edge-app"
M4 = "M4/adapter-domain-runtime-impl"
M6 = "M6/storage-domain-impl"


def path(module):
    return "src/" + module.replace(".", "/") + ".py"


def faces(*modules):
    files = {}
    for module in modules:
        parts = module.split(".")
        for end in range(2, len(parts) + 1):
            name = ".".join(parts[:end])
            if not name.startswith("mobe.core"):
                continue
            prefix = "src/" + name.replace(".", "/")
            files[f"{prefix}/__init__.py"] = f"from {name}.interface import __all__ as __all__\n"
            files[f"{prefix}/interface.py"] = "__all__ = []\n"
    return files


def exports(package, provider):
    prefix = "src/" + package.replace(".", "/")
    return {
        path(provider): "X = 1\n",
        f"{prefix}/interface.py": f"from {provider} import X\n__all__ = ['X']\n",
        f"{prefix}/__init__.py": f"from {package}.interface import X, __all__ as __all__\n",
    }


def hits(verdict):
    return {(hit["from"], hit["forbidden"]): hit for hit in verdict["hits"]}


@pytest.mark.parametrize("statement", [
    "def later():\n    import mobe.core.engine\n",
    "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    import mobe.core.engine\n",
])
def test_literal_client_import_of_engine_is_checked_in_any_scope(statement):
    verdict = GATE.judge({**faces("mobe.core.engine"), path(CLI): statement}, M1)
    assert hits(verdict)[CLI, "engine"]["via"] == []


def test_function_local_first_hop_loads_the_import_time_closure():
    bridge = "mobe.daemon.impl.orgfs"
    files = {
        **faces("mobe.core.engine"),
        path(CLI): f"def later():\n    import {bridge}\n",
        f"src/{bridge.replace('.', '/')}/__init__.py": "import mobe.core.engine\n",
    }
    hit = hits(GATE.judge(files, M1))[CLI, "engine"]
    assert hit["via"] == [bridge, "mobe.core.engine"]

    files[f"src/{bridge.replace('.', '/')}/__init__.py"] = (
        "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    import mobe.core.engine\n"
        "def later():\n    import mobe.core.engine\n"
    )
    assert GATE.judge(files, M1)["hits"] == []


def test_domain_interface_is_an_m_rule_origin():
    module = "mobe.core.domain.pac.interface"
    files = {
        **faces("mobe.core.domain.pac", "mobe.core.edge.api"),
        path(module): "import mobe.core.edge.api\n__all__ = []\n",
    }
    assert (module, "edge") in hits(GATE.judge(files, M2))


def test_root_interface_can_be_an_origin():
    module = "mobe.core.interface"
    files = {**faces("mobe.core.engine"), path(module): "import mobe.core.engine\n__all__ = []\n"}
    rule = GATE.rules.MRule("probe/root", ("core",), ("engine",), "root face is a source")
    result = {}

    def probe(root):
        audit = GATE.Audit(root)
        report = audit.report()
        result.update({hit["from"]: hit for hit in GATE.mrules.walk(audit, rule)})
        return report

    GATE.mrules.judge(probe, files)
    assert result[module]["target"] == "mobe.core.engine"


@pytest.mark.parametrize("face", ["mobe.core.engine", "mobe.core.app"])
def test_single_module_circle_can_export_its_own_implementation(face):
    assert not GATE.judge({**faces(face), **exports(face, f"{face}.impl.types")})["red"]


@pytest.mark.parametrize("statement", [
    "import mobe.kernel.impl.primitives.x\n",
    "from mobe.kernel import impl\n",
    "from mobe.kernel.impl import primitives\n",
])
def test_new_module_cannot_enter_kernel_private_implementation(statement):
    files = {**package_tree("mobe.kernel.impl.primitives.x"), **faces("mobe.core.domain.pac"), path(PAC): statement}
    files["src/mobe/kernel/__init__.py"] = GATE.mrules.SCAFFOLD["src/mobe/kernel/__init__.py"]
    assert [row["kind"] for row in GATE.judge(files)["others"]] == ["public-face-bypass"]


def test_new_module_cannot_take_an_unlisted_old_face_symbol():
    files = {
        **faces("mobe.core.runtime.harness"),
        "src/mobe/daemon/__init__.py": GATE.mrules.SCAFFOLD["src/mobe/daemon/__init__.py"] + "Hidden = 1\n",
        path("mobe.core.runtime.harness.impl.x"): "from mobe.daemon import Hidden\n",
    }
    assert [row["kind"] for row in GATE.judge(files)["others"]] == ["unlisted-public-symbol"]


def test_new_module_can_read_the_bound_version_metadata():
    files = {**faces("mobe.core.runtime.harness"), "src/mobe/__init__.py": '__version__ = "0"\n'}
    source = path("mobe.core.runtime.harness.impl.x")
    assert not GATE.judge({**files, source: "from mobe import __version__\n"})["red"]
    assert GATE.judge({**files, source: "import mobe\n"})["red"]


@pytest.mark.parametrize(("source", "face"), [
    (ADAPTER, "mobe.core.runtime.ports"),
    (PAC, "mobe.core.domain.cells"),
    (PAC, "mobe.core.runtime.harness"),
    (PAC, "mobe.core.engine"),
    (ADAPTER, "mobe.core.edge.adapters.harness"),
])
def test_listed_symbol_from_public_face_may_come_from_its_implementation(source, face):
    files = {**faces(source.split(".impl")[0], face), **exports(face, f"{face}.impl.types"),
             path(source): f"from {face} import X\n"}
    assert not GATE.judge(files)["red"]


@pytest.mark.parametrize(("face", "provider", "consumer"), [
    ("mobe.core.runtime.ports", "mobe.core.domain.cells.impl.private", ADAPTER),
    ("mobe.core.domain", "mobe.core.domain.impl.types", "mobe.core.runtime.harness.impl.x"),
])
def test_public_face_that_bypasses_an_implementation_owns_the_violation(face, provider, consumer):
    files = {**faces(consumer.split(".impl")[0], provider.split(".impl")[0], face),
             **exports(face, provider), path(consumer): f"from {face} import X\n"}
    verdict = GATE.judge(files)
    assert [(row["path"], row["target"]) for row in verdict["others"]] == [(path(face + ".interface"), provider)]
    assert all(hit["from"] != consumer for hit in verdict["hits"])


@pytest.mark.parametrize(("source", "target", "rule"), [
    (CLI, "mobe.core", M1),
    (ADAPTER, "mobe.core.domain.cells", M4),
    (ADAPTER, "mobe.core.runtime.agent", M4),
    (ADAPTER, "mobe.core.runtime.harness", M4),
    (ADAPTER, "mobe.core.engine", M4),
    (ADAPTER, "mobe.core.app", M4),
    (ADAPTER, "mobe.core.edge.api", M4),
    (ADAPTER, "mobe.core.edge.adapters.provider", M4),
    ("mobe.core.edge.adapters.impl.x", "mobe.core.domain.cells", M4),
])
def test_layer_rules_reject_disallowed_public_packages(source, target, rule):
    files = {**faces(source.split(".impl")[0], target), path(source): f"import {target}\n"}
    assert any(hit["target"] == target for hit in GATE.judge(files, rule)["hits"])


def test_m2_counts_legacy_runtime_implementation():
    source = "mobe.daemon.impl.pac.x"
    target = "mobe.daemon.impl.harnesses.runtime.x"
    files = {**package_tree(target), path(source): f"import {target}\n"}
    files["src/mobe/daemon/__init__.py"] = GATE.mrules.SCAFFOLD["src/mobe/daemon/__init__.py"]
    assert hits(GATE.judge(files, M2))[source, "runtime.harness"]["target"] == target


def test_legacy_face_forwarding_a_moved_public_symbol_stops_at_the_new_face():
    face = "mobe.core.domain.cells"
    files = {**faces("mobe.core.domain.pac", face), **exports(face, f"{face}.impl.types"),
             **exports("mobe.daemon", face), path(PAC): "from mobe.daemon import X\n"}
    del files[path(face)]
    assert not GATE.judge(files)["red"]


def test_m2_rejects_client_symbol_exposed_by_old_shell_face():
    files = {**faces("mobe.core.domain.pac"), **exports("mobe.shell", CLI), path(PAC): "from mobe.shell import X\n"}
    assert hits(GATE.judge(files, M2))[PAC, "client"]["target"] == CLI


@pytest.mark.parametrize("source", ["mobe.core.edge.adapters.storage.impl.x", "mobe.core.edge.adapters.impl.x"])
def test_storage_rule_covers_generic_domain_implementation(source):
    target = "mobe.core.domain.impl.x"
    files = {**faces("mobe.core.edge.adapters.storage", "mobe.core.domain"), path(target): "X = 1\n",
             path(source): f"import {target}\n"}
    assert any(hit["target"] == target for hit in GATE.judge(files, M6)["hits"])


@pytest.mark.parametrize("with_base", [False, True])
def test_same_baseline_identity_cannot_silently_change_target(tmp_path, with_base):
    source = "mobe.daemon.impl.pac.x"
    original = "mobe.daemon.impl.ipc.x"
    replacement = "mobe.daemon.impl.harnesses.claude.y"
    files = {**package_tree(original), **package_tree(replacement), **GATE.mrules.SCAFFOLD}
    files[path(source)] = f"import {original}\n"
    for file, body in files.items():
        item = tmp_path / file
        item.parent.mkdir(parents=True, exist_ok=True)
        item.write_text(body)
    ledger = GATE.mrules.ledger_path(tmp_path)
    ledger.parent.mkdir(parents=True)
    entry = {"rule": M2, "source": source, "forbidden": "edge", "target": original,
             "witness": ["mobe.daemon.impl.ipc", original], "reason": "existing IPC dependency"}
    ledger.write_text(GATE.mrules.render_ledger([entry]))
    base_ref = None
    if with_base:
        subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
        subprocess.run(["git", "-C", str(tmp_path), "add", str(ledger)], check=True)
        subprocess.run(["git", "-C", str(tmp_path), "-c", "user.name=Boundary Fixture", "-c",
                        "user.email=fixture@example.invalid", "commit", "--no-verify", "-qm", "baseline"], check=True)
        base_ref = subprocess.check_output(["git", "-C", str(tmp_path), "rev-parse", "HEAD"], text=True).strip()
    assert GATE.scan(tmp_path, base_ref)["status"] == "PASS"
    (tmp_path / path(source)).write_text(f"import {replacement}\n")
    report = GATE.scan(tmp_path, base_ref)
    assert report["status"] == "PASS"
    assert report["violations"] == []
    moved, = report["mDiagnostics"]
    assert (moved["kind"], moved["target"], moved["previousTarget"]) == (
        "target-drift", replacement, original,
    )
    assert original in GATE.mrules.describe(moved)
    assert replacement in GATE.mrules.describe(moved)
    assert GATE.mrules.read_ledger(ledger)[M2, source, "edge"] == entry

    synced = GATE.scan(tmp_path, base_ref, sync_baseline_targets=True)
    assert synced["status"] == "PASS"
    assert GATE.mrules.read_ledger(ledger)[M2, source, "edge"] == {**entry, "target": replacement, "witness": []}
    assert GATE.scan(tmp_path, base_ref)["mDiagnostics"] == []

    added_source = "mobe.daemon.impl.pac.added"
    (tmp_path / path(added_source)).write_text(f"import {original}\n")
    report = GATE.scan(tmp_path, base_ref)
    assert [row["kind"] for row in report["violations"]] == ["module-boundary"]
    ledger.write_text(GATE.mrules.render_ledger(GATE.mrules.ledger_entries(report["mViolations"], lambda *_: "fixture")))
    if base_ref:
        report = GATE.scan(tmp_path, base_ref, sync_baseline_targets=True)
        assert [row["kind"] for row in report["violations"]] == ["ledger-growth"]
