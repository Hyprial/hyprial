"""Post-move paths and provider resolution."""

import pytest

from .test_pending_face_bypass import GATE
from .test_target_rules import faces, hits, path


@pytest.mark.parametrize("source", ["mobe.cli.commands.probe", "mobe.gui.host.probe"])
def test_client_loading_core_via_old_compatibility_face_is_red(source):
    target = "mobe.core.engine.contracts"
    report = GATE.judge({
        path(source): "from mobe.daemon import Token\n",
        path(target): "Token = 1\n",
        "src/mobe/daemon/__init__.py": "from .interface import Token, __all__ as __all__\n",
        "src/mobe/daemon/interface.py": f"from {target} import Token\n__all__ = ['Token']\n",
    }, "M1/client-core")
    assert hits(report)[source, "engine"]["via"] == ["mobe.daemon", "mobe.daemon.interface", target]
    assert any(row["kind"] == "public-face-bypass" and row["target"] == target for row in report["others"])


@pytest.mark.parametrize("source", ["mobe.cli.commands.probe", "mobe.gui.host.probe"])
def test_clients_can_take_a_listed_shared_kernel_symbol(source):
    report = GATE.judge({path(source): "from mobe.kernel import Token\n",
                         "src/mobe/kernel/interface.py": "Token = 1\n__all__ = ['Token']\n",
                         "src/mobe/kernel/__init__.py": "from .interface import Token, __all__ as __all__\n"})
    assert not report["red"], report


def test_client_kernel_lookup_keeps_eager_engine_load_visible():
    source = "mobe.cli.commands.probe"
    writer = "mobe.kernel.impl.log.writer"
    target = "mobe.core.engine.contracts"
    report = GATE.judge({
        path(source): "from mobe.kernel import ProcessFileLock\n",
        "src/mobe/kernel/__init__.py": "from .interface import ProcessFileLock, __all__ as __all__\n",
        "src/mobe/kernel/interface.py": f"from {writer} import ProcessFileLock\n__all__ = ['ProcessFileLock']\n",
        path(writer): f"import {target}\nProcessFileLock = object\n",
        path(target): "",
    }, "M1/client-core")
    assert hits(report)[source, "engine"]["via"] == [writer, target]


def test_listed_symbol_in_a_kind_initializer_does_not_open_its_implementation():
    kind = "mobe.core.domain.cells.kinds.agent"
    kind_path = f"src/{kind.replace('.', '/')}/__init__.py"
    runtime = "mobe.core.runtime.harness.terminal.session"
    pac = "mobe.core.domain.pac.runtime"
    report = GATE.judge({kind_path: "Token = 1\n__all__ = ['Token']\n",
                         path(runtime): f"from {kind} import Token\n", path(pac): f"from {kind} import Token\n"})
    assert (runtime, "domain.cells.impl") in hits(report)
    assert (pac, "domain.cells.impl") in hits(report)
    assert all(any(row["kind"] == "public-face-bypass" and row["path"] == path(source) for row in report["others"])
               for source in (runtime, pac))


def test_distinct_adapters_in_one_family_have_distinct_implementation_ownership():
    source = "mobe.core.edge.adapters.harness.claude.runtime"
    own = "mobe.core.edge.adapters.harness.claude.launch"
    other = "mobe.core.edge.adapters.harness.codex.launch"
    files = {path(own): "X = 1\n", path(other): "X = 2\n"}
    assert not GATE.judge({**files, path(source): f"from {own} import X\n"})["red"]
    report = GATE.judge({**files, path(source): f"from {own} import X\nfrom {other} import X\n"})
    assert hits(report)[source, "edge.adapters.harness"]["target"] == other
    assert [(row["kind"], row["target"]) for row in report["others"]] == [("public-face-bypass", other)]
    assert not GATE.rules.selector_matches("=edge.adapters", own)
    assert GATE.rules.selector_matches("=edge.adapters", "mobe.core.edge.adapters.impl.selection")


def test_magpie_has_its_own_concrete_provider_boundary():
    provider = "mobe.core.edge.adapters.provider"
    source = f"{provider}.magpie.service"
    own = f"{provider}.magpie.gateway"
    other = f"{provider}.provider_keys.policy"
    files = {path(source): f"from {own} import X\n", path(own): "X = 1\n"}
    assert not GATE.judge(files)["red"]
    report = GATE.judge({**files, path(source): f"from {other} import X\n", path(other): "X = 1\n"})
    assert hits(report)[source, "edge.adapters.provider"]["target"] == other
    assert any(row["kind"] == "public-face-bypass" and row["target"] == other for row in report["others"])


def test_concrete_storage_and_app_assembly_are_implementations():
    storage = "mobe.core.edge.adapters.storage.replicated_spaces.state.interface"
    domain = "mobe.core.domain.cells.kinds.org.membership.store"
    implementation = "mobe.core.app.composition.domains"
    report = GATE.judge({path(storage): f"import {domain}\n", path(domain): f"import {implementation}\n",
                         path(implementation): "X = 1\n"})
    assert (storage, "domain.cells.impl") in hits(report)
    assert (domain, "app.impl") in hits(report)
    assert not GATE.mrules.is_new_face(storage)
    public = GATE.judge({**faces("mobe.core.app"), path(domain): "import mobe.core.app\n"},
                        "M7/no-app-impl-import")
    assert not public["hits"]


def test_mapped_intra_rules_preserve_closure_and_old_cells_scope():
    source = "mobe.core.edge.adapters.transport.network.route"
    bridge = "mobe.core.app.bridge"
    original_cells = "mobe.core.domain.cells.runtime.state"
    moved_sibling = "mobe.core.domain.cells.kinds.user.device.models"
    files = {path(source): f"import {bridge}\n", path(original_cells): "X = 1\n", path(moved_sibling): "X = 1\n"}
    sibling = GATE.judge({**files, path(bridge): f"import {moved_sibling}\n"})
    assert not any(row.get("rule") == "intra/network-isolation" for row in sibling["others"])
    violation = GATE.judge({**files, path(bridge): f"import {original_cells}\n"})
    assert any(row.get("rule") == "intra/network-isolation" and row["target"] == original_cells and bridge in row["via"]
               for row in violation["others"])


@pytest.mark.parametrize(("source", "symbol"), [
    ("mobe.cli.commands.agent.runtime.interactive", "resolve_node_owner"),
    ("mobe.cli.commands.init.init", "node_owner_or_none"),
    ("mobe.cli.commands.login.commands", "node_owner_or_none"),
    ("mobe.gui.backend.admission", "node_owner_or_none"),
])
def test_compatibility_exports_keep_intermediate_providers(source, symbol):
    mobe = "src/mobe/"
    app = "mobe.core.app.configuration.identity"
    cell = "mobe.core.domain.cells.kinds.user.onboarding.identity_record"
    parent = "mobe.core.app.configuration"
    engine = "mobe.core.engine.contracts"
    files = {
        path(source): f"from mobe.daemon import {symbol}\n",
        mobe + "daemon/__init__.py": "from .interface import __all__ as __all__, __getattr__ as __getattr__\n",
        mobe + "daemon/interface.py": lazy_exports("_FACADE_EXPORTS", app, symbol),
        mobe + "core/app/configuration/__init__.py": f"import {engine}\n",
        path(engine): "",
        path(app): f"from mobe.identity import {symbol}\n",
        mobe + "identity/__init__.py": "from .interface import __all__ as __all__, __getattr__ as __getattr__\n",
        mobe + "identity/interface.py": lazy_exports("_FACADE_EXPORTS", cell, symbol),
        path(cell): f"def {symbol}(): pass\n",
        path("mobe.core.domain.pac.workflow.identity"): f"from mobe.daemon import {symbol}\n",
    }
    def inspect(root):
        audit = GATE.Audit(root)
        result = audit.report()
        chain, canonical = audit.provider_chain({"module": "mobe.daemon", "symbol": symbol})
        assert chain == ["mobe.daemon", "mobe.daemon.interface", app, "mobe.identity", "mobe.identity.interface", cell]
        assert canonical == {"module": cell, "symbol": symbol}
        assert (parent, True, False) in audit.intra_loads("mobe.daemon", symbol)
        assert (parent, True, False) not in audit.intra_loads("mobe.daemon", None)
        return result

    summary = hits(GATE.mrules.judge(inspect, files))
    assert summary[source, "domain"]["via"] == ["mobe.daemon", "mobe.daemon.interface", app, "mobe.identity", "mobe.identity.interface", cell]
    assert summary[source, "app"]["via"] == ["mobe.daemon", "mobe.daemon.interface", app]
    assert summary["mobe.core.domain.pac.workflow.identity", "domain.cells.impl"]["target"] == cell
    files[path(source)] = "import mobe.daemon\n"
    assert (source, "app") not in hits(GATE.judge(files, "M1/client-core"))


def lazy_exports(table, provider, symbol):
    return f"""\
from importlib import import_module
__all__ = [{symbol!r}]
{table} = {{{symbol!r}: ({provider!r}, {symbol!r})}}
def __getattr__(name):
    try:
        module, symbol = {table}[name]
    except KeyError:
        raise AttributeError(name)
    result = getattr(import_module(module), symbol)
    return result
"""


@pytest.mark.parametrize("lazy", [False, True])
def test_cross_owner_public_reexport_has_a_responsible_face(lazy):
    pac = "mobe.core.domain.pac.impl.consumer"
    harness = "mobe.core.runtime.harness"
    api = "mobe.core.edge.api"
    files = {
        **faces("mobe.core.domain.pac", harness, api),
        path(pac): f"from {harness} import Token\n",
        path(api + ".interface"): "Token = 1\n__all__ = ['Token']\n",
        f"src/{api.replace('.', '/')}/__init__.py": "from .interface import __all__ as __all__, Token\n",
        path(harness + ".interface"): (lazy_exports("_EXPORTS", api + ".interface", "Token") if lazy else
                                      f"from {api}.interface import Token\n__all__ = ['Token']\n"),
        f"src/{harness.replace('.', '/')}/__init__.py": (
            "from .interface import __all__ as __all__, __getattr__ as __getattr__\n" if lazy else
            "from .interface import __all__ as __all__, Token\n"
        ),
    }
    result = GATE.judge(files)
    assert any(row["kind"] == "cross-owner-public-reexport" and row["path"] == path(harness + ".interface")
               and row["target"] == api + ".interface" for row in result["others"])
    assert (pac, "edge") not in hits(GATE.judge({**files, path(pac): f"import {harness}\n"}))


def test_network_checks_eager_protected_imports_from_the_cells_parent():
    source = "mobe.core.edge.adapters.transport.network.testmod"
    cells = "mobe.core.domain.cells"
    init = f"src/{cells.replace('.', '/')}/__init__.py"
    model = cells + ".model"
    device = cells + ".kinds.user.device"
    files = {path(source): f"import {device}\n", path(device): "", path(model): "", init: '"""Cells."""\n'}

    def network_hits(tree):
        return [row for row in GATE.judge(tree)["others"] if row.get("rule") == "intra/network-isolation"]

    assert not network_hits(files)
    assert not network_hits({**files, init: "MODE = 1\n"})
    assert network_hits({**files, path(source): f"import {model}\n"})[0]["via"] == []
    row, = network_hits({**files, init: "from . import model\n"})
    assert row["via"] == [cells, model]
