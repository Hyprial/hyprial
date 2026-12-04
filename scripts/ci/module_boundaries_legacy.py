# Decision record (file header; no inline comments by repository rule):
# - Core restructure step 0 (2026-12-03) moved the five-domain INTRA rule table
#   and its allowances out of check_module_boundaries.py, unchanged, so that the
#   gate entry stays under its line budget while the M1-M7 rows of the target
#   structure (module_boundaries_rules.py) join the same walk.
# - #163 adds the moved prefixes while keeping the literal historical rows.
#   The moved cells target keeps the old daemon cells scope; its new siblings
#   from old identity and daemon packages still use the independent M rules.
#   The active dirty witnesses are the moved copies of the historical rows.
#   The previous threads and links top-level trees were absent at #163; the
#   fallback app paths keep the fence if either path is reintroduced.
# - kernel_non_manysys discovers the kernel impl siblings per scanned root; its
#   default root is the repository that holds this file (scripts/ci -> repo).
"""The historical INTRA rules and their projections into the core layout.

Loaded by path next to ``check_module_boundaries.py``; imports only the
standard library.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

DOMAINS = ("kernel", "identity", "daemon", "biz", "shell")
SHARED_PACKAGES = ("mobe.error",)


def under(module: str, prefix: str) -> bool:
    return module == prefix or module.startswith(prefix + ".")


@dataclass(frozen=True)
class IntraRule:
    """One row of INTRA_DOMAIN_RULES: modules under ``sources`` must not load ``forbidden``.

    Decisions (cell model phase A, slice T, B1/B2):

    - The five-domain rule says nothing inside a domain, so the daemon's isolated
      layers are pinned here.  network and delivery never load orgfs, cells or
      conversations; threads never loads conversations, orgfs or cells except the
      pure ``cells.params``; conversations never loads the inbox engine,
      application, network, composition, links or threads.
    - A row is enforced in two ways.  ``Audit.edge`` rejects any literal import of
      a forbidden module from a source module, wherever the import sits
      (module level, function body or ``TYPE_CHECKING``).  ``Audit.intra_closure``
      then walks what the import really loads: every package ``__init__`` on the
      way, every module-level import of the reached modules, and the provider of a
      symbol taken from a lazy public face.  Imports inside functions and under
      ``TYPE_CHECKING`` deeper in the chain are not followed, because they do not
      run at import time and would make every module reach the whole daemon.
    - An allowance lifts one row for one source subtree and one target subtree.
      The lift carries through imports that stay inside the same forbidden
      package (``cells.params`` may load ``cells.model``), but not through a
      package ``__init__`` reached only as a parent, and never to another
      forbidden package.
    - Violations carry the rule id in ``rule`` and print one line per violation on
      stderr so a CI log names the broken row without opening the JSON.

    Decisions (cell model phase B, S9a + S10 adjustment):

    - inbox never loads threads (and never orgfs, cells or conversations), and
      user-delivery likewise never loads orgfs, cells, conversations or threads.
      network and delivery never load orgfs, cells or conversations; under S10
      they may load threads (per the S9 spec that names only those three), so
      threads is not in their row.  ``application.messaging.delivery`` never
      loads orgfs, cells or conversations.  It may load ``delivery`` and
      ``threads`` (the send gate), so those are simply not in its row.
    - ``application.messaging.delivery`` is dirty on the real tree: every module
      under it loads the ``application`` package ``__init__`` (the daemon
      composition root) and ``lark`` imports the ``composition`` hub, both of
      which reach orgfs and cells at import time.  DIRTY_DELIVERY records each
      measured (module, first hop, forbidden package) so the row still catches
      every new path.  An entry excuses one source module, only through the
      named witness (the first module of the chain outside the row's own
      sources), only for the listed packages, and never a literal import.  The walk keeps one visit set per first hop for such a
      module, so a second path through another hop is still reported.
    - DIRTY_DELIVERY only shrinks: an entry that no longer excuses a path is the
      violation ``stale-intra-dirty-allowance`` and must be deleted, and
      tests/tooling/architecture/boundaries/test_intra_domain_rules.py pins the
      recorded set as an upper bound, so adding an entry is a reviewed diff.
      Staleness is judged only on a tree that has the row's source package, so
      a synthetic tree without it reports nothing, while a deleted module of
      the real package still leaves its entry stale.
    """

    rule_id: str
    sources: tuple[str, ...]
    forbidden: tuple[str, ...]
    target_exclusions: tuple[str, ...] = ()


@dataclass(frozen=True)
class IntraAllowance:
    """A sanctioned edge from ``source`` modules into the ``target`` subtree."""

    source: str
    target: str


@dataclass(frozen=True)
class IntraDirty:
    """A measured, shrink-only exemption: ``source`` may reach ``forbidden`` only through ``witness``."""

    rule_id: str
    source: str
    witness: str
    forbidden: tuple[str, ...]
    reason: str


DAEMON_IMPL = "mobe.daemon.impl"
KERNEL_IMPL = "mobe.kernel.impl"
DEFAULT_ROOT = Path(__file__).resolve().parents[2]
STATIC_KERNEL_SIBLINGS = (
    "actor_runtime", "configuration", "contracts", "facts", "hooks",
    "ipc", "log", "observation", "primitives", "processes",
)


def kernel_non_manysys(root: Path = DEFAULT_ROOT) -> tuple[str, ...]:
    names = set(STATIC_KERNEL_SIBLINGS)
    impl_dir = root / "src/mobe/kernel/impl"
    if impl_dir.is_dir():
        for entry in impl_dir.iterdir():
            name = entry.name if entry.is_dir() else entry.stem if entry.suffix in {".py", ".pyi"} else ""
            if name and not name.startswith(".") and name not in {"__pycache__", "__init__", "manysys"}:
                names.add(name)
    return (
        "mobe.kernel.interface", *(f"{KERNEL_IMPL}.{name}" for name in sorted(names)),
        *SHARED_PACKAGES, *(f"mobe.{domain}" for domain in DOMAINS if domain != "kernel"),
        "mobe.core.engine", "mobe.core", "mobe.cli", "mobe.gui",
    )


KERNEL_NON_MANYSYS = kernel_non_manysys()
ISOLATED_FROM_CELLS = tuple(f"{DAEMON_IMPL}.{name}" for name in ("orgfs", "cells", "conversations"))
ISOLATED_FROM_THREADS = (*ISOLATED_FROM_CELLS, f"{DAEMON_IMPL}.threads")
MESSAGING_DELIVERY = f"{DAEMON_IMPL}.application.messaging.delivery"
USER_DELIVERY = "mobe.core.domain.messaging.user_delivery"
USER_LEDGER = "mobe.core.edge.adapters.storage.user_delivery.ledger"
USER_ADAPTERS = ("mobe.core.edge.adapters.transport.transport.user_delivery", USER_LEDGER)
LEGACY_INTRA_RULES = (
    IntraRule("intra/user-delivery-policy", (USER_DELIVERY,), ("mobe.core.edge.adapters.transport", USER_LEDGER)),
    IntraRule("intra/messaging-user-port", ("mobe.core.app.application.messaging",), USER_ADAPTERS),
    IntraRule("intra/user-delivery-port-only", (*USER_ADAPTERS, "mobe.core.runtime.ports.interface", "mobe.core.runtime.ports.user_delivery"),
              tuple(f"{USER_DELIVERY}.{name}" for name in ("actor", "ledger_actor", "receiver"))),
    IntraRule("intra/manysys-leaf", (f"{KERNEL_IMPL}.manysys",), KERNEL_NON_MANYSYS),
    IntraRule("intra/network-isolation", (f"{DAEMON_IMPL}.network",), ISOLATED_FROM_CELLS),
    IntraRule("intra/delivery-isolation", (f"{DAEMON_IMPL}.delivery",), ISOLATED_FROM_CELLS),
    IntraRule("intra/inbox-isolation", (f"{DAEMON_IMPL}.inbox",), ISOLATED_FROM_THREADS),
    IntraRule("intra/messaging-delivery-isolation", (MESSAGING_DELIVERY,), ISOLATED_FROM_CELLS),
    IntraRule("intra/user-delivery-isolation", (f"{DAEMON_IMPL}.adapters.user_delivery",),
              (*ISOLATED_FROM_CELLS, f"{DAEMON_IMPL}.threads")),
    IntraRule("intra/threads-isolation", (f"{DAEMON_IMPL}.threads",),
              tuple(f"{DAEMON_IMPL}.{name}" for name in ("conversations", "orgfs", "cells"))),
    IntraRule("intra/conversations-isolation", (f"{DAEMON_IMPL}.conversations",),
              tuple(f"{DAEMON_IMPL}.{name}" for name in ("inbox", "application", "network", "composition", "links", "threads"))),
)
CORE_APP = "mobe.core.app"
MESSAGING = "mobe.core.domain.messaging"
MOVED_CELLS = "mobe.core.domain.cells"
MOVED_INTRA_PREFIXES = {
    DAEMON_IMPL: CORE_APP,
    f"{DAEMON_IMPL}.network": "mobe.core.edge.adapters.transport.network",
    f"{DAEMON_IMPL}.orgfs": "mobe.core.edge.adapters.storage.replicated_spaces",
    f"{DAEMON_IMPL}.cells": MOVED_CELLS,
    f"{DAEMON_IMPL}.conversations": f"{MESSAGING}.conversations",
    f"{DAEMON_IMPL}.delivery": f"{MESSAGING}.delivery",
    f"{DAEMON_IMPL}.inbox": f"{MESSAGING}.inbox",
    f"{DAEMON_IMPL}.adapters.user_delivery": f"{MESSAGING}.user_delivery",
    MESSAGING_DELIVERY: f"{CORE_APP}.application.messaging.delivery",
    f"{DAEMON_IMPL}.application": f"{CORE_APP}.application",
    f"{DAEMON_IMPL}.composition": f"{CORE_APP}.composition",
    f"{DAEMON_IMPL}.links": f"{CORE_APP}.links",
    f"{DAEMON_IMPL}.threads": f"{CORE_APP}.threads",
}
MOVED_CELL_SIBLINGS = tuple(f"mobe.core.domain.cells.{name}" for name in (
    "adapter_contracts", "agent_templates", "authorization", "kinds", "service_grants", "user_agent",
))


def with_moved_prefixes(prefixes: tuple[str, ...]) -> tuple[str, ...]:
    return prefixes + tuple(MOVED_INTRA_PREFIXES[prefix] for prefix in prefixes if prefix in MOVED_INTRA_PREFIXES)


INTRA_DOMAIN_RULES = tuple(
    IntraRule(row.rule_id, with_moved_prefixes(row.sources), with_moved_prefixes(row.forbidden),
              MOVED_CELL_SIBLINGS if f"{DAEMON_IMPL}.cells" in row.forbidden else ())
    for row in LEGACY_INTRA_RULES
)
INTRA_DOMAIN_ALLOWANCES: tuple[IntraAllowance, ...] = ()


_MESSAGING_RULE = "intra/messaging-delivery-isolation"
_ORGFS_AND_CELLS = (f"{DAEMON_IMPL}.orgfs", f"{DAEMON_IMPL}.cells")
_APP_ROOT = "application __init__ (daemon composition root) loads orgfs.runtime and, via sessions.turns, cells.observability"
LEGACY_DIRTY_DELIVERY: tuple[IntraDirty, ...] = (
    *(IntraDirty(_MESSAGING_RULE, f"{MESSAGING_DELIVERY}{suffix}", f"{DAEMON_IMPL}.application", _ORGFS_AND_CELLS, _APP_ROOT)
      for suffix in ("", ".lark", ".sends", ".status_queries", ".wake")),
    IntraDirty(_MESSAGING_RULE, f"{MESSAGING_DELIVERY}.lark", f"{DAEMON_IMPL}.composition", (f"{DAEMON_IMPL}.cells",),
               "composition hub: composition.domains loads cells.observability.policy"),
    IntraDirty(_MESSAGING_RULE, f"{MESSAGING_DELIVERY}.sends", f"{DAEMON_IMPL}.composition", (f"{DAEMON_IMPL}.cells",),
               "composition hub: composition.domains loads cells.observability.policy"),
    IntraDirty(_MESSAGING_RULE, f"{MESSAGING_DELIVERY}.status_queries", f"{DAEMON_IMPL}.application.actors.agents_admin",
               _ORGFS_AND_CELLS, "agents_admin reaches the application composition root"),
    IntraDirty(_MESSAGING_RULE, f"{MESSAGING_DELIVERY}.status_queries", f"{DAEMON_IMPL}.application.actors.agents_admin.registry_ops",
               _ORGFS_AND_CELLS, "registry_ops reaches the application composition root and the composition hub"),
)


def moved_intra_module(module: str) -> str:
    prefix = max((prefix for prefix in MOVED_INTRA_PREFIXES if under(module, prefix)), key=len)
    return MOVED_INTRA_PREFIXES[prefix] + module[len(prefix):]


DIRTY_DELIVERY = tuple(
    IntraDirty(entry.rule_id, moved_intra_module(entry.source), moved_intra_module(entry.witness),
               tuple(moved_intra_module(prefix) for prefix in entry.forbidden), entry.reason)
    for entry in LEGACY_DIRTY_DELIVERY
)


def witness_of(rule: IntraRule, via: tuple[str, ...]) -> str:
    """The first hop of an import chain that leaves the rule's own source packages."""

    return next((module for module in via if not any(under(module, prefix) for prefix in rule.sources)), via[0])


def intra_rules_for(module: str) -> list[IntraRule]:
    return [rule for rule in INTRA_DOMAIN_RULES if any(under(module, prefix) for prefix in rule.sources)]


def intra_forbidden(rule: IntraRule, module: str) -> str | None:
    if any(under(module, prefix) for prefix in rule.target_exclusions):
        return None
    return next((prefix for prefix in rule.forbidden if under(module, prefix)), None)
