"""The scripted answers are the daemon's published shapes; the literals are the daemon's constants.

Decision: daemon-first-z5-cli-contract-20261119.  ``cli/commands/login/first_login.py``
imports nothing from the daemon, kernel or identity domains (a new CLI backend
import is refused by the import ratchet), so the strings it compares with are
pinned here against the declared schemas and the daemon's identity flow.
"""

from __future__ import annotations

import ast
import inspect
import textwrap
from importlib.util import resolve_name
from pathlib import Path

import mobe
from jsonschema import Draft202012Validator

from mobe.cli.commands.common import support as cli_support
from mobe.cli.commands.login import first_login
from mobe.core.app.onboarding.lifecycle.identity import classify_auth_failure
from mobe.core.app.onboarding.runtime import BootstrapRuntime
from mobe.core.edge.api.request_catalog.onboarding import schemas
from mobe.identity import IdentityPublicState
from mobe.kernel import ipc_errors

from .support import DEVICE_NOT_READY, DEVICE_READY, answer, begin_result

SRC = Path(mobe.__file__).resolve().parent
LOGIN = SRC / "cli/commands/login"
BACKEND_DOMAINS = {"mobe.biz", "mobe.core", "mobe.daemon", "mobe.identity", "mobe.kernel"}


def test_the_scripted_answers_validate_against_the_declared_schemas():
    Draft202012Validator(schemas.LOGIN_BEGIN_RESULT).validate(begin_result())
    for scripted in (
        answer(),
        answer(device=DEVICE_NOT_READY),
        answer(state="denied", stage="stopped", device=None, owner=None),
        answer(stage="stopped", failure={"code": "DAEMON_ERROR", "message": "stopped"}),
    ):
        Draft202012Validator(schemas.AUTH_GET_RESULT).validate(scripted)
    assert DEVICE_READY["retry"] is None and DEVICE_NOT_READY["retry"] == schemas.COMPLETION_RETRY


def test_the_published_wait_and_begin_parameters_exist_in_the_daemon_schemas():
    properties = schemas.LOGIN_BEGIN_PARAMS["properties"]
    assert properties["until"]["enum"] == ["authenticated", "serving"]
    wait = schemas.AUTH_GET_PARAMS["properties"]["waitSeconds"]
    assert wait["maximum"] == first_login.WAIT_SECONDS == 900
    assert first_login.REQUEST_SECONDS > first_login.WAIT_SECONDS


def test_the_states_stages_and_cancel_reason_are_the_daemons():
    assert set(first_login._FAILED_STATES) <= set(schemas.AUTH_STATES)
    assert set(first_login._TERMINAL_STAGES) <= set(schemas.COMPLETION_STAGES)
    assert "identity-committed" in schemas.CANCEL_REASONS
    assert first_login.SUBMIT_OUTCOME_UNKNOWN == ipc_errors.SUBMIT_OUTCOME_UNKNOWN


def test_the_refusal_codes_are_the_ones_the_identity_flow_raises():
    poll = ast.parse(textwrap.dedent(inspect.getsource(BootstrapRuntime.poll_authentication)))
    assert any(
        isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
        and node.func.id == "classify_auth_failure"
        for node in ast.walk(poll)
    )
    cancel = ast.parse(textwrap.dedent(inspect.getsource(BootstrapRuntime.cancel_authentication)))
    assert any(
        isinstance(node, ast.If) and ast.unparse(node.test) == "state.state == 'cancelled'"
        for node in ast.walk(cancel)
    )
    expected = {
        "denied": "ACCESS_DENIED",
        "expired": "DEVICE_CODE_EXPIRED",
        "cancelled": "CANCELLED",
    }
    assert {state: code for state, (code, _) in first_login._FAILED_STATES.items()} == expected
    for state, code in expected.items():
        if state != "cancelled":
            public_state = IdentityPublicState("synthetic-login", "failed", error_code=code)
            assert classify_auth_failure(public_state) == (state, None)
        failure = first_login._failure(cli_support, state, {"stage": "stopped"})
        assert failure.code == code
    unmapped = IdentityPublicState("synthetic-login", "failed", error_code="SYNTHETIC_UNKNOWN")
    assert classify_auth_failure(unmapped) == ("unknown", None)
    assert first_login._failure(cli_support, "unknown", {"stage": "stopped"}).code == (
        ipc_errors.SUBMIT_OUTCOME_UNKNOWN
    )


def test_the_module_imports_no_backend_domain():
    for filename, entry in (
        ("first_login.py", "run_first_login"),
        ("relogin.py", "run_serving_relogin"),
    ):
        path = LOGIN / filename
        tree = ast.parse(path.read_text(encoding="utf-8"))
        functions = {node.name: node for node in tree.body if isinstance(node, ast.FunctionDef)}
        assert entry in functions
        browser_import = None
        if filename == "first_login.py" and "_open" in functions:
            existing = ast.parse("from mobe.core.app.login import flow as login_flow").body[0]
            browser_import = next(
                (node for node in functions["_open"].body if ast.dump(node) == ast.dump(existing)),
                None,
            )
        imports = set()
        for node in ast.walk(tree):
            if node is browser_import:
                continue
            if isinstance(node, ast.Import):
                imports.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                base = resolve_name(
                    "." * node.level + (node.module or ""), "mobe.cli.commands.login"
                )
                imports.update(f"{base}.{alias.name}" for alias in node.names)
        forbidden = {
            name for name in imports
            if any(name == domain or name.startswith(f"{domain}.") for domain in BACKEND_DOMAINS)
        }
        assert not forbidden, (path, sorted(forbidden))
