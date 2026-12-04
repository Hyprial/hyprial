"""Allow, reject and old/new mixing cases of the M rows that ``test_target_rules.py`` does not reach.

Scope: the gaps of M3, M5 and M7 first, then the smallest missing cases of M1, M2, M4 and M6. Each reject
case asserts the identity of the hit (``rule``, ``from``, ``forbidden``, ``target``), never the red of
another rule or of the face-bypass check. Each allow case asserts a clean tree. Each class closes its own
row once, in a temporary copy, and checks that its reject example is no longer reported.
"""
from __future__ import annotations

import dataclasses
from unittest import mock

import pytest

from .test_pending_face_bypass import GATE, package_tree
from .test_target_rules import exports, faces, path

rules = GATE.rules
M1 = "M1/client-core"
M2 = "M2/domain-edge-app"
M3 = "M3/runtime-domain-impl"
M4 = "M4/adapter-domain-runtime-impl"
M5 = "M5/pac-cells-impl"
M6 = "M6/storage-domain-impl"
M7 = "M7/no-app-impl-import"

CLI = "mobe.shell.impl.cli.x"
PORTS_IMPL = "mobe.core.runtime.ports.impl.t"
CELLS_MODEL = "mobe.core.domain.cells.impl.model"
APP_BOOT = "mobe.core.app.impl.boot"
LEGACY_DAEMON_ENTRY = "src/mobe/daemon/__init__.py"


def legacy_tree(*modules):
    """The real daemon entry and, for each old module, the package entries on the way to it and a body."""

    files = {LEGACY_DAEMON_ENTRY: GATE.mrules.SCAFFOLD[LEGACY_DAEMON_ENTRY]}
    for module in modules:
        files.update(package_tree(module))
    return files


def kernel():
    return {name: body for name, body in GATE.mrules.SCAFFOLD.items() if name.startswith("src/mobe/kernel/")}


def new_faces(*modules):
    """``faces`` over the new-tree modules among ``modules``; old modules add nothing."""

    return faces(*[module for module in modules if module.startswith("mobe.core")])


class RuleCases:
    """Shared assertions: the one hit of this class's row, a clean tree, and the row closed once."""

    RULE = ""

    def rejected(self, files, origin, selector, target):
        """``origin`` reaches ``target``, the row of this class names ``selector``, and no other row hits."""

        found = GATE.judge(files, self.RULE)["hits"]
        assert [(hit["rule"], hit["from"], hit["forbidden"], hit["target"]) for hit in found] == [
            (self.RULE, origin, selector, target)]

    def allowed(self, files):
        verdict = GATE.judge(files)
        assert verdict["hits"] == []
        assert not verdict["red"], verdict["others"]

    def example(self):
        """One reject case of the row, as the arguments of ``rejected``."""

        raise NotImplementedError

    def test_the_row_is_what_reports_its_example(self):
        """With the row closed the example loses its hit and the other rows keep theirs."""

        files, origin, selector, target = self.example()
        before = rules.M_RULES
        self.rejected(files, origin, selector, target)
        others = [hit for hit in GATE.judge(files)["hits"] if hit["rule"] != self.RULE]
        table = tuple(dataclasses.replace(rule, forbidden=()) if rule.rule_id == self.RULE else rule
                      for rule in before)
        with mock.patch.object(rules, "M_RULES", table):
            assert GATE.judge(files)["hits"] == others
        assert rules.M_RULES is before


class TestM3RuntimeDoesNotImportDomainImplementation(RuleCases):
    """M3: runtime enters the domain only through a public face; port types live in ``runtime/ports``."""

    RULE = M3
    AGENT = "mobe.core.runtime.agent.impl.x"

    def example(self):
        files = {**faces("mobe.core.runtime.agent"), **package_tree(CELLS_MODEL),
                 path(self.AGENT): f"import {CELLS_MODEL}\n"}
        return files, self.AGENT, "domain.cells.impl", CELLS_MODEL

    @pytest.mark.parametrize("statement", [
        "import {target}\n",
        "from {target} import X\n",
        "import {target} as model\n",
        "def later():\n    import {target}\n",
        "class Holder:\n    import {target}\n",
        "import sys\nif sys.version_info >= (3, 12):\n    import {target}\n",
        "try:\n    import {target}\nexcept ImportError:\n    pass\n",
        "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    import {target}\n",
        "from ....domain.cells.impl.model import X\n",
    ])
    def test_domain_implementation_is_rejected_in_every_scope(self, statement):
        files = {**faces("mobe.core.runtime.agent"), **package_tree(CELLS_MODEL),
                 path(self.AGENT): statement.format(target=CELLS_MODEL)}
        self.rejected(files, self.AGENT, "domain.cells.impl", CELLS_MODEL)

    @pytest.mark.parametrize("source", [
        "mobe.core.runtime.harness.impl.x",
        "mobe.core.runtime.ports.impl.x",
        "mobe.core.runtime.impl.x",
        "mobe.core.runtime.interface",
        "mobe.core.runtime.agent.interface",
    ])
    def test_every_part_of_runtime_is_a_source(self, source):
        files = {**faces("mobe.core.runtime.agent"), **package_tree(CELLS_MODEL), path(source): f"import {CELLS_MODEL}\n"}
        self.rejected(files, source, "domain.cells.impl", CELLS_MODEL)

    @pytest.mark.parametrize("target", [
        "mobe.core.domain.pac.impl.graph",
        "mobe.daemon.impl.pac.contracts.workflow",
        "mobe.biz.impl.routine.x",
    ])
    def test_old_and_new_pac_implementation_are_rejected(self, target):
        files = {**faces("mobe.core.runtime.agent"), **package_tree(target), path(self.AGENT): f"import {target}\n"}
        self.rejected(files, self.AGENT, "domain.pac.impl", target)

    @pytest.mark.parametrize(("target", "selector"), [
        ("mobe.core.domain.messaging.impl.inbox", "domain.messaging.impl"),
        ("mobe.daemon.impl.inbox", "domain.messaging.impl"),
        ("mobe.core.domain.impl.shared", "domain.impl"),
        ("mobe.identity.impl.users", "domain.cells.impl"),
    ])
    def test_the_other_domain_selectors_hit_by_their_own_name(self, target, selector):
        files = {**faces("mobe.core.runtime.agent"), **package_tree(target), path(self.AGENT): f"import {target}\n"}
        self.rejected(files, self.AGENT, selector, target)

    @pytest.mark.parametrize("source", [
        "mobe.daemon.impl.harnesses.runtime.ports",
        "mobe.daemon.impl.harnesses.actor.contracts",
        "mobe.daemon.impl.session_actor.lifecycle",
    ])
    def test_legacy_runtime_source_rejects_the_new_pac_implementation(self, source):
        target = "mobe.core.domain.pac.impl.graph"
        files = {**faces("mobe.core.domain.pac"), **package_tree(target), **package_tree(source),
                 LEGACY_DAEMON_ENTRY: GATE.mrules.SCAFFOLD[LEGACY_DAEMON_ENTRY], path(source): f"import {target}\n"}
        self.rejected(files, source, "domain.pac.impl", target)

    @pytest.mark.parametrize("source", [AGENT, "mobe.daemon.impl.harnesses.runtime.x"])
    @pytest.mark.parametrize("target", ["mobe.daemon.impl.pac.contracts.workflow", "mobe.core.domain.pac.impl.graph"])
    @pytest.mark.parametrize("statement", [
        "import mobe.daemon.impl.application.messaging.delivery.x\n",
        "def later():\n    import mobe.daemon.impl.application.messaging.delivery.x\n",
        "from mobe.daemon.impl.application.messaging.delivery.x import Helper\n",
    ])
    def test_the_closure_of_a_pending_module_reached_at_import_time_is_followed(self, source, target, statement):
        """Most real hits are of this shape: a pending hub loads the forbidden implementation eagerly."""

        hub = "mobe.daemon.impl.application.messaging.delivery.x"
        files = {**new_faces(source), **legacy_tree(hub, target), path(hub): f"import {target}\n", path(source): statement}
        self.rejected(files, source, "domain.pac.impl", target)

    @pytest.mark.parametrize(("hub_body", "statement"), [
        ("from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    import mobe.daemon.impl.pac.contracts.workflow\n", "import {hub}\n"),
        ("def later():\n    import mobe.daemon.impl.pac.contracts.workflow\n", "import {hub}\n"),
        ("import mobe.daemon.impl.pac.contracts.workflow\n", "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    import {hub}\n"),
        ("import mobe.daemon.impl.pac.contracts.workflow\n", "import mobe.daemon.impl.application.messaging.delivery\n"),
    ])
    def test_nothing_is_reported_when_no_eager_path_reaches_the_implementation(self, hub_body, statement):
        hub = "mobe.daemon.impl.application.messaging.delivery.x"
        files = {**faces("mobe.core.runtime.agent"), **legacy_tree(hub, "mobe.daemon.impl.pac.contracts.workflow"),
                 path(hub): hub_body, path(self.AGENT): statement.format(hub=hub)}
        assert GATE.judge(files, M3)["hits"] == []

    @pytest.mark.parametrize("scope", ["eager", "function-local", "TYPE_CHECKING"])
    def test_a_port_type_owned_by_runtime_ports_is_allowed(self, scope):
        ports = "mobe.core.runtime.ports"
        statement = {"eager": f"from {ports} import X\n",
                     "function-local": f"def later():\n    from {ports} import X\n",
                     "TYPE_CHECKING": f"from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    from {ports} import X\n"}
        files = {**faces("mobe.core.runtime.agent", ports), **exports(ports, PORTS_IMPL), path(f"{ports}.impl"): ""}
        self.allowed({**files, path(self.AGENT): statement[scope]})

    def test_a_port_face_may_carry_a_domain_type_it_takes_from_the_domain_face(self):
        files = {**faces("mobe.core.runtime.agent", "mobe.core.domain.cells"),
                 **exports("mobe.core.domain.cells", CELLS_MODEL), path("mobe.core.domain.cells.impl"): ""}
        self.allowed({**files, path(self.AGENT): "from mobe.core.domain.cells import X\n"})

    def test_a_port_face_that_enters_the_domain_implementation_owns_the_violation(self):
        files = {**faces("mobe.core.runtime.agent", "mobe.core.domain.cells"),
                 **exports("mobe.core.runtime.ports", CELLS_MODEL), path("mobe.core.domain.cells.impl"): ""}
        self.rejected(files, "mobe.core.runtime.ports.interface", "domain.cells.impl", CELLS_MODEL)
        assert all(hit["from"] != self.AGENT for hit in GATE.judge(files, M3)["hits"])


class TestM5PacReachesCellsThroughItsPublicCapabilities(RuleCases):
    """M5: pac reaches cells through cell addresses, messaging and the public face, never ``cells.impl``."""

    RULE = M5
    PAC_IMPL = "mobe.core.domain.pac.impl.graph"
    OLD_CELLS = "mobe.daemon.impl.cells.model"
    CELLS = "mobe.core.domain.cells"

    def example(self):
        files = {**legacy_tree(self.OLD_CELLS, "mobe.biz.impl.routine.x")}
        files[path("mobe.biz.impl.routine.x")] = f"import {self.OLD_CELLS}\n"
        return files, "mobe.biz.impl.routine.x", "domain.cells.impl", self.OLD_CELLS

    @pytest.mark.parametrize("source", [
        PAC_IMPL, "mobe.core.domain.pac.interface", "mobe.daemon.impl.pac.x", "mobe.biz.impl.routine.x",
    ])
    @pytest.mark.parametrize("target", [CELLS_MODEL, OLD_CELLS])
    def test_pac_entering_the_cells_implementation_is_rejected_old_and_new(self, source, target):
        skeleton = faces("mobe.core.domain.pac") if target == CELLS_MODEL else {}
        files = {**skeleton, **legacy_tree(target, source), path(source): f"import {target}\n"}
        self.rejected(files, source, "domain.cells.impl", target)

    @pytest.mark.parametrize("target", [
        "mobe.identity.impl.agents", "mobe.identity.impl.users", "mobe.daemon.impl.service_grants",
        "mobe.daemon.impl.agent_templates", "mobe.daemon.impl.user_agent",
    ])
    def test_every_old_module_owned_by_cells_is_rejected(self, target):
        files = {**faces("mobe.core.domain.pac"), **legacy_tree(target, self.PAC_IMPL)}
        files[path(self.PAC_IMPL)] = f"import {target}\n"
        self.rejected(files, self.PAC_IMPL, "domain.cells.impl", target)

    @pytest.mark.parametrize("source", [PAC_IMPL, "mobe.biz.impl.routine.x"])
    def test_an_old_facade_may_not_turn_out_a_private_store_to_pac(self, source):
        """The old daemon face exposes a symbol whose provider is the old cells implementation."""

        store = "mobe.daemon.impl.cells.store"
        skeleton = faces("mobe.core.domain.pac") if source == self.PAC_IMPL else {}
        entry = f"{GATE.mrules.SCAFFOLD[LEGACY_DAEMON_ENTRY]}from {store} import CellStore as CellStore\n"
        files = {**skeleton, **legacy_tree(store, source), LEGACY_DAEMON_ENTRY: entry,
                 path(source): "from mobe.daemon import CellStore\n"}
        self.rejected(files, source, "domain.cells.impl", store)

    @pytest.mark.parametrize("source", [PAC_IMPL, "mobe.biz.impl.routine.x"])
    @pytest.mark.parametrize("target", [OLD_CELLS, CELLS_MODEL])
    def test_the_closure_of_a_pending_module_reached_at_import_time_is_followed(self, source, target):
        """All six real hits are of this shape: a pending hub loads the cells implementation eagerly."""

        hub = "mobe.daemon.impl.application.messaging.delivery.x"
        files = {**new_faces(source), **legacy_tree(hub, target), path(hub): f"import {target}\n",
                 path(source): f"import {hub}\n"}
        self.rejected(files, source, "domain.cells.impl", target)

    @pytest.mark.parametrize("source", [PAC_IMPL, "mobe.biz.impl.routine.x"])
    def test_an_old_face_resolves_the_provider_of_the_symbol_pac_takes(self, source):
        old_cells = self.OLD_CELLS
        files = {**new_faces(source), **legacy_tree(old_cells),
                 "src/mobe/daemon/interface.py": f"from {old_cells} import Cell\n__all__ = ['Cell']\n",
                 LEGACY_DAEMON_ENTRY: "from mobe.daemon.interface import Cell, __all__ as __all__\n",
                 path(source): "from mobe.daemon import Cell\n"}
        hit, = GATE.judge(files, M5)["hits"]
        assert (hit["rule"], hit["from"], hit["forbidden"], hit["target"]) == (M5, source, "domain.cells.impl", old_cells)
        assert hit["via"] == ["mobe.daemon", "mobe.daemon.interface", old_cells]

    def test_a_pac_face_that_enters_the_cells_implementation_owns_the_violation(self):
        interface = "src/mobe/core/domain/pac/interface.py"
        entry = "from mobe.core.domain.pac.interface import Cell, __all__ as __all__\n"
        for target in (CELLS_MODEL, self.OLD_CELLS):
            files = {**legacy_tree(target, "mobe.core.domain.pac"), interface: f"from {target} import Cell\n__all__ = ['Cell']\n",
                     "src/mobe/core/domain/pac/__init__.py": entry}
            self.rejected(files, "mobe.core.domain.pac.interface", "domain.cells.impl", target)

    @pytest.mark.parametrize("face", [CELLS, "mobe.core.domain.messaging"])
    def test_pac_takes_cells_and_messaging_through_their_public_face(self, face):
        files = {**faces("mobe.core.domain.pac", face), **exports(face, f"{face}.impl.types"), path(f"{face}.impl"): ""}
        self.allowed({**files, path(self.PAC_IMPL): f"from {face} import X\n"})


class TestM7OnlyAppChoosesImplementations(RuleCases):
    """M7, static part of step 0: domain, runtime and edge do not enter ``app.impl``.

    Not covered by a row, and not asserted as a requirement here: a circle that selects a concrete adapter
    itself (``runtime.agent`` importing an adapter implementation) is red by the face rule only, and no old
    module is an app owner, so there is no old/new mixing case for this row.
    """

    RULE = M7
    HARNESS = "mobe.core.runtime.harness"
    ADAPTER = "mobe.core.edge.adapters.harness"

    def example(self):
        files = {**faces(self.HARNESS, "mobe.core.app"), **legacy_tree(APP_BOOT, "mobe.daemon.impl.harnesses.runtime.x")}
        files[path("mobe.daemon.impl.harnesses.runtime.x")] = f"import {APP_BOOT}\n"
        return files, "mobe.daemon.impl.harnesses.runtime.x", "app.impl", APP_BOOT

    @pytest.mark.parametrize("statement", [
        "import mobe.core.app.impl.boot\n",
        "def later():\n    import mobe.core.app.impl.boot\n",
        "class Holder:\n    import mobe.core.app.impl.boot\n",
        "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    import mobe.core.app.impl.boot\n",
        "from mobe.core.app.impl.boot import READY\n",
        "from ....app.impl.boot import READY\n",
        "import mobe.core.app.impl.boot as boot\n",
    ])
    def test_the_app_implementation_is_rejected_in_every_scope(self, statement):
        source = f"{self.HARNESS}.impl.x"
        files = {**faces(self.HARNESS, "mobe.core.app"), **package_tree(APP_BOOT), path(source): statement}
        self.rejected(files, source, "app.impl", APP_BOOT)

    @pytest.mark.parametrize("source", [
        "mobe.core.domain.pac.impl.graph", "mobe.core.domain.pac.interface", "mobe.core.domain.interface",
        "mobe.core.domain.cells.impl.model", "mobe.core.domain.messaging.impl.envelope",
        "mobe.core.runtime.agent.impl.x", "mobe.core.runtime.ports.impl.t", "mobe.core.runtime.impl.x",
        f"{HARNESS}.interface", "mobe.core.edge.api.impl.x", "mobe.core.edge.api.interface",
        "mobe.core.edge.adapters.harness.impl.x", "mobe.core.edge.services.impl.x", "mobe.core.edge.interface",
    ])
    def test_every_part_of_domain_runtime_and_edge_is_a_source(self, source):
        files = {**faces(source.split(".impl")[0].removesuffix(".interface"), "mobe.core.app"),
                 **package_tree(APP_BOOT), path(source): f"import {APP_BOOT}\n"}
        self.rejected(files, source, "app.impl", APP_BOOT)

    @pytest.mark.parametrize("source", [
        "mobe.daemon.impl.pac.x", "mobe.biz.impl.routine.x", "mobe.daemon.impl.harnesses.runtime.x",
        "mobe.daemon.impl.harnesses.claude.x", "mobe.daemon.impl.adapters.lark.x", "mobe.daemon.impl.cells.model",
        "mobe.daemon.impl.ipc.x", "mobe.identity.impl.provider_auth.x",
    ])
    def test_old_domain_runtime_and_edge_sources_reach_the_new_app_implementation(self, source):
        files = {**faces("mobe.core.app"), **legacy_tree(APP_BOOT, source)}
        files[path(source)] = f"import {APP_BOOT}\n"
        self.rejected(files, source, "app.impl", APP_BOOT)

    @pytest.mark.parametrize("source", [
        f"{HARNESS}.impl.x", "mobe.core.runtime.agent.impl.x", "mobe.core.edge.api.impl.x",
    ])
    def test_runtime_and_edge_take_the_app_face(self, source):
        files = {**faces(source.split(".impl")[0], "mobe.core.app"), **exports("mobe.core.app", APP_BOOT),
                 path("mobe.core.app.impl"): ""}
        self.allowed({**files, path(source): "from mobe.core.app import X\n"})

    def test_the_domain_may_not_even_take_the_app_face_that_is_m2_not_m7(self):
        source = "mobe.core.domain.pac.impl.graph"
        files = {**faces("mobe.core.domain.pac", "mobe.core.app"), **exports("mobe.core.app", APP_BOOT),
                 path("mobe.core.app.impl"): ""}
        files[path(source)] = "from mobe.core.app import X\n"
        assert [(hit["rule"], hit["forbidden"]) for hit in GATE.judge(files)["hits"]] == [(M2, "app")]

    def test_the_composition_root_consumes_capabilities_through_the_public_faces(self):
        modules = [self.ADAPTER, "mobe.core.edge.adapters.provider", "mobe.core.edge.adapters.storage",
                   "mobe.core.domain.pac", "mobe.core.runtime.ports", "mobe.core.edge.api"]
        files = dict(faces("mobe.core.app", *modules))
        for module in modules:
            files.update(exports(module, f"{module}.impl.types"))
            files[path(f"{module}.impl")] = ""
        files[path("mobe.core.app.impl.main")] = "".join(f"from {m} import X as Cap_{i}\n" for i, m in enumerate(modules))
        self.allowed(files)


class TestM1ClientsDoNotImportCore(RuleCases):
    """M1: the clients reach the daemon through the Daemon Request contract only; the row has no allowed face."""

    RULE = M1
    THIN_ENTRY = "mobe.cli"

    def example(self):
        target = "mobe.core.engine"
        files = {**faces(target), **package_tree(self.THIN_ENTRY), **GATE.mrules.SCAFFOLD,
                 path(self.THIN_ENTRY): f"import {target}\n"}
        return files, self.THIN_ENTRY, "engine", target

    @pytest.mark.parametrize("source", [
        CLI, "mobe.shell.impl.gui.host.x", "mobe.shell.impl.request_http.x", "mobe.shell.impl.http_contract.x", THIN_ENTRY,
    ])
    @pytest.mark.parametrize(("target", "selector"), [
        ("mobe.core.domain.cells", "domain"), ("mobe.core.runtime.harness.impl.x", "runtime"),
        ("mobe.core.edge.api", "edge"), ("mobe.core.engine", "engine"), ("mobe.core.app.impl.boot", "app"),
        ("mobe.daemon.impl.pac.x", "domain"), ("mobe.daemon.impl.harnesses.runtime.x", "runtime"),
        ("mobe.daemon.impl.adapters.lark.x", "edge"),
    ])
    def test_every_client_reaches_core_by_no_old_or_new_path(self, source, target, selector):
        files = {**legacy_tree(target, source), path(source): f"import {target}\n"}
        files.update(new_faces(target, "mobe.core"))
        self.rejected(files, source, selector, target)

    @pytest.mark.parametrize("face", ["mobe.core.domain.cells", "mobe.core.engine"])
    def test_an_old_face_forwarding_a_new_face_does_not_hide_core_from_a_client(self, face):
        files = {**exports(face, f"{face}.impl.types"), path(f"{face}.impl"): "", **package_tree(self.THIN_ENTRY),
                 "src/mobe/__init__.py": GATE.mrules.SCAFFOLD["src/mobe/__init__.py"],
                 "src/mobe/daemon/interface.py": f"from {face} import X\n__all__ = ['X']\n",
                 LEGACY_DAEMON_ENTRY: "from mobe.daemon.interface import X, __all__ as __all__\n",
                 path(self.THIN_ENTRY): "from mobe.daemon import X\n"}
        self.rejected(files, self.THIN_ENTRY, face.split(".")[2], face)

    @pytest.mark.parametrize("statement", ["import mobe.kernel\n", "from mobe.error import CODES\n"])
    def test_kernel_and_the_shared_error_vocabulary_stay_open_to_a_client(self, statement):
        files = {**package_tree(self.THIN_ENTRY), "src/mobe/__init__.py": GATE.mrules.SCAFFOLD["src/mobe/__init__.py"],
                 path(self.THIN_ENTRY): statement, "src/mobe/error/__init__.py": "CODES = 1\n", **kernel()}
        self.allowed(files)


class TestM2DomainDependsOnRuntimeFacesOnly(RuleCases):
    """M2: the domain stays out of edge, app, the client and every implementation but its own."""

    RULE = M2
    PAC_IMPL = "mobe.core.domain.pac.impl.graph"

    def example(self):
        target = "mobe.core.runtime.harness.impl.x"
        files = {**faces("mobe.core.domain.pac", "mobe.core.runtime.harness"), **package_tree(target),
                 path(self.PAC_IMPL): f"import {target}\n"}
        return files, self.PAC_IMPL, "runtime.harness", target

    @pytest.mark.parametrize(("target", "selector"), [
        ("mobe.core.app", "app"), ("mobe.core.edge.api", "edge"), ("mobe.core.engine.impl.types", "engine.impl"),
        ("mobe.core.runtime.harness.impl.x", "runtime.harness"), ("mobe.core.runtime.agent.impl.x", "runtime.agent"),
        ("mobe.core.runtime.ports.impl.t", "runtime.ports"), ("mobe.core", "core"),
        ("mobe.daemon.impl.adapters.lark.x", "edge"), ("mobe.identity.impl.provider_auth.x", "edge"),
        ("mobe.daemon.impl.transport.zenoh.x", "edge"), ("mobe.daemon.impl.harnesses.runtime.x", "runtime.harness"),
    ])
    def test_domain_reaches_no_edge_app_client_or_foreign_implementation(self, target, selector):
        source = "mobe.core.domain.messaging.impl.envelope"
        files = {**new_faces(target), **legacy_tree(target)}
        files[path(source)] = f"import {target}\n"
        self.rejected(files, source, selector, target)

    @pytest.mark.parametrize("face", ["mobe.core.runtime.harness", "mobe.core.engine", "mobe.core.runtime.ports"])
    def test_domain_takes_the_public_faces_of_runtime_and_engine(self, face):
        files = {**faces("mobe.core.domain.pac", face), **exports(face, f"{face}.impl.types"), path(f"{face}.impl"): ""}
        self.allowed({**files, path(self.PAC_IMPL): f"from {face} import X\n"})

    def test_domain_imports_the_kernel_directly(self):
        files = {**faces("mobe.core.domain.pac"), path(self.PAC_IMPL): "import mobe.kernel\n", **kernel()}
        self.allowed(files)


class TestM4AdaptersDependOnPortsAndKernel(RuleCases):
    """M4: an adapter takes ``runtime.ports`` and the kernel only, on the old tree as on the new one."""

    RULE = M4
    ADAPTER = "mobe.core.edge.adapters.harness.impl.x"

    def example(self):
        target = "mobe.daemon.impl.cells.model"
        files = {**legacy_tree(target), path(self.ADAPTER): f"import {target}\n"}
        return files, self.ADAPTER, "domain.cells.impl", target

    @pytest.mark.parametrize("source", [
        ADAPTER, "mobe.core.edge.adapters.platform.impl.x", "mobe.core.edge.adapters.transport.impl.x",
        "mobe.daemon.impl.harnesses.claude.x", "mobe.daemon.impl.adapters.lark.x",
        "mobe.identity.impl.provider_auth.x", "mobe.daemon.impl.transport.zenoh.x",
    ])
    @pytest.mark.parametrize(("target", "selector"), [
        ("mobe.core.domain.cells.impl.model", "domain.cells.impl"),
        ("mobe.daemon.impl.cells.model", "domain.cells.impl"),
        ("mobe.core.runtime.harness.impl.x", "runtime.harness.impl"),
        ("mobe.daemon.impl.harnesses.runtime.x", "runtime.harness.impl"),
    ])
    def test_no_adapter_old_or_new_reaches_a_domain_or_runtime_implementation(self, source, target, selector):
        skeleton = new_faces("mobe.core.domain.cells", "mobe.core.runtime.harness") if target.startswith("mobe.core") else {}
        files = {**skeleton, **legacy_tree(target, source)}
        files[path(source)] = f"import {target}\n"
        self.rejected(files, source, selector, target)

    def test_the_ports_face_and_the_kernel_are_enough_for_an_adapter(self):
        ports = "mobe.core.runtime.ports"
        files = {**faces("mobe.core.edge.adapters.harness", ports), **exports(ports, PORTS_IMPL), path(f"{ports}.impl"): "",
                 path(self.ADAPTER): "from mobe.core.runtime.ports import X\nimport mobe.kernel\nfrom mobe.error import CODES\n",
                 "src/mobe/error/__init__.py": "CODES = 1\n", **kernel()}
        self.allowed(files)


class TestM6StorageDoesNotInterpretDomainData(RuleCases):
    """M6: the storage adapter does not import a domain implementation; other adapters are not its source."""

    RULE = M6
    STORAGE = "mobe.core.edge.adapters.storage.impl.x"

    def example(self):
        target = "mobe.core.domain.pac.impl.graph"
        files = {**faces("mobe.core.edge.adapters.storage", "mobe.core.domain.pac"), **package_tree(target),
                 path(self.STORAGE): f"import {target}\n"}
        return files, self.STORAGE, "domain.pac.impl", target

    @pytest.mark.parametrize(("target", "selector"), [
        ("mobe.core.domain.pac.impl.graph", "domain.pac.impl"),
        ("mobe.core.domain.messaging.impl.envelope", "domain.messaging.impl"),
        ("mobe.core.domain.impl.shared", "domain.impl"),
        ("mobe.daemon.impl.cells.model", "domain.cells.impl"),
        ("mobe.identity.impl.agents", "domain.cells.impl"),
        ("mobe.biz.impl.routine.x", "domain.pac.impl"),
        ("mobe.daemon.impl.inbox", "domain.messaging.impl"),
    ])
    def test_storage_reaches_no_domain_implementation_old_or_new(self, target, selector):
        skeleton = faces("mobe.core.edge.adapters.storage", *[m for m in ("mobe.core.domain", "mobe.core.domain.pac",
                                                                         "mobe.core.domain.messaging") if target.startswith(m)])
        files = {**skeleton, **legacy_tree(target)}
        files[path(self.STORAGE)] = f"import {target}\n"
        self.rejected(files, self.STORAGE, selector, target)

    @pytest.mark.parametrize("source", [
        "mobe.core.edge.adapters.storage.interface", "mobe.core.edge.adapters.storage", "mobe.core.edge.adapters",
    ])
    def test_the_storage_face_and_its_parents_are_sources(self, source):
        target = "mobe.core.domain.pac.impl.graph"
        files = {**faces("mobe.core.edge.adapters.storage", "mobe.core.domain.pac"), **package_tree(target),
                 path(source): f"import {target}\n"}
        self.rejected(files, source, "domain.pac.impl", target)

    def test_no_other_adapter_is_a_source_of_this_row(self):
        target = "mobe.core.domain.pac.impl.graph"
        skeleton = {**faces("mobe.core.edge.adapters.storage", "mobe.core.edge.adapters.harness",
                            "mobe.core.edge.adapters.platform", "mobe.core.edge.adapters.transport",
                            "mobe.core.edge.adapters.provider", "mobe.core.edge.api", "mobe.core.domain.pac"),
                    **package_tree(target)}
        self.rejected({**skeleton, path(self.STORAGE): f"import {target}\n"}, self.STORAGE, "domain.pac.impl", target)
        for other in ("mobe.core.edge.adapters.harness.impl.x", "mobe.core.edge.adapters.platform.impl.x",
                      "mobe.core.edge.adapters.transport.impl.x", "mobe.core.edge.adapters.provider.impl.x",
                      "mobe.core.edge.api.impl.x"):
            assert rules.classify(other)[0] == "owned"
            assert GATE.judge({**skeleton, path(other): f"import {target}\n"}, M6)["hits"] == []
