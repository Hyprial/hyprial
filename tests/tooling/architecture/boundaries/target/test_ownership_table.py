"""The ownership table maps every section 6 row that names ONE place, medium confidence included.

The decision record of ``module_boundaries_rules.py`` states the rule: a row is mapped when its target
is one named place, also when the design marks it "medium"; it is PENDING only when the row is
one-to-many, says "to be confirmed", or the module is not in section 6 at all. The first version of the
table left eleven single-place rows pending. The Org Cell subtree stays pending on purpose: its tree
holds both the Org Cell documents and the cell actor that hosts them, and the design fixes that boundary
at step 5 (OrgFS split).
"""
from __future__ import annotations

import pytest

from .test_pending_face_bypass import GATE

rules = GATE.rules
IDENTITY = "mobe.identity.impl"
DAEMON = "mobe.daemon.impl"

SINGLE_PLACE = [
    (f"{IDENTITY}.users", "domain", "cells"),
    (f"{IDENTITY}.users.device.store", "domain", "cells"),
    (f"{IDENTITY}.device", "domain", "cells"),
    (f"{IDENTITY}.user_key", "domain", "cells"),
    (f"{IDENTITY}.onboarding", "domain", "cells"),
    (f"{IDENTITY}.org_directory", "domain", "cells"),
    (f"{IDENTITY}.org_membership", "domain", "cells"),
    (f"{IDENTITY}.authorization", "domain", "cells"),
    (f"{IDENTITY}.adapter_contracts", "domain", "cells"),
    (f"{DAEMON}.agent_templates", "domain", "cells"),
    (f"{DAEMON}.user_agent", "domain", "cells"),
    (f"{DAEMON}.session_actor", "runtime", "harness"),
    (f"{DAEMON}.session_actor.lifecycle", "runtime", "harness"),
    (f"{DAEMON}.facade", "edge", "api"),
]

STAYS_PENDING = [
    f"{DAEMON}.org",
    f"{DAEMON}.org.cell_actor.actor",
    f"{DAEMON}.onboarding",
    f"{DAEMON}.user_key",
    f"{DAEMON}.orgfs",
]


@pytest.mark.parametrize(("module", "circle", "submodule"), SINGLE_PLACE)
def test_a_single_place_row_is_owned(module, circle, submodule):
    kind, owner = rules.classify(module)
    assert kind == "owned"
    assert (owner.circle, owner.submodule) == (circle, submodule)


@pytest.mark.parametrize("module", STAYS_PENDING)
def test_an_undecided_subtree_stays_pending(module):
    assert rules.classify(module)[0] == "pending"


def test_a_pending_reason_names_a_row_of_its_own_domain():
    """``daemon.impl.onboarding`` and ``daemon.impl.user_key`` are daemon modules; identity 6.2 is not their row."""

    for name in ("onboarding", "user_key"):
        row = rules.pending_of(f"{DAEMON}.{name}")
        assert row is not None, name
        assert "6.2" not in row.source, (name, row.source)


def test_the_undecided_subtree_reason_says_why():
    row = rules.pending_of(f"{DAEMON}.org")
    assert row is not None and "step 5" in row.source


def test_a_new_terminal_implementation_inherits_harness_ownership():
    for module in ("mobe.core.runtime.harness.terminal", "mobe.core.runtime.harness.terminal.session"):
        kind, owner = rules.classify(module)
        assert kind == "owned"
        assert owner.path == "runtime.harness"
        assert not GATE.mrules.is_new_face(module)
    report = GATE.judge({
        "src/mobe/core/runtime/harness/terminal/__init__.py": "from .session import Session\n",
        "src/mobe/core/runtime/harness/terminal/session.py": "class Session: pass\n",
    })
    assert not report["red"], report


@pytest.mark.parametrize("module", ["core.unknown.thing", "core.runtime.unknown.thing"])
def test_an_unknown_circle_or_submodule_is_red(module):
    path = f"src/mobe/{module.replace('.', '/')}.py"
    report = GATE.judge({path: "VALUE = 1\n"})
    assert any(row["kind"] == "unmapped-product-file" and row["path"] == path for row in report["others"])
