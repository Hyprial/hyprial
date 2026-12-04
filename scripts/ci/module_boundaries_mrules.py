# Decision record (file header; no inline comments by repository rule):
# - LOADED BY PATH next to the gate: the tests load the gate by path and the
#   gate imports this module by name, so `scripts/ci` is on `sys.path` then.
#   Loaded alone by path (a test may), the import of module_boundaries_rules
#   raises ModuleNotFoundError: the handler inserts the directory of this file
#   and imports again. No relative import on either road.
# - Purpose (core restructure step 0, 2026-12-03): the M1-M7 half of the module
#   boundary gate. It reads the import graph the gate's Audit already built
#   (links, loads, sources, bindings, faces) and owns nothing else, so the gate
#   entry file stays under its line budget. The rows and the ownership table
#   live in module_boundaries_rules.py.
# - SAME MECHANISM AS THE `intra/*` ROWS. A literal import of a forbidden
#   module is a violation wherever it sits (module level, function body,
#   `TYPE_CHECKING`). A function-local first hop also loads its target's
#   import-time closure. Deeper hops follow eager imports only, including
#   package initialization and symbol resolution through legacy faces.
# - PENDING MODULES ARE NEUTRAL (coordinator ruling 2026-12-03). The walk goes
#   through a module whose owner the design leaves undecided, and only a module
#   WITH an owner is a forbidden target. The old daemon package `__init__` is a
#   hub that imports from every circle; counting it as a target would record
#   the hub, not a dependency, and would make the ledger uninformative.
# - ONE PASS PER RULE, NOT ONE PER ORIGIN. The `intra/*` rows have narrow
#   sources, so a breadth-first walk per origin is cheap. An M row's sources
#   can be a whole circle, and the per-origin walk measured 583 s on the real
#   tree. `Reach` computes once, for every module that is neither a source nor
#   forbidden of the rule, the forbidden selectors it reaches at import time;
#   each origin then reads the sets of what it loads. Measured on the real
#   tree (3 back-to-back runs, medians): the original gate 20.9 s, this gate
#   35.7 s, 1.71x; the seven M rules about 15 s of it.
# - THE REACH SET IS THE ONE OF THE STRONGLY CONNECTED COMPONENT. The first
#   version set an empty reach set when a module entered its depth-first stack
#   and skipped the module afterwards. A module read while it was still on the
#   stack (an import cycle: a package `__init__` loads its modules and each of
#   them loads the package) contributed nothing, and its caller was never
#   computed again. That missed violations: on random graphs whose modules are
#   pending, so that origins share reach sets, 81 of 600 had a reach the plain
#   walk finds and the gate did not report. The real tree showed none of it
#   (219 identities, the same as a plain per-origin walk), which is why
#   nothing was visible. Components are now settled in the order the
#   depth-first pass completes them (reverse topological), so a reach set is
#   read only after it is complete; the result does not depend on the order
#   of the origins. After the change the same 600 graphs, 300 larger ones and
#   400 graphs of sources only are identical to the plain walk.
# - THE COMMAND LINE WAS CHECKED APART FROM `judge`. `judge` calls `scan`, not
#   `main`, so the red/green evidence never reached the stderr lines. A tree
#   with a hit its ledger does not hold crashed `main` (KeyError): a hit
#   carries `from`, a ledger entry `source`. `compare` now gives a new
#   violation both keys, and an unreadable ledger is reported on stderr as
#   well (`describe`), where the gate went red with an empty stderr.
# - A TREE WITHOUT `scripts/ci` HAS NO LEDGER and every M hit is new; a tree
#   that has the directory but lost the file fails closed
#   (`invalid-module-boundary-baseline`). CI fetches the exact GitHub event
#   base and compares against its ledger. When a successful tree lookup finds
#   no ledger at that base, the explicit first-seed mode uses the separately
#   reviewed #163 identity projection.
# - THE STOP RULE OF THE CLOSURE IS THE RULE'S OWN SOURCE SET, as in
#   `intra_walk`: a module that lies in the rule's sources is not expanded,
#   because a dependency between two source modules is judged from that module.
#   So a source module is never part of a shared reach set. An origin also
#   loads its ancestor packages; the walk starts from them exactly like
#   `intra_walk`, except from the ancestors that are themselves sources.
# - VIOLATION IDENTITY is (rule, source module, forbidden selector). `target`
#   (the forbidden module reached) and `witness` are diagnostic. Target drift
#   is reported without failing the gate and may be synced explicitly. A new
#   path under an already recorded identity can pass, even if the path changes
#   the representative target. Move-specific source normalization is deferred
#   to the corresponding migration step.
#   A literal import is reported as it is with an
#   empty `via`, a closure hit once per (origin, selector), like `intra_walk`
#   reports once per forbidden package. Fixing one path therefore does not turn
#   the next path of the same origin into a stale entry plus a new one. Only an
#   import statement that names a forbidden module is literal; a symbol taken
#   from a face is a closure hit (first hop: the module providing it).
# - NEW FACES ARE PUBLIC DEPENDENCIES. The consumer depends on the face,
#   and the face's own imports are checked at their origin. Its implementation
#   is not part of the consumer's M-rule closure. Legacy faces remain transition
#   hubs and still resolve providers, including when `from ... import name`
#   requests an attribute from a lazy facade (`_FACADE_EXPORTS`).
# - `witness` IS A CHAIN OF IMPORT-TIME LOADS: the first module the origin
#   loads on the way to the forbidden module, then the module that one loads,
#   and so on, the forbidden module (`target`) last, like `via` of
#   `intra_walk`. It is the shortest such route, found over the loads from the
#   module the origin imports. An origin whose own import names a forbidden
#   module has an empty witness. A module usually reaches a selector by several
#   routes: removing the route the witness shows does not clear the identity
#   while another route remains.
# - LEDGER. scripts/ci/module-boundary-baseline.json holds one entry per
#   identity with a mandatory `reason`, one entry per line so a diff shows the
#   exact identity that changed. It only shrinks: an entry without a violation
#   in the tree is `stale-module-boundary`, a violation without an entry is
#   `module-boundary`. With `--base-ref` the ledger of that git ref is a growth
#   ceiling as well (`ledger-growth`), so a PR cannot add ledger entries to
#   make itself green. The ledger is compared by identity, never by count.
# - THE NEW TREE `mobe.core.*` is judged by `core_edge` with the same strength
#   as the five-domain rule, because that rule is silent for a source it does
#   not map: across two logical modules an import must take the public face
#   (`public-face-bypass`), a symbol taken from a new-tree face must be listed
#   there (`unlisted-public-symbol`), and a module that imports an
#   implementation of the old domains or of the new tree is a face bypass too.
#   Within one logical module everything is allowed, as within one old domain.
# - THE BORDER IS JUDGED FROM BOTH SIDES (coordinator review 2026-12-03). The
#   first version returned early for a PENDING target and judged a face bypass
#   only for a source in the new tree. So a new-tree module could import the
#   implementation of any of the pending old modules (704 of them on the real
#   tree) silently, and an old module could import a new-tree implementation
#   silently. Pending means the design has not named the owner, not that its
#   implementation may be entered. The rule is one for every source: an
#   implementation may be entered by a module of ITS OWN logical module only.
#   An old module keeps the logical module of its OWNERS row during the
#   transition, so a half-moved sub-module stays whole (old `daemon.impl.pac`
#   may import new `core.domain.pac.impl`), and a module that belongs to no
#   logical module (a pending one, or the face of the tree root or of a
#   circle) may enter none. Verified on the real tree: still 219 identities,
#   the same ones; the new tree holds empty faces only today.
"""M1-M7 closure walk, new-tree face judgement and ledger comparison.

This module is loaded by path next to ``check_module_boundaries.py`` (the
``scripts/`` tree is not a package) and falls back to its own directory for
``module_boundaries_rules``, so a test may load it alone by path.

Public entry points for the gate and for tests:
``walk(audit, rule=None)`` -> M violations of the graph an ``Audit`` built;
``unmapped(audit)`` -> modules the ownership table does not name;
``core_edge(audit, source, node, edge)`` -> True when it judged the edge;
``SCAFFOLD`` -> the files every tree needs for the five-domain gate to stay silent;
``judge(scan, files, rule_id=None, pending=())`` -> the gate (``scan``) on a synthetic tree, sorted by ``split``;
``split(report, rule_id=None)`` -> ``{'hits': M violations, 'others': the rest, 'red': bool}``;
``ledger_diff(root, report, base_ref, sync_targets, audit_tree)`` -> ledger violations and
updates to the scan report; ``compare(hits, ledger, base)`` -> the ledger diff;
``parse_ledger(document, where)`` / ``read_ledger(path)`` / ``read_git_ledger(root, ref)``.
"""

from __future__ import annotations

from collections import Counter, deque
import io
import json
import re
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile

try:
    import module_boundaries_rules as rules
    from module_boundaries_scan import version_metadata
except ModuleNotFoundError:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import module_boundaries_rules as rules
    from module_boundaries_scan import version_metadata

LEDGER_RELATIVE_PATH = "scripts/ci/module-boundary-baseline.json"
SEED_COMMIT = "d331ad2ce369c5633663e5815b7772b6db834940"
SEED_BASE = "2cdd855bb5a07dd86c6cc6bcc95e74b9290dceb9"
SEED_REASON = "#163 搬迁前已存在，按新布局投影；待逐模块清偿"
EDGE_RULES = frozenset({"public-face-bypass", "reverse-domain"})
LEDGER_VERSION = 2
LEDGER_FIELDS = {"rule", "source", "forbidden", "target", "witness", "reason"}
LEDGER_POLICY = (
    "M1-M7 identities and counted public-face-bypass/reverse-domain import identities from #163. "
    "Live findings must match the ledger. Once seeded, the event base ledger may only shrink."
)
NEW_VIOLATION = "module-boundary"
TARGET_DRIFT = "target-drift"
STALE_ENTRY = "stale-module-boundary"
LEDGER_GROWTH = "ledger-growth"
INVALID_LEDGER = "invalid-module-boundary-baseline"
UNMAPPED = "unmapped-logical-module"


def forbidden_selector(audit, rule: rules.MRule, module: str) -> str | None:
    """The first selector of ``rule`` that covers ``module``."""

    public = module in audit.core_faces or module in ("mobe.kernel", "mobe.kernel.interface")
    if public and any(rules.selector_matches(path, module) for path in rule.allowed_faces):
        return None
    return next((selector for selector in rule.forbidden if rules.selector_matches(selector, module, public=public)), None)


def is_source(rule: rules.MRule, module: str) -> bool:
    return any(rules.selector_matches(selector, module) for selector in rule.sources)


def m_boundary(audit, rule: rules.MRule, module: str) -> bool:
    return module in audit.core_faces or (
        "kernel" in rule.allowed_faces and module in ("mobe.kernel", "mobe.kernel.interface")
    )


def m_loads(audit, rule: rules.MRule, target: str, symbol: str | None) -> list[tuple[str, bool, bool]]:
    """Public dependencies stop at their face; legacy transition hubs can still resolve providers."""

    if m_boundary(audit, rule, target):
        return [(target, False, True)]
    loads = audit.intra_loads(target, symbol, stop_at=audit.core_faces.__contains__)
    return [entry for entry in loads if not (entry[1] and (
        entry[0] not in audit.sources or entry[0] in audit.empty_initializers or m_boundary(audit, rule, entry[0])
    ))]


def eager_loads(audit, rule: rules.MRule, module: str) -> list[tuple[str, bool, bool]]:
    """What ``module`` loads at import time through its own imports: (loaded, parent_only, literal)."""

    if m_boundary(audit, rule, module):
        return []
    return [loaded for target, symbol, _, eager, _ in audit.links.get(module, []) if eager
            for loaded in m_loads(audit, rule, target, symbol)]


class Reach:
    """Per rule: the forbidden selectors each module reaches at import time, computed once per module.

    A module that lies in the rule's sources is never expanded and never
    memoised: a dependency between two source modules is judged from that
    module, as in the `intra/*` walk. The other modules form a directed graph
    (an import cycle is common: a package `__init__` imports its modules and
    each of them loads the package). The reach set of a module is the reach
    set of its strongly connected component: every module of the component
    reaches what any of them reaches. Components are settled in the order the
    depth-first pass completes them, which is reverse topological, so every
    component is read only after it was settled. The result does not depend on
    the order in which the origins ask.
    """

    def __init__(self, audit, rule: rules.MRule):
        self.audit = audit
        self.rule = rule
        self.memo: dict[str, set[tuple[str, str]]] = {}
        self._sources: dict[str, bool] = {}
        self._forbidden: dict[str, tuple[str, str] | None] = {}
        self._order: dict[str, int] = {}
        self._low: dict[str, int] = {}
        self._stack: list[str] = []
        self._open: set[str] = set()

    def _is_source(self, module: str) -> bool:
        if module not in self._sources:
            self._sources[module] = is_source(self.rule, module)
        return self._sources[module]

    def forbidden(self, module: str) -> tuple[str, str] | None:
        if module not in self._forbidden:
            selector = forbidden_selector(self.audit, self.rule, module)
            owner = rules.logical_owner(module) if self.rule.allow_own_module and self._is_source(module) else None
            self._forbidden[module] = (selector, owner or "") if selector is not None else None
        return self._forbidden[module]

    def expandable(self, module: str) -> bool:
        """True for a module the walk goes through: neither a source of the rule nor a forbidden module."""

        return not self._is_source(module) and self.forbidden(module) is None

    def through(self, module: str) -> set[tuple[str, str]]:
        """The forbidden selectors ``module`` reaches at import time; empty for a source or a forbidden module."""

        if not self.expandable(module):
            return set()
        if module not in self.memo:
            self._components(module)
        return self.memo[module]

    def _components(self, root: str):
        """Depth-first pass from ``root`` over the expandable modules; each component is settled when it closes."""

        self._order[root] = self._low[root] = len(self._order)
        self._stack.append(root)
        self._open.add(root)
        work = [(root, iter(eager_loads(self.audit, self.rule,root)))]
        while work:
            current, edges = work[-1]
            loaded = next((edge for edge in edges if self.expandable(edge[0])), None)
            if loaded is not None:
                name = loaded[0]
                if name not in self._order:
                    self._order[name] = self._low[name] = len(self._order)
                    self._stack.append(name)
                    self._open.add(name)
                    work.append((name, iter(eager_loads(self.audit, self.rule,name))))
                    continue
                if name in self._open:
                    self._low[current] = min(self._low[current], self._order[name])
                continue
            work.pop()
            if work:
                self._low[work[-1][0]] = min(self._low[work[-1][0]], self._low[current])
            if self._low[current] == self._order[current]:
                self._settle(self._stack[self._stack.index(current):])
                del self._stack[self._stack.index(current):]

    def _settle(self, members: list[str]):
        found: set[tuple[str, str]] = set()
        for member in members:
            for loaded, _only, _literal in eager_loads(self.audit, self.rule,member):
                selector = self.forbidden(loaded)
                if selector is not None:
                    found.add(selector)
                elif loaded in self.memo:
                    found |= self.memo[loaded]
        for member in members:
            self.memo[member] = found
        self._open.difference_update(members)

    def chain(self, module: str, selector: tuple[str, str]) -> tuple[str, list[str]]:
        """The shortest route from ``module`` to a forbidden module of ``selector``: (that module, the loads, it last).

        Every hop is a module the previous one loads at import time, and the
        route exists because ``selector in self.through(module)``. The search
        visits each module once and goes only through modules that reach the
        selector, so it ends on a forbidden module, an import cycle whatever.
        """

        previous, queue = {module: None}, deque([module])
        while queue:
            current = queue.popleft()
            for loaded, _only, _literal in eager_loads(self.audit, self.rule,current):
                if loaded in previous or not (self.forbidden(loaded) == selector or selector in self.through(loaded)):
                    continue
                previous[loaded] = current
                if self.forbidden(loaded) == selector:
                    route = [loaded]
                    while previous[route[-1]] is not None:
                        route.append(previous[route[-1]])
                    return loaded, route[-2::-1]
                queue.append(loaded)
        return module, []


def origin_hits(audit, reach: Reach, origin: str) -> list[dict]:
    """The violations of one source module: its literal imports, then its import-time closure.

    An import that names the forbidden module itself is literal (`via` empty).
    A symbol taken from a face loads the module providing it at import time: that
    is a closure hit whose first hop is the provider, as in `Audit.intra_walk`.
    Where several routes lead to one selector, the shortest is the witness.
    """

    rule = reach.rule
    own = rules.logical_owner(origin) if rule.allow_own_module else None
    literal: dict[str, str] = {}
    selected: dict[str, tuple[str, list[str]]] = {}
    routes: dict[str, list[tuple[str, list[str]]]] = {}
    starts = []
    for target, symbol, typed, eager, _node in audit.links.get(origin, []):
        match = reach.forbidden(target)
        if match is not None and match[1] != own:
            literal.setdefault(match[0], target)
        if typed:
            continue
        for loaded, _parent_only, direct in m_loads(audit, rule, target, symbol):
            starts.append(loaded)
            match = reach.forbidden(loaded)
            if match is not None and match[1] != own:
                if eager and direct:
                    literal.setdefault(match[0], loaded)
                elif not direct:
                    chain = audit.provider_witness(target, symbol, loaded, stop_at=audit.core_faces.__contains__)
                    previous = selected.get(match[0])
                    if previous is None or len(chain) < len(previous[1]):
                        selected[match[0]] = loaded, chain
                else:
                    routes.setdefault(match[0], []).append((loaded, [loaded]))
    for parent in reversed(audit.ancestors(origin)):
        if (parent not in audit.sources or parent in audit.empty_initializers or
                m_boundary(audit, rule, parent) or is_source(rule, parent)):
            continue
        match = reach.forbidden(parent)
        if match is not None and match[1] != own:
            routes.setdefault(match[0], []).append((parent, [parent]))
        starts.append(parent)
    for start in starts:
        for match in sorted(reach.through(start)):
            selector, owner = match
            if owner != own and selector not in literal:
                target, hops = reach.chain(start, match)
                routes.setdefault(selector, []).append((target, [start, *hops]))
    witnesses = {selector: min(candidates, key=lambda candidate: len(candidate[1]))
                 for selector, candidates in routes.items()}
    witnesses.update(selected)
    witnesses.update({selector: (target, []) for selector, target in literal.items()})
    return [
        {"rule": rule.rule_id, "from": origin, "forbidden": selector, "target": target, "via": chain}
        for selector, (target, chain) in sorted(witnesses.items())
    ]


def walk(audit, rule: rules.MRule | None = None) -> list[dict]:
    """Every M violation of the graph ``audit`` built, for one rule or for all of them."""

    selected = (rule,) if rule is not None else rules.M_RULES
    out: list[dict] = []
    for row in selected:
        reach = Reach(audit, row)
        for origin in sorted(audit.sources):
            if is_source(row, origin):
                out.extend(origin_hits(audit, reach, origin))
    return out


def unmapped(audit) -> list[dict]:
    """Product modules the ownership table names neither as owned, pending nor a face."""

    out = []
    for module in sorted(audit.sources):
        source = audit.sources[module]
        if source.data_area or module.split(".")[0] != "mobe":
            continue
        if rules.classify(module)[0] == "unmapped":
            out.append({"kind": UNMAPPED, **audit.location(source, None), "module": module})
    return out


def core_edge(audit, source, node, edge: dict) -> bool:
    """Judge edges touching the new tree; legacy-to-legacy imports keep the five-domain rule."""

    target, symbol = edge["to"], edge["symbol"]
    roots = (rules.NEW_TREE_ROOT, *rules.CLIENT_ROOTS)
    if not any(rules.under(source.module, root) or rules.under(target, root) for root in roots):
        return False
    target_kind, target_owner = rules.classify(target)
    if source.domain == "kernel" and source.module != "mobe" and (
        target_owner is None or target_owner.circle != "engine"
    ) and any(rules.under(target, root) for root in roots):
        audit.edge_boundary_error("reverse-domain", source, node, edge,
                                  sourceDomain="kernel", targetDomain=target.split(".")[1])
    own = rules.logical_owner(source.module)
    if own is not None and own == rules.logical_owner(target):
        return True
    if source.module in audit.core_faces and source.module.removesuffix(".interface") == target.removesuffix(".interface"):
        return True
    if target_kind == "unmapped":
        audit.error("unmapped-internal-module", source, node, target=target)
    elif target in audit.core_faces or target in audit.public_faces:
        if symbol is not None and symbol not in audit.face(target)["names"]:
            audit.error("unlisted-public-symbol", source, node, target=target, symbol=symbol)
    elif not version_metadata(audit, target, symbol):
        audit.edge_boundary_error("public-face-bypass", source, node, edge)
    return True


def is_new_face(module: str) -> bool:
    """A public face of the new tree: the module of a circle, of a sub-module, or an ``interface`` module.

    The gate resolves such a module with the same ``Audit.face`` rules as an old
    five-domain face (``interface.py`` defines ``__all__``, the package entry
    forwards it), so every face check and the provider resolution of a symbol
    taken from the face apply to the new tree unchanged. The resolved new faces
    are kept in ``audit.core_faces`` apart from ``audit.faces``: the
    ``publicFaces`` field of the report stays the list of the old faces.
    """

    return module.split(".")[:2] == ["mobe", "core"] and rules.classify(module)[0] == "face"


def ledger_path(root: Path) -> Path:
    return Path(root) / LEDGER_RELATIVE_PATH


def ledger_diff(root: Path, report: dict, base_ref: str | None, sync_targets: bool, audit_tree) -> list[dict]:
    """Match live findings to the candidate ledger and enforce the exact event-base ceiling."""

    report.update(mBaselineEntries=0, mDiagnostics=[], mBaselineCeiling=None, baseline=None)
    path = ledger_path(root)
    if not path.exists() and not path.is_symlink() and not path.parent.is_dir() and base_ref is None and not sync_targets:
        return compare(report["mViolations"], {}, None)
    try:
        ledger = read_ledger(path)
        seed = False
        base = None
        if base_ref is not None:
            base = read_git_ledger(root, base_ref)
            seed = base is None
            if seed:
                base = read_initial_seed(root, audit_tree)
                for entry in ledger.values():
                    if entry["reason"] != seed_reason(entry["source"], entry["forbidden"]):
                        raise ValueError(f"first-seed authorization missing for {entry['source']} -> {entry['forbidden']}")
            report["mBaselineCeiling"] = {"base": base_ref, **({"seedCommit": SEED_COMMIT} if seed else {})}
    except (OSError, ValueError, tarfile.TarError) as error:
        report["violations"].insert(0, {"kind": INVALID_LEDGER, "detail": str(error)})
        return []
    hits = baseline_hits(report)
    report["violations"] = [row for row in report["violations"] if row["kind"] not in EDGE_RULES]
    report["baselineEdgeViolations"] = [row for row in hits if row.get("kind") in EDGE_RULES]
    diagnostics = target_drift(report["mViolations"], ledger)
    violations = compare(hits, ledger, base, seed=seed)
    counts = ledger_counts(ledger)
    previous = ledger_counts(base or {})
    report["baseline"] = {
        "mode": "seed" if seed else "ratchet" if base is not None else "consistency",
        "entries": len(ledger), "occurrences": by_rule(counts),
        "removed": by_rule(previous - counts), "growth": by_rule(counts - previous) if base is not None else {},
    }
    report.update(mBaselineEntries=sum(key[0] not in EDGE_RULES for key in ledger), mDiagnostics=diagnostics)
    if sync_targets and diagnostics and not (violations or report["violations"] or report["unknownDynamicCalls"]):
        for drift in diagnostics:
            ledger[identity(drift)].update(target=drift["target"], witness=drift["via"])
        try:
            with tempfile.TemporaryDirectory(dir=path.parent) as directory:
                candidate = Path(directory) / path.name
                candidate.write_text(render_ledger(list(ledger.values())), encoding="utf-8")
                candidate.chmod(path.stat().st_mode)
                candidate.replace(path)
        except OSError as error:
            violations.append({"kind": INVALID_LEDGER, "detail": f"cannot sync {path}: {error}"})
    return violations


SCAFFOLD = {"src/mobe/__init__.py": ""} | {
    f"src/mobe/{domain}/{name}": text
    for domain in ("kernel", "identity", "daemon", "biz", "shell")
    for name, text in (("__init__.py", f"from mobe.{domain}.interface import __all__ as __all__\n"), ("interface.py", "__all__ = []\n"))}
"""The files a synthetic tree needs for the five-domain gate to stay silent: the package root
and, per old domain, the entry forwarding ``__all__`` and an empty public face."""

def judge(scan, files: dict, rule_id: str | None = None, pending: tuple = ()) -> dict:
    """Run ``scan`` on a synthetic tree and sort its report: ``{"hits", "others", "red"}`` (see ``split``).

    ``scan(root)`` is the gate's own report function, passed in because this
    module must not import the gate. ``files`` maps a repository-relative path
    to text and is written over ``SCAFFOLD``. ``pending`` adds ``rules.Pending``
    rows for modules the tree invents, for the duration of the call only.
    ``rule_id`` keeps the M hits of one rule in ``hits``.
    """

    with tempfile.TemporaryDirectory(prefix="mobe-m-boundary-") as directory:
        root = Path(directory)
        for relative, text in {**SCAFFOLD, **files}.items():
            path = root / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        saved, rules.PENDING = rules.PENDING, rules.PENDING + tuple(pending)
        try:
            return split(scan(root), rule_id)
        finally:
            rules.PENDING = saved


def split(report: dict, rule_id: str | None = None) -> dict:
    """Sort a report into ``{"hits", "others", "red"}``: the M hits (of one rule with ``rule_id``), every other
    violation, and whether the report is red at all."""

    hits = [hit for hit in report["mViolations"] if rule_id is None or hit["rule"] == rule_id]
    return {"hits": hits, "others": [row for row in report["violations"] if row["kind"] != NEW_VIOLATION],
            "red": bool(report["violations"])}


LEDGER_KINDS = (NEW_VIOLATION, TARGET_DRIFT, STALE_ENTRY, LEDGER_GROWTH, "seed-missing", *EDGE_RULES)


def describe(violation: dict) -> str | None:
    """One readable line for a ledger violation (new hit, stale entry, growth, unreadable ledger); None for any other kind.

    A new violation and a growth entry carry a location (``path``/``line``); a stale entry does not, it
    reports ``-:0``.
    """

    kind = violation["kind"]
    if kind == INVALID_LEDGER:
        return f"{INVALID_LEDGER}: {violation.get('detail')}"
    if kind not in LEDGER_KINDS:
        return None
    detail = ""
    if kind == TARGET_DRIFT:
        detail = f"; baseline target {violation['previousTarget']}, actual target {violation['target']}"
    if "rule" not in violation:
        return f"{kind}: {violation['path']}:{violation['line']} imports {violation['target']}"
    count = f" ×{violation['count']}" if "count" in violation else ""
    return (f"{violation['rule']}: {kind} {violation['source']} -> {violation['forbidden']}{count} "
            f"({violation.get('path', '-')}:{violation.get('line', 0)}){detail}")


def identity(violation: dict) -> tuple[str, str, str]:
    return violation["rule"], violation["from"], violation["forbidden"]


def target_drift(hits: list[dict], ledger: dict) -> list[dict]:
    """Report a different selected target for an existing identity."""

    diagnostics = []
    for hit in hits:
        entry = ledger.get(identity(hit))
        if entry and hit["target"] != entry["target"]:
            diagnostics.append({"kind": TARGET_DRIFT, **hit, "source": entry["source"], "previousTarget": entry["target"]})
    return sorted(diagnostics, key=identity)


def baseline_hits(report: dict, moves: dict[str, str] | None = None) -> list[dict]:
    """Keep literal import selectors and their multiplicity separate from diagnostic locations."""

    moves = moves or {}
    hits = [{**row, "from": moves.get(row["from"], row["from"])} for row in report["mViolations"]]
    for row in report["violations"]:
        if row["kind"] not in EDGE_RULES:
            continue
        target = moves.get(row["target"], row["target"])
        symbol = f":{row['symbol']}" if row["symbol"] else ""
        export = f":{row['export']}" if row["export"] else ""
        selector = f"{target}{symbol} [{row['importKind']}{export}]"
        hits.append({**row, "rule": row["kind"], "from": moves.get(row["from"], row["from"]),
                     "forbidden": selector, "via": []})
    return hits


def ledger_counts(ledger: dict) -> Counter:
    return Counter({key: row.get("count", 1) for key, row in ledger.items()})


def by_rule(counts: Counter) -> dict[str, int]:
    grouped = Counter()
    for (rule, _, _), count in counts.items():
        grouped[rule] += count
    return dict(sorted(grouped.items()))


def compare(hits: list[dict], ledger: dict, base: dict | None, *, seed: bool = False) -> list[dict]:
    """Find new, stale and growing occurrences. First seed also requires every authorized occurrence."""

    current = Counter(map(identity, hits))
    counts = ledger_counts(ledger)
    out = []
    seen = Counter()
    for hit in hits:
        key = identity(hit)
        seen[key] += 1
        if seen[key] > counts[key]:
            out.append({"kind": NEW_VIOLATION, **hit, "source": key[1]})
    out.extend({**ledger[key], "kind": STALE_ENTRY, "count": count}
               for key, count in sorted((counts - current).items()))
    if base is not None:
        previous = ledger_counts(base)
        out.extend({**ledger[key], "kind": LEDGER_GROWTH, "count": count}
                   for key, count in sorted((counts - previous).items()))
        if seed:
            out.extend({**base[key], "kind": "seed-missing", "count": count}
                       for key, count in sorted((previous - counts).items()))
    return out


def parse_ledger(document, where: str) -> dict[tuple[str, str, str], dict]:
    """``{(rule, source, forbidden): entry}``; a malformed ledger raises ValueError."""

    if not isinstance(document, dict) or document.get("version") != LEDGER_VERSION:
        raise ValueError(f"{where}: ledger version must be {LEDGER_VERSION}")
    raw_entries = document.get("entries")
    if not isinstance(raw_entries, list):
        raise ValueError(f"{where}: entries must be a JSON array")
    entries: dict[tuple[str, str, str], dict] = {}
    known = {rule.rule_id: rule for rule in rules.M_RULES}
    for index, raw in enumerate(raw_entries):
        place = f"{where}: entry #{index}"
        if not isinstance(raw, dict) or not LEDGER_FIELDS <= raw.keys():
            raise ValueError(f"{place}: missing required ledger fields")
        if not all(isinstance(raw[name], str) and raw[name] for name in ("rule", "source", "forbidden", "target", "reason")):
            raise ValueError(f"{place}: rule, source, forbidden, target and reason must be non-empty strings")
        edge = raw["rule"] in EDGE_RULES
        fields = LEDGER_FIELDS | {"count"} if edge else LEDGER_FIELDS
        if raw.keys() != fields:
            raise ValueError(f"{place}: fields must be exactly {sorted(fields)}")
        if edge:
            if type(raw["count"]) is not int or raw["count"] <= 0:
                raise ValueError(f"{place}: count must be a positive integer")
            module = r"mobe(?:\.[^\W\d]\w*)*"
            imports = "import|from|lazy-provider|dynamic|dynamic-fromlist|dynamic-source-path"
            if not re.fullmatch(rf"{module}(?::\w+)? \[(?:{imports})(?::\w+)?\]", raw["forbidden"]):
                raise ValueError(f"{place}: invalid literal import selector {raw['forbidden']!r}")
        elif raw["rule"] not in known:
            raise ValueError(f"{place}: unknown rule {raw['rule']!r}")
        elif raw["forbidden"] not in known[raw["rule"]].forbidden:
            raise ValueError(f"{place}: {raw['forbidden']!r} is not a forbidden selector of {raw['rule']}")
        if not isinstance(raw["witness"], list) or not all(isinstance(item, str) and item for item in raw["witness"]):
            raise ValueError(f"{place}: witness must be a list of module names")
        key = raw["rule"], raw["source"], raw["forbidden"]
        if key in entries:
            raise ValueError(f"{place}: duplicate entry {key}")
        entries[key] = raw
    return entries


def read_ledger(path: Path) -> dict[tuple[str, str, str], dict]:
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"expected a regular ledger file at {path}")
    return parse_ledger(json.loads(path.read_text(encoding="utf-8")), str(path))


def git_output(root: Path, *args: str) -> str:
    result = subprocess.run(["git", "--no-replace-objects", "-C", str(root), *args],
                            capture_output=True, text=True, check=False)
    if result.returncode != 0:
        raise ValueError(f"git {' '.join(args)} failed: {result.stderr.strip()}")
    return result.stdout


def read_git_ledger(root: Path, ref: str) -> dict[tuple[str, str, str], dict] | None:
    """Read the exact base ledger. Only the published rollout base can lack one."""

    if not re.fullmatch(r"[0-9a-f]{40}", ref) or ref == "0" * 40:
        raise ValueError("module boundary base must be a full nonzero Git commit SHA")
    if git_output(root, "cat-file", "-t", ref).strip() != "commit":
        raise ValueError(f"module boundary base {ref} is not a Git commit")
    entry = git_output(root, "ls-tree", ref, "--", LEDGER_RELATIVE_PATH)
    if not entry and ref == SEED_BASE:
        return None
    if not entry.startswith(("100644 blob ", "100755 blob ")):
        raise ValueError(f"expected a regular ledger file at {ref}:{LEDGER_RELATIVE_PATH}")
    return parse_ledger(json.loads(git_output(root, "show", f"{ref}:{LEDGER_RELATIVE_PATH}")), f"{ref}:{LEDGER_RELATIVE_PATH}")


def read_initial_seed(root: Path, audit_tree) -> dict[tuple[str, str, str], dict]:
    """Build the seed ceiling from the published #163 product tree using the live scanner."""

    archive = subprocess.run(["git", "--no-replace-objects", "-C", str(root), "archive", "--format=tar",
                              SEED_COMMIT, "src/mobe"], capture_output=True, check=False)
    if archive.returncode:
        raise ValueError(f"cannot archive first-seed commit {SEED_COMMIT}: {archive.stderr.decode(errors='replace').strip()}")
    with tempfile.TemporaryDirectory(prefix="mobe-boundary-seed-") as directory:
        with tarfile.open(fileobj=io.BytesIO(archive.stdout), mode="r:") as tar:
            tar.extractall(directory, filter="data")
        report = audit_tree(Path(directory))
    if (not report["filesCovered"] or report["unknownDynamicCalls"] or
            any(row["kind"] not in EDGE_RULES for row in report["violations"])):
        raise ValueError(f"first-seed scan at {SEED_COMMIT} contains unsupported findings or is empty")
    return {(row["rule"], row["source"], row["forbidden"]): row
            for row in seed_entries(report, seed_moves(root))}


def seed_moves(root: Path) -> dict[str, str]:
    """Project the #167 app moves between the two published commits, once at first seed."""

    fields = git_output(root, "diff", "--no-ext-diff", "--no-textconv", "--find-renames=90%", "-l0",
                        "--diff-filter=R", "--name-status", "-z", SEED_COMMIT, SEED_BASE,
                        "--", "src/mobe/core/app").split("\0")[:-1]
    moves = {}
    for old, new in zip(fields[1::3], fields[2::3], strict=True):
        if old.endswith(".py") and new.endswith(".py"):
            old_module, new_module = (path.removeprefix("src/").removesuffix(".py").replace("/", ".")
                                      for path in (old, new))
            moves[old_module] = new_module
    return moves


def seed_reason(source: str, forbidden: str) -> str:
    return f"{SEED_REASON} | source={source} | selector={forbidden}"


def seed_entries(report: dict, moves: dict[str, str] | None = None) -> list[dict]:
    hits = baseline_hits(report, moves)
    counts = Counter(map(identity, hits))
    entries = {}
    for hit in hits:
        rule, source, selector = key = identity(hit)
        entry = {"rule": rule, "source": source, "forbidden": selector, "target": hit["target"],
                 "witness": hit["via"], "reason": seed_reason(source, selector)}
        if rule in EDGE_RULES:
            entry["count"] = counts[key]
        entries.setdefault(key, entry)
    return list(entries.values())


def ledger_entries(hits: list[dict], reason_for) -> list[dict]:
    """Ledger entries for ``hits``; ``reason_for(rule_id, forbidden)`` must return a non-empty reason."""

    entries = []
    for hit in sorted(hits, key=lambda hit: (hit["rule"], hit["from"], hit["forbidden"])):
        reason = reason_for(hit["rule"], hit["forbidden"])
        if not reason:
            raise ValueError(f"no reason for {hit['rule']} {hit['from']} -> {hit['forbidden']}")
        entries.append({"rule": hit["rule"], "source": hit["from"], "forbidden": hit["forbidden"],
                        "target": hit["target"], "witness": hit["via"], "reason": reason})
    return entries


def render_ledger(entries: list[dict]) -> str:
    """The ledger text with one entry per line, so a diff shows exactly which identity changed."""

    ordered = sorted(entries, key=lambda entry: (entry["source"], entry["rule"], entry["forbidden"]))
    lines = ["{", f'  "version": {LEDGER_VERSION},', f'  "policy": {json.dumps(LEDGER_POLICY)},', '  "entries": [']
    lines += ["    " + json.dumps(entry, separators=(",", ":"), ensure_ascii=False) + ("," if index + 1 < len(ordered) else "")
              for index, entry in enumerate(ordered)]
    lines += ["  ]", "}"]
    return "\n".join(lines) + "\n"
