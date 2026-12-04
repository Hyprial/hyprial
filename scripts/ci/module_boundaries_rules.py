# Decision record (file header; no inline comments by repository rule):
# - Purpose (core restructure step 0, 2026-12-03): the one data module that
#   answers "which logical module owns this Python module" and "which M rule
#   rows exist". The boundary gate, the baseline ledger and the later migration
#   manifests read this one table (ast-migration-toolchain section 4, item 3:
#   the "path -> logical module" table is derived once and shared).
# - Authority is docs/design/module-structure-target-2026-12-03.md: section 3
#   for the target tree, section 4 for M1-M8, section 2 (D1-D10) for rulings,
#   section 6 for the concept-to-code mapping. This file restates section 6 as
#   data and decides nothing on its own.
# - The #163 tree uses the longest registered logical owner. Aggregate circles
#   reject unknown branches. A concrete owner's implementation can grow under
#   its subtree with or without an `impl` directory. A declaration is only
#   eligible for visibility at a registered face; Audit checks its exports.
#   The old ownership table remains for compatibility and historic rule tests.
# - A section 6 row is mapped when its target is ONE named place, also when
#   section 6 marks it "medium". It is PENDING when the row is one-to-many,
#   says "to be confirmed", or the module is not in section 6 at all. PENDING
#   rows are never guessed.
# - Platform adapters: D5 and section 3 name `edge/adapters/platform/` as
#   "lark and other external platforms", and the 6.3 row "adapters/lark ->
#   edge/adapters/platform/lark, high" covers every sibling platform adapter
#   (coordinator ruling 2026-12-03). The adapter MECHANISMS under
#   `daemon/impl/adapters` that are not a platform (channel, common, contracts,
#   registry, worker, spec.py, storage.py, rollback.py and the package entry)
#   are not in section 6 and stay PENDING; they are listed one by one here.
# - PENDING has two shapes. A whole-subtree row owns nothing below it. An
#   exact-module row owns only that module: the package `__init__` of
#   `mobe.daemon.impl` is the transition hub and imports from every circle, so
#   the hub itself is PENDING while each of its children is judged by its own
#   row. A PENDING module is NEUTRAL for the M rules: the closure walk goes
#   through it and only a module with an owner is a forbidden target.
# - Old public faces (`mobe.daemon`, `mobe.identity`, `mobe.biz`, their
#   `.interface` modules, the package entries `mobe.shell`, `mobe.kernel`) and
#   the outer entries (the package root `mobe`, the wheel hook
#   `mobe.gui_build_hook`) belong to no circle. The closure walk resolves old
#   face symbols to their provider. A new face is judged as an origin at its
#   own rule position.
# - Both top-level Python clients are M1 sources. `mobe.cli` is the console
#   entry package and its `__main__.py` implements `python -m mobe.cli`.
# - The five-domain rule and the separate historical INTRA protections live
#   in the gate and module_boundaries_legacy.py.
# - M8 is a contract check (the `edge/api` surface satisfies A8), not an import
#   rule; it lives in check_daemon_request_architecture.py, outside this module.
"""Logical-module ownership and the M1-M7 rule rows of the boundary gate.

Pure data plus the predicates the gate calls. Loaded by path next to
``check_module_boundaries.py``; imports only the standard library.
"""

from __future__ import annotations

from dataclasses import dataclass

CIRCLES = ("client", "domain", "runtime", "edge", "engine", "app", "kernel", "shared")
CORE_CIRCLES = ("domain", "runtime", "edge", "engine", "app")
NEW_TREE_ROOT = "mobe.core"
NEW_SUBMODULES = {
    "domain": ("cells", "pac", "messaging"),
    "domain.cells": ("kinds",),
    "domain.cells.kinds": ("agent", "org", "user"),
    "runtime": ("agent", "harness", "ports"),
    "edge": ("api", "adapters", "services"),
    "edge.adapters": ("harness", "provider", "storage", "transport", "platform"),
    "edge.adapters.harness": ("agent_sdk", "agy", "claude", "codex", "pi", "python_worker"),
    "edge.adapters.platform": (
        "channel", "common", "contracts", "dingtalk", "discord", "imessage", "lark", "mail",
        "matrix", "qq", "registry", "slack", "telegram", "wecom", "weixin", "whatsapp", "worker",
    ),
    "edge.adapters.provider": ("magpie", "provider_auth", "provider_key_management", "provider_keys"),
    "edge.adapters.storage": ("bundle_stream", "replicated_spaces", "user_delivery"),
    "edge.adapters.transport": ("network", "transport", "user_delivery"),
}
CLOSED_OWNERS = frozenset({
    "domain", "domain.cells.kinds", "runtime", "edge", "edge.adapters",
    "edge.adapters.harness", "edge.adapters.provider", "edge.adapters.storage", "edge.adapters.transport",
})
PLATFORM_FILES = frozenset({"rollback", "spec", "storage"})
CONCRETE_OWNERS = frozenset({
    *(f"domain.cells.kinds.{kind}" for kind in NEW_SUBMODULES["domain.cells.kinds"]),
    *(f"{family}.{name}" for family, names in NEW_SUBMODULES.items()
      if family.startswith("edge.adapters.") for name in names),
})
CLIENT_ROOTS = ("mobe.cli", "mobe.gui")
DECLARED_CORE_FACES = frozenset({
    *(f"mobe.core.domain.cells.{name}" for name in ("model", "permissions", "codec", "ports")),
    "mobe.core.engine.port",
    "mobe.core.edge.adapters.storage.bundle_stream.interface",
    "mobe.core.edge.api.http_contract",
    "mobe.core.edge.api.request_http",
    "mobe.core.edge.services.orgfs_web.web",
    "mobe.core.edge.services.orgfs_web.webserver.interface",
})
OUTER_ENTRIES = ("mobe.gui_build_hook", "mobe")

_D = "mobe.daemon.impl"
_I = "mobe.identity.impl"
_B = "mobe.biz.impl"
_S = "mobe.shell.impl"
_TARGET = "module-structure-target "


@dataclass(frozen=True)
class Owner:
    """One row of the transition table: ``prefix`` is owned by ``circle.submodule``.

    ``exact`` false (the default) owns the whole subtree below ``prefix``; true
    owns only that module, and each child is judged by its own row.
    """

    prefix: str
    circle: str
    submodule: str
    confidence: str
    source: str
    exact: bool = False

    @property
    def path(self) -> str:
        if self.submodule == self.circle:
            return self.circle
        return f"{self.circle}.{self.submodule}"


def _rows(circle: str, submodule: str, confidence: str, source: str, *prefixes: str) -> tuple[Owner, ...]:
    return tuple(Owner(prefix, circle, submodule, confidence, source) for prefix in prefixes)


def _one(circle: str, submodule: str, confidence: str, source: str, module: str) -> Owner:
    return Owner(module, circle, submodule, confidence, source, True)


OWNERS: tuple[Owner, ...] = (
    *_rows("kernel", "kernel", "high", f"{_TARGET}6.1: primitives, log, configuration, ipc, manysys, contracts, observation stay in kernel",
           "mobe.kernel"),
    *_rows("engine", "engine", "high", f"{_TARGET}6.1: actor_runtime -> core/engine",
           "mobe.kernel.impl.actor_runtime"),
    *_rows("shared", "shared", "high", "AGENTS.md: mobe.error is the shared wire error vocabulary and imports no product module",
           "mobe.error"),
    *_rows("domain", "cells", "high", f"{_TARGET}6.2: agents (agent entity, configuration, liveness) -> domain/cells kind agent",
           f"{_I}.agents"),
    *_rows("kernel", "kernel", "high", f"{_TARGET}6.2: sealed_envelope -> kernel (cryptographic primitives)",
           f"{_I}.sealed_envelope"),
    *_rows("edge", "adapters.provider", "high", f"{_TARGET}6.2 and 6.3: provider_auth, provider_keys -> edge/adapters/provider",
           f"{_I}.provider_auth", f"{_I}.provider_keys", f"{_D}.provider_keys"),
    *_rows("domain", "cells", "high", f"{_TARGET}6.3: cells -> domain/cells",
           f"{_D}.cells"),
    *_rows("domain", "cells", "high", f"{_TARGET}6.3: service_grants -> domain/cells (capability)",
           f"{_D}.service_grants"),
    *_rows("domain", "cells", "medium", f"{_TARGET}6.3: agent_templates, user_agent -> domain/cells (kind declaration and data)",
           f"{_D}.agent_templates", f"{_D}.user_agent"),
    *_rows("domain", "cells", "medium", f"{_TARGET}6.2: users, device, user_key, onboarding -> domain/cells kind user",
           f"{_I}.users", f"{_I}.device", f"{_I}.user_key", f"{_I}.onboarding"),
    *_rows("domain", "cells", "medium", f"{_TARGET}6.2: org_directory, org_membership, authorization, adapter_contracts -> domain/cells kind org and capability authorization",
           f"{_I}.org_directory", f"{_I}.org_membership", f"{_I}.authorization", f"{_I}.adapter_contracts"),
    *_rows("domain", "pac", "high", f"{_TARGET}6.3 and 6.4: pac, routine, workflow -> domain/pac",
           f"{_D}.pac", f"{_B}.routine", f"{_B}.workflow"),
    *_rows("domain", "messaging", "medium", f"{_TARGET}6.3: inbox, delivery, conversations, dispatch -> domain/messaging",
           f"{_D}.inbox", f"{_D}.delivery", f"{_D}.conversations", f"{_D}.dispatch"),
    *_rows("domain", "messaging", "medium", f"{_TARGET}6.3: adapters/user_delivery -> domain/messaging",
           f"{_D}.adapters.user_delivery"),
    *_rows("edge", "adapters.platform", "high", f"{_TARGET}3 and 6.3: every external platform adapter -> edge/adapters/platform",
           *(f"{_D}.adapters.{name}" for name in (
               "lark", "dingtalk", "discord", "imessage", "mail", "matrix", "qq", "slack",
               "telegram", "wecom", "weixin", "whatsapp"))),
    *_rows("edge", "adapters.harness", "high", f"{_TARGET}6.3: claude, codex, pi, agy, agent_sdk, python_worker -> edge/adapters/harness",
           *(f"{_D}.harnesses.{name}" for name in ("claude", "codex", "pi", "agy", "agent_sdk", "python_worker"))),
    *_rows("runtime", "harness", "medium", f"{_TARGET}6.3: runtime, actor, turn_delivery, streaming, protocol, carrier, session_actor -> runtime/harness",
           *(f"{_D}.harnesses.{name}" for name in ("runtime", "actor", "turn_delivery", "streaming", "protocol", "carrier")),
           f"{_D}.session_actor"),
    *_rows("edge", "services", "medium", f"{_TARGET}6.3: service_connect, services, forwarding -> edge/services",
           f"{_D}.service_connect", f"{_D}.services", f"{_D}.forwarding"),
    *_rows("edge", "api", "medium", f"{_TARGET}6.3: request_catalog, ipc, facade, mcp, path_authz -> edge/api",
           f"{_D}.request_catalog", f"{_D}.ipc", f"{_D}.facade", f"{_D}.mcp", f"{_D}.path_authz"),
    *_rows("edge", "adapters.transport", "medium", f"{_TARGET}6.3: transport (zenoh, presence), network (routing, reachability, tailcat) -> edge/adapters/transport",
           f"{_D}.transport", f"{_D}.network"),
    *_rows("client", "cli", "high", f"{_TARGET}6.5: cli -> cli", f"{_S}.cli", "mobe.cli"),
    *_rows("client", "gui", "high", f"{_TARGET}6.5 and D9: gui -> gui",
           f"{_S}.gui", f"{_S}.request_http", f"{_S}.http_contract", "mobe.gui"),
)


@dataclass(frozen=True)
class Pending:
    """An old module whose owner section 6 leaves undecided. No rule is written against it.

    ``subtree`` true owns nothing below ``prefix``; false owns only ``prefix``
    and each child is judged by its own row.
    """

    prefix: str
    subtree: bool
    source: str


_Q3 = f"{_TARGET}Q3: decided item by item at the migration step"
_APP = f"{_TARGET}6.3: \"mainly core/app, split to the owning circle after item-by-item confirmation\" (medium); no single owner named"
_UNSPECIFIED = "not in module-structure-target section 6; owner to be decided before its migration step"
_BINDING = f"{_TARGET}6.3: model binding storage -> runtime/agent, its provider side -> edge/adapters/provider (one-to-many); step 7"
_SPLIT = f"{_TARGET}6.1: split between kernel and core/engine by use (medium); step 2"
_MIGRATION = f"{_TARGET}6.3: migration semantics -> core/engine, packaging and transport -> edge/adapters (one-to-many)"

PENDING: tuple[Pending, ...] = (
    Pending(_D, False, "the package __init__ of the old daemon is the transition hub and imports from every circle"),
    Pending(f"{_I}.facade", True, "facade-side type declarations of the old identity face; they import from every circle"),
    Pending(f"{_D}.orgfs", True, f"{_TARGET}5.2: OrgFS is split in two (org cell vs storage adapter); decided per file at step 5"),
    Pending(f"{_D}.org", True, f"{_TARGET}6.3 names org (cell actor, members, invites) -> domain/cells kind org, but the subtree holds both the Org Cell documents and the actor that hosts them; the OrgFS split fixes the boundary at step 5"),
    Pending(f"{_I}.agents.home", True, f"{_TARGET}6.2: agents.home -> runtime/agent AND edge/adapters/harness (one-to-many); steps 6 and 7"),
    Pending(f"{_D}.onboarding", True, "not named by module-structure-target section 6.3 (the onboarding named there under identity is another module); owner to be decided at step 5"),
    Pending(f"{_D}.user_key", True, f"{_APP}"),
    Pending("mobe.kernel.impl.facts", True, _SPLIT),
    Pending("mobe.kernel.impl.hooks", True, _SPLIT),
    Pending(f"{_D}.teleport", True, _MIGRATION),
    Pending(f"{_D}.transfer", True, _MIGRATION),
    Pending(f"{_D}.harnesses.model_routes", True, _BINDING),
    Pending(f"{_D}.harnesses.model_provider", False, _BINDING),
    Pending(f"{_D}.model_probe", True, _BINDING),
    Pending(f"{_D}.desired_state", True, _BINDING),
    Pending(f"{_D}.adapters", False, f"{_TARGET}6.3 names only adapters/lark and adapters/user_delivery; the adapter registry package is a mechanism, not a platform"),
    Pending(f"{_D}.adapters.channel", True, f"{_Q3} (adapter mechanism: shared chat channel authority)"),
    Pending(f"{_D}.adapters.common", True, f"{_Q3} (adapter mechanism: mechanisms shared by adapter implementations)"),
    Pending(f"{_D}.adapters.contracts", True, f"{_Q3} (adapter mechanism: contracts shared by every chat adapter driver)"),
    Pending(f"{_D}.adapters.registry", True, f"{_Q3} (adapter mechanism: daemon facade for adapter runtime and organization claims)"),
    Pending(f"{_D}.adapters.worker", True, f"{_Q3} (adapter mechanism: supervised worker isolation for native-backed adapters)"),
    Pending(f"{_D}.adapters.spec", False, f"{_Q3} (adapter mechanism: adapter specification)"),
    Pending(f"{_D}.adapters.storage", False, f"{_Q3} (adapter mechanism: adapter configuration storage)"),
    Pending(f"{_D}.adapters.rollback", False, f"{_Q3} (adapter mechanism: adapter configuration rollback)"),
    Pending(f"{_B}.service", True, f"{_Q3}: biz/service -> core/app OR edge/services, undecided"),
    Pending(f"{_B}.hooks", True, f"{_Q3}: biz/hooks undecided"),
    Pending(f"{_D}.hooks", True, f"{_Q3}: daemon hooks undecided"),
    Pending(f"{_S}.packaging", True, f"{_Q3}: packaging -> cli or a build script, undecided"),
    Pending(f"{_S}.daemon_wiring", True, f"{_TARGET}6.5: daemon_wiring -> core/app and the owning domains (one-to-many)"),
    Pending(f"{_S}.login", True, f"{_TARGET}6.5: login -> core (protocol and state), presentation stays in cli (one-to-many)"),
    Pending(f"{_S}.invites", True, f"{_TARGET}6.5: invites -> core (protocol and state), presentation stays in cli (one-to-many)"),
    Pending(f"{_D}.harnesses", False, "the package __init__ of the old harnesses tree imports from runtime/harness and every harness adapter"),
    *tuple(Pending(f"{_D}.harnesses.{name}", False, _UNSPECIFIED) for name in (
        "capabilities", "probe", "turn_ports", "worker_channel", "worker_relay",
    )),
    *tuple(Pending(f"{_D}.{name}", True, _APP) for name in (
        "application", "composition", "bootstrap", "configuration", "lifecycle", "lifecycle_manager", "processes",
        "operations", "upgrade", "autoupdate", "updates", "status", "actor_custody", "state_persistence",
        "route_registration", "runtime", "correlation", "identity",
    )),
    *tuple(Pending(f"{_D}.{name}", True, _UNSPECIFIED) for name in (
        "alias_resolver", "api", "desired_state_io", "forwarding_config", "inbox_watch",
        "state_db",
    )),
    *tuple(Pending(f"{_I}.{name}", False, _UNSPECIFIED) for name in (
        "identity_slug", "identity_transaction", "worker_session",
    )),
    Pending(f"{_I}.principal", False, f"{_UNSPECIFIED}; PAC principal grammar, belongs with domain/pac once confirmed"),
    Pending(f"{_I}.pac_errors", False, f"{_UNSPECIFIED}; PAC error surface, belongs with domain/pac once confirmed"),
    Pending(f"{_B}.turn_pulse", False, _UNSPECIFIED),
    Pending(f"{_B}.usage", True, f"{_TARGET}6.5 names usage only inside daemon_wiring; the biz usage owner is undecided"),
    Pending(f"{_B}.usage_actor", False, f"{_TARGET}6.5 names usage only inside daemon_wiring; the biz usage actor owner is undecided"),
    *tuple(Pending(f"{_S}.{name}", False, _UNSPECIFIED) for name in (
        "daemon_spawn", "plugins", "upgrade_bootstrap", "worker_context",
    )),
)


def under(module: str, prefix: str) -> bool:
    return module == prefix or module.startswith(prefix + ".")


def owner_of(module: str) -> Owner | None:
    """The longest-prefix owner of ``module`` in the old five domains."""

    best = None
    for row in OWNERS:
        if (module == row.prefix if row.exact else under(module, row.prefix)) and (best is None or len(row.prefix) > len(best.prefix)):
            best = row
    return best


def pending_of(module: str) -> Pending | None:
    """The longest-prefix pending row that covers ``module`` exactly (``subtree``) or by equality."""

    best = None
    for row in PENDING:
        if (under(module, row.prefix) if row.subtree else module == row.prefix):
            if best is None or len(row.prefix) > len(best.prefix):
                best = row
    return best


def _is_old_face(parts: list[str]) -> bool:
    """A public face of the old five domains: only the domain entry and its ``interface``."""

    return len(parts) == 2 or (len(parts) == 3 and parts[2] == "interface")


def _classify_new(parts: list[str]) -> tuple[str, Owner | None]:
    """Ownership in the new tree by longest segment prefix: ``mobe.core.<circle>[.<sub>…][.impl.…]``.

    An owned subtree may contain implementation directly or under ``impl``.
    Only entries at logical boundaries can declare a public face. Concrete
    adapter and kind entry modules remain implementations until given a face.
    """

    if parts[2:] in ([], ["interface"]):
        return "face", None
    if parts[2] not in CORE_CIRCLES:
        return "unmapped", None
    path = [parts[2]]
    kind = "face"
    for index, segment in enumerate(parts[3:], start=3):
        position = ".".join(path)
        if segment == "interface" and index == len(parts) - 1:
            break
        if segment in NEW_SUBMODULES.get(position, ()):
            path.append(segment)
            continue
        if segment != "impl" and (
            position in CLOSED_OWNERS or
            (position == "edge.adapters.platform" and (segment not in PLATFORM_FILES or index != len(parts) - 1))
        ):
            return "unmapped", None
        kind = "owned"
        break
    module = ".".join(parts)
    if module in DECLARED_CORE_FACES:
        kind = "face"
    elif kind == "face" and ".".join(path) in CONCRETE_OWNERS and parts[-1] != "interface":
        kind = "owned"
    return kind, Owner(module, path[0], ".".join(path[1:]) or path[0], "new", NEW_TREE_ROOT)


def _classify_old(module: str, parts: list[str]) -> tuple[str, Owner | None]:
    """Ownership in the old five domains: only a domain entry and its ``interface`` are public faces."""

    if module in OUTER_ENTRIES or parts[1] == "skills":
        return "face", None
    if parts[1] in ("daemon", "identity", "biz", "shell", "kernel") and _is_old_face(parts):
        return "face", owner_of(module) if parts[1] == "kernel" else None
    pending = pending_of(module)
    owner = owner_of(module)
    if pending is not None and (owner is None or len(pending.prefix) >= len(owner.prefix)):
        return "pending", None
    if owner is not None:
        return "owned", owner
    return "unmapped", None


def classify(module: str) -> tuple[str, Owner | None]:
    """``(kind, owner)`` for a product module name.

    kind is ``owned`` (the M rules judge it), ``pending`` (neutral: the closure
    walk passes through, no rule is written against it), ``face`` (a public
    face or outer entry; new faces carry their rule position) or ``unmapped`` (nothing in this
    table names it; the gate reports ``unmapped-logical-module``).
    """

    parts = module.split(".")
    if parts[0] != "mobe":
        return "unmapped", None
    if len(parts) == 1:
        return "face", None
    if parts[1] == "core":
        return _classify_new(parts)
    return _classify_old(module, parts)


def logical_owner(module: str) -> str | None:
    """Implementation access belongs to a logical module, never to an aggregate circle face."""

    kind, owner = classify(module)
    if owner is None or (kind == "face" and owner.path in ("domain", "runtime", "edge")):
        return None
    return owner.path


def selector_matches(selector: str, module: str, *, public: bool | None = None) -> bool:
    """True when the logical ``selector`` covers ``module``.

    A selector is a dotted path below a circle: ``domain``, ``domain.pac``,
    ``edge.adapters.storage``. It covers every module owned by that path and
    the public faces of that path in the new tree. A trailing ``.impl`` keeps
    only the implementation modules, so a public face never matches it:
    ``domain.cells.impl``, ``app.impl``. An initial ``=`` matches just that
    logical position, including its direct face and implementation.
    """

    if selector == "core":
        return module in (NEW_TREE_ROOT, f"{NEW_TREE_ROOT}.interface")
    impl_only = selector.endswith(".impl")
    base = selector.removesuffix(".impl") if impl_only else selector
    kind, owner = classify(module)
    implementation = kind == "owned" or (kind == "face" and public is False)
    if owner is None or (impl_only and not implementation):
        return False
    return owner.path == base[1:] if base.startswith("=") else under(owner.path, base)


@dataclass(frozen=True)
class MRule:
    """One M row: a module under ``sources`` must not load a module under ``forbidden``.

    ``rule_id`` is ``M<number>/<slug>``. ``forbidden`` holds logical selectors
    (see ``selector_matches``); the first selector a target matches is the
    ``forbidden`` name of the violation. ``basis`` quotes the rule text.
    """

    rule_id: str
    sources: tuple[str, ...]
    forbidden: tuple[str, ...]
    basis: str
    allowed_faces: tuple[str, ...] = ()
    allow_own_module: bool = False


_DOMAIN_IMPL = ("domain.cells.impl", "domain.pac.impl", "domain.messaging.impl", "domain.impl")
_RUNTIME = ("runtime.harness", "runtime.agent", "runtime.ports", "runtime")
_RUNTIME_IMPL = tuple(f"{path}.impl" for path in _RUNTIME)
_CORE = ("domain", "runtime", "edge", "engine", "app", "core")
_ADAPTERS = ("edge.adapters.harness", "edge.adapters.platform", "edge.adapters.provider",
             "edge.adapters.storage", "edge.adapters.transport", "=edge.adapters")

M_RULES: tuple[MRule, ...] = (
    MRule("M1/client-core", ("client",), _CORE,
          "M1 (D6): cli and gui do not import core; kernel and shared are allowed"),
    MRule("M2/domain-edge-app", ("domain",), ("edge", "app", *_RUNTIME, "engine.impl", "client", "core"),
          "M2 (A1, A2, A3): domain uses runtime and engine public faces, kernel and shared",
          allowed_faces=("runtime", "engine", "kernel")),
    MRule("M3/runtime-domain-impl", ("runtime",), _DOMAIN_IMPL,
          "M3 (A1, A4): runtime does not import a domain implementation; runtime public faces, ports and kernel are allowed"),
    MRule("M4/adapter-domain-runtime-impl", ("edge.adapters",),
          _DOMAIN_IMPL + _RUNTIME_IMPL + ("domain", *_RUNTIME, *_ADAPTERS, "edge", "engine", "app", "client", "core"),
          "M4 (A4): edge/adapters uses only its own module, runtime/ports public faces, kernel and shared",
          allowed_faces=("runtime.ports", "kernel"), allow_own_module=True),
    MRule("M5/pac-cells-impl", ("domain.pac",), ("domain.cells.impl",),
          "M5 (A5): pac cooperates with cells only through cell addresses, messaging and public capabilities"),
    MRule("M6/storage-domain-impl", ("edge.adapters.storage", "=edge.adapters"), _DOMAIN_IMPL,
          "M6 (A6), static part only: a storage adapter imports no domain implementation"),
    MRule("M7/no-app-impl-import", ("domain", "runtime", "edge"), ("app.impl",),
          "M7 (A7), static part only: domain, runtime and edge import no app implementation"),
)
