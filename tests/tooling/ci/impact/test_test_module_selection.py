"""Test module selection stays precise without ignoring possible consumers."""

import pytest

from tests.tooling.pytest.test_pytest_impact import GUARDS, _impact, event, merge_fixture


CHANGED = "tests/daemon/org_membership/storage/test_owner_store.py"
SEAMS = "tests/daemon/org_membership/structure/test_seams.py"
OTHER = "tests/daemon/org_membership/storage/test_unrelated.py"
BODY = "def test_case(): assert True\n"


def selected(tmp_path, changes, base_files):
    root, _base, head = merge_fixture(tmp_path, changes, {OTHER: BODY, **base_files})
    decision = _impact().plan(root, event(head), "pull_request")
    assert (decision['mode'], decision['kind']) == ("selected", "selected"), decision
    assert set(GUARDS) <= set(decision["tests"])
    return set(decision["tests"]) - set(GUARDS)


def test_ordinary_tests_stay_focused_around_an_unrelated_runtime_import(tmp_path):
    base = {
        "tests/biz/routines/test_product.py": (
            "import importlib\nMODULE = 'mobe.core'\nimportlib.import_module(MODULE)\n" + BODY
        ),
    }
    assert selected(tmp_path, {CHANGED: BODY, SEAMS: BODY}, base) == {CHANGED, SEAMS}


def test_tests_in_new_domains_are_not_subject_to_the_helper_domain_list(tmp_path):
    changed = "tests/core/test_entrypoint.py"
    assert selected(tmp_path, {changed: BODY}, {}) == {changed}


def test_cross_domain_consumers_not_the_whole_domain_are_selected(tmp_path):
    adapter = "tests/shell/adapter.py"
    consumer = "tests/integration/test_consumer.py"
    base = {
        OTHER: BODY,
        adapter: "from tests.daemon.org_membership.storage.test_owner_store import VALUE\n",
        consumer: "from tests.shell.adapter import VALUE\n" + BODY,
    }
    assert selected(tmp_path, {CHANGED: "VALUE = 2\n" + BODY}, base) == {CHANGED, consumer}


def test_bare_helper_import_tracks_transitive_consumer(tmp_path):
    adapter = "tests/shell/adapter.py"
    consumer = "tests/integration/test_consumer.py"
    base = {
        adapter: "from tests.daemon.org_membership.storage.test_owner_store import VALUE\n",
        consumer: "import adapter\n" + BODY,
    }
    assert selected(tmp_path, {CHANGED: "VALUE = 2\n" + BODY}, base) == {CHANGED, consumer}


@pytest.mark.parametrize("dynamic_source", ["test_loader.py", "conftest.py"])
def test_unresolved_dynamic_consumers_are_not_assumed_unrelated(tmp_path, dynamic_source):
    parent = "tests/integration/dispatch"
    path = f"{parent}/{dynamic_source}"
    consumer = f"{parent}/test_consumer.py"
    base = {
        path: "import importlib\nimport os\nimportlib.import_module(os.getenv('TARGET'))\n" + BODY,
        consumer: BODY,
        "tests/integration/other/test_unrelated.py": BODY,
    }
    assert selected(tmp_path, {CHANGED: BODY}, base) == {
        CHANGED,
        path if dynamic_source == "test_loader.py" else consumer,
    }


def test_shadowed_dynamic_module_name_is_opaque(tmp_path):
    caller = "tests/integration/test_shadow.py"
    source = (
        "import importlib\nMODULE = 'mobe.core'\n"
        "def load(MODULE):\n    return importlib.import_module(MODULE)\n" + BODY
    )
    assert selected(tmp_path, {CHANGED: BODY}, {caller: source}) == {CHANGED, caller}


def test_opaque_changed_helper_still_fails_closed(tmp_path):
    helper = "tests/daemon/org_membership/loader.py"
    root, _base, head = merge_fixture(
        tmp_path,
        {helper: "import importlib\nimportlib.import_module(target)\n"},
        {helper: "VALUE = 0\n"},
    )
    assert _impact().plan(root, event(head), "pull_request")["mode"] == "full"
