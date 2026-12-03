"""A8: the Daemon Request contract names no concrete harness or model vendor.

Decision record (architecture boundaries 2026-12-03, section 4 A8; owner
approved 2026-12-03)
- The public API does not leak a Rust ABI, Engine, mailbox, thread or
  third-party type, and does not expose Harness/Provider implementation
  detail: native directory and file paths, launch environments, credential
  locations, and error codes named after a concrete Harness or Provider.  A
  harness-related failure is expressed as a neutral code plus a ``harness``
  field.
- The scan has no baseline and no exemption list.  A violation is removed from
  the contract or brought here as a recorded decision; it is never waived.
- The unit of the scan is ``contract/daemon-request/openapi.json`` only.  That
  file is the deterministic export of the method registry, so a finding here
  is a finding about the live surface.  Source, GUI and CLI are out of scope:
  they are clients or adapters of this contract, never its definition.
- Both halves of the document are walked.  ``x-hyprial-methods`` is the full
  declaration catalog; ``paths`` is the HTTP projection.  They are produced
  from one registry, and a rule that holds for one and not the other is a
  defect in the projection.  Both halves go through the same two helpers, so
  neither branch can carry a rule the other lacks.
- Three rules, each a kind of leak named in the ruling:
  ``vendor-named-error-code`` -- the code itself names a Harness or a model
  vendor.  ``credential-location-field`` -- a declared property that carries a
  native directory or file path, or a projection or session root.
  ``vendor-credential-example`` -- an example value that is a variable a
  concrete harness reads as its own authentication.  An example is
  documentation of the wire, so a harness auth variable there teaches the
  harness's credential layout just as a schema field would.
- The example rule is an explicit table of harness auth variables
  (``HARNESS_AUTH_EXAMPLES``), not a name pattern (owner decision D4,
  2026-12-03).  The table is a recorded decision, not something a scan of the
  adapters can derive, and the reason is the status of each NAME:
  ``DEEPSEEK_API_KEY`` is the spelling the product mandates for the grant a
  DeepSeek model route reads (``model_provider.py``, ``model_routes``): a
  user who wants DeepSeek must create the grant under that exact name, so the
  example shows real usage and is user data.  ``ANTHROPIC_API_KEY`` and the
  other three are the names a concrete harness accepts as its own login
  (``_EXPLICIT_AUTH_NAMES`` in ``harnesses/claude/runtime.py``; the agy
  adapter reads ``GEMINI_API_KEY``): no product rule makes an owner choose
  them, so an example using one is teaching the harness's credential layout.
  ``OPENAI_API_KEY`` and ``KIMI_API_KEY`` appear in no example and are not
  in the table.  A neutral fixture such as ``EXAMPLE_API_KEY`` is user data
  and stays legal.
- Two names from the ruling are deliberately NOT in the field set, because
  reading their producers showed they are the user's own data or another
  domain, not Harness/Provider detail:
  ``environmentNames`` is the list of environment variable names the owner
  chose for a secret grant (``agent secret grant --environment-name``); the
  harness neither sets nor reads these names, they only pass from the grant
  into the child environment.  ``env`` on ``service.connect`` is the
  service-connect guide (a connected service's variables with a ``{port}``
  placeholder), owned by ``daemon.service_connect``, not a harness launch
  environment.  A vendor-named VALUE inside them is still caught by the
  example rule.
- Vendor names and field names are data tuples so a new Harness or a newly
  classified field is one added row, not a new rule.
- ``PI`` and ``AGY`` are matched as whole words because two or three letters
  would otherwise match inside longer codes; the other names are matched as
  code-segment prefixes.
- Open string maps (``additionalProperties: {type: string}``) cannot be
  judged by name.  A map whose values are host paths would pass this gate, so
  each one is listed by ``open_string_maps`` and must be classified by its
  producer; that classification is a recorded decision, not a scanner result.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

SNAPSHOT = Path(__file__).resolve().parents[4] / "contract" / "daemon-request" / "openapi.json"

HARNESS_AND_VENDOR_NAMES: tuple[str, ...] = (
    "CLAUDE",
    "CODEX",
    "PI",
    "AGY",
    "MAGPIE",
    "ANTHROPIC",
    "OPENAI",
    "GEMINI",
    "KIMI",
    "DEEPSEEK",
    "GLM",
    "ZHIPU",
    "OPENROUTER",
    "OLLAMA",
    "MISTRAL",
    "GROQ",
    "QWEN",
    "MOONSHOT",
)

CREDENTIAL_LOCATION_FIELDS: frozenset[str] = frozenset(
    {
        "nativePath",
        "targetPath",
        "nativeRoot",
        "projectionRoot",
        "sessionRoot",
    }
)

HARNESS_AUTH_EXAMPLES: frozenset[str] = frozenset(
    {
        "ANTHROPIC_API_KEY",
        "ANTHROPIC_AUTH_TOKEN",
        "CLAUDE_CODE_OAUTH_TOKEN",
        "GEMINI_API_KEY",
    }
)


def _code_pattern(name: str) -> re.Pattern[str]:
    """``PI`` and ``AGY`` are whole words; longer names are code-segment prefixes."""

    if len(name) <= 3:
        return re.compile(rf"(?:.*_)?{name}(?:_.*)?$")
    return re.compile(rf"{name}_")


CODE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    (name, _code_pattern(name)) for name in HARNESS_AND_VENDOR_NAMES
)


def _walk_schema(node: Any, path: str, schemas: list[tuple[str, Any]]) -> None:
    """Collect every schema object with its path.

    Example payloads declared on a schema are values, not schemas, and are
    never appended here; a schema walk therefore never meets a leaf.
    """

    if not isinstance(node, dict):
        return
    schemas.append((path, node))
    properties = node.get("properties")
    if isinstance(properties, dict):
        for name, child in properties.items():
            _walk_schema(child, f"{path}.{name}", schemas)
    for key in ("items", "additionalProperties", "not", "if", "then", "else"):
        _walk_schema(node.get(key), f"{path}[]", schemas)
    for key in ("oneOf", "anyOf", "allOf"):
        for index, child in enumerate(node.get(key) or []):
            _walk_schema(child, f"{path}.{key}[{index}]", schemas)
    pattern_properties = node.get("patternProperties")
    if isinstance(pattern_properties, dict):
        for name, child in pattern_properties.items():
            _walk_schema(child, f"{path}.{name}", schemas)


def _walk_value(node: Any, path: str, out: list[tuple[str, Any]]) -> None:
    """Yield every leaf of an example payload with its full path."""

    if isinstance(node, dict):
        for key, value in node.items():
            _walk_value(value, f"{path}.{key}", out)
    elif isinstance(node, list):
        for index, child in enumerate(node):
            _walk_value(child, f"{path}[{index}]", out)
    else:
        out.append((path, node))


def _scan_schemas(node: Any, where: str, record: Any) -> None:
    """Declared property names and inline schema examples under ``node``."""

    schemas: list[tuple[str, Any]] = []
    _walk_schema(node, where, schemas)
    for path, schema in schemas:
        properties = schema.get("properties")
        if isinstance(properties, dict):
            for field in properties:
                if field in CREDENTIAL_LOCATION_FIELDS:
                    record("credential-location-field", f"{path}.{field}", field)
        for field in schema.get("required") or []:
            if field in CREDENTIAL_LOCATION_FIELDS:
                record("credential-location-field", f"{path}.required[{field}]", field)
        for index, example in enumerate(schema.get("examples") or []):
            _scan_examples(example, f"{path}.examples[{index}]", record)


def _scan_examples(node: Any, where: str, record: Any) -> None:
    """Example values that are a concrete harness's own authentication variable."""

    leaves: list[tuple[str, Any]] = []
    _walk_value(node, where, leaves)
    for path, value in leaves:
        if isinstance(value, str) and value in HARNESS_AUTH_EXAMPLES:
            record("vendor-credential-example", path, value)


def _scan_code(code: Any, where: str, record: Any) -> None:
    if not isinstance(code, str):
        return
    for vendor, pattern in CODE_PATTERNS:
        if pattern.match(code):
            record("vendor-named-error-code", where, f"{vendor} in {code}")


def _scan_media(content: Any, where: str, record: Any) -> None:
    """One HTTP media-type map: each block holds a schema and named examples."""

    if not isinstance(content, dict):
        return
    for media_type, block in content.items():
        if not isinstance(block, dict):
            continue
        stem = f"{where}.{media_type}"
        _scan_schemas(block.get("schema"), f"{stem}.schema", record)
        examples = block.get("examples")
        if isinstance(examples, dict):
            for example_name, example in examples.items():
                _scan_examples(
                    (example or {}).get("value") if isinstance(example, dict) else None,
                    f"{stem}.examples[{example_name}].value",
                    record,
                )


def scan(document: dict[str, Any]) -> list[dict[str, str]]:
    """Every violation, as ``kind`` + ``where`` + ``evidence``.

    ``where`` names the method and the JSON path inside it, so a red run is
    itself the work list for removing the finding.
    """

    found: list[dict[str, str]] = []
    seen: set[tuple[str, str, str]] = set()

    def record(kind: str, where: str, evidence: str) -> None:
        key = (kind, where, evidence)
        if key not in seen:
            seen.add(key)
            found.append({"kind": kind, "where": where, "evidence": evidence})

    for method in document.get("x-hyprial-methods") or []:
        name = method.get("name") or "?"
        _scan_schemas(method.get("paramsSchema"), f"{name}:paramsSchema", record)
        _scan_schemas(method.get("resultSchema"), f"{name}:resultSchema", record)
        for error in method.get("errors") or []:
            _scan_code(error.get("code"), f"{name}:errors[{error.get('code')}].code", record)
            _scan_schemas(
                error.get("dataSchema"), f"{name}:errors[{error.get('code')}].dataSchema", record
            )
        for case in method.get("x-hyprial-examples") or []:
            _scan_examples(case, f"{name}:x-hyprial-examples[{case.get('name')}]", record)

    for route, operations in (document.get("paths") or {}).items():
        for verb, operation in (operations or {}).items():
            if not isinstance(operation, dict):
                continue
            stem = f"paths{route}.{verb}"
            request = operation.get("requestBody")
            _scan_media(
                request.get("content") if isinstance(request, dict) else None,
                f"{stem}.requestBody.content",
                record,
            )
            for status, response in (operation.get("responses") or {}).items():
                _scan_media(
                    (response or {}).get("content"),
                    f"{stem}.responses.{status}.content",
                    record,
                )
    return found


def open_string_maps(document: dict[str, Any]) -> list[str]:
    """Declared open maps of strings: the scanner cannot judge their values."""

    maps: list[str] = []
    for method in document.get("x-hyprial-methods") or []:
        name = method.get("name") or "?"
        for section in ("paramsSchema", "resultSchema"):
            schemas: list[tuple[str, Any]] = []
            _walk_schema(method.get(section), section, schemas)
            for path, schema in schemas:
                extra = schema.get("additionalProperties")
                if (
                    isinstance(extra, dict)
                    and "properties" not in schema
                    and not {"oneOf", "anyOf", "allOf", "const", "enum"} & set(schema)
                    and extra.get("type") == "string"
                ):
                    maps.append(f"{name}:{path}")
    return maps


def _format(violations: list[dict[str, str]]) -> str:
    lines = [f"{v['kind']}  {v['where']}  ({v['evidence']})" for v in violations]
    return (
        "Daemon Request contract leaks Harness/Provider implementation detail "
        f"({len(violations)} findings, no baseline, no exemptions):\n"
        + "\n".join(f"  {line}" for line in lines)
    )


def test_daemon_request_surface_has_no_vendor_or_credential_leak() -> None:
    document = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    violations = scan(document)
    assert not violations, _format(violations)


def test_scan_covered_the_catalog_and_not_an_empty_document() -> None:
    """A scan over nothing passes vacuously; this is the positive control."""

    document = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    methods = document.get("x-hyprial-methods") or []
    assert len(methods) > 100
    assert document.get("paths")
    codes = sum(len(method.get("errors") or []) for method in methods)
    assert codes > 500


def _synthetic(
    *, code: str | None = None, field: str | None = None, example: str | None = None
) -> dict[str, Any]:
    method: dict[str, Any] = {
        "name": "synthetic.method",
        "paramsSchema": {"type": "object", "properties": {}},
        "resultSchema": {"type": "object", "properties": {}},
        "errors": [],
        "x-hyprial-examples": [],
    }
    if code is not None:
        method["errors"].append({"code": code, "dataSchema": None})
    if field is not None:
        method["resultSchema"]["properties"][field] = {"type": "string"}
    if example is not None:
        method["x-hyprial-examples"].append(
            {"name": "case", "params": {"environmentNames": [example]}}
        )
    return {"x-hyprial-methods": [method], "paths": {}}


def _kinds(document: dict[str, Any]) -> list[str]:
    return [v["kind"] for v in scan(document)]


def test_scan_flags_each_rule_on_a_synthetic_document() -> None:
    """Positive controls: each rule fires on a document built to trip only it."""

    for code in (
        "CLAUDE_CREDENTIAL_MISSING",
        "CODEX_CREDENTIAL_MISSING",
        "PI_P2_LAUNCH_UNTRUSTED",
        "AGY_LAUNCH_REFUSED",
        "MAGPIE_UNAVAILABLE",
        "ANTHROPIC_QUOTA_EXCEEDED",
        "OPENAI_RATE_LIMITED",
        "GEMINI_UNAVAILABLE",
        "KIMI_TOKEN_REJECTED",
        "FOO_PI_BAR",
    ):
        assert _kinds(_synthetic(code=code)) == ["vendor-named-error-code"], code

    for field in sorted(CREDENTIAL_LOCATION_FIELDS):
        assert _kinds(_synthetic(field=field)) == ["credential-location-field"], field

    for example in sorted(HARNESS_AUTH_EXAMPLES):
        assert _kinds(_synthetic(example=example)) == ["vendor-credential-example"], example


def test_scan_is_quiet_on_neutral_spellings() -> None:
    """Neutral codes, neutral fields and user data must not be flagged."""

    for code in (
        "HARNESS_CREDENTIAL_MISSING",
        "HARNESS_LAUNCH_UNTRUSTED",
        "PROVIDER_KEY_NOT_FOUND",
        "PINE_LAUNCH_FAILED",
        "AGENT_HOME_ACCESS_FAILED",
        "already-exists",
        "SPILL_PATH_REFUSED",
        "CAPACITY_EXCEEDED",
    ):
        assert _kinds(_synthetic(code=code)) == [], code

    for field in ("targetUri", "agentHomeMtimeMs", "cwd", "environmentPathDigest"):
        assert _kinds(_synthetic(field=field)) == [], field

    for example in (
        "EXAMPLE_API_KEY",
        "MY_SERVICE_TOKEN",
        "DEEPSEEK_API_KEY",
        "OPENAI_API_KEY",
        "KIMI_API_KEY",
    ):
        assert _kinds(_synthetic(example=example)) == [], example


def test_harness_failure_codes_carry_the_harness_field() -> None:
    """A harness-related failure is a neutral code plus ``harness`` in ``data``.

    ``agent.start`` must declare both neutral codes, so this is red while
    either is missing or still named after its harness, and red again when a
    declared one stops carrying the harness.  The set is exact: the harness
    belongs to these two codes and to ``HARNESS_ARGS_INVALID``, which carried
    it before this decision.  Every other launch code keeps the bare
    ``lastError`` data, so a ``harness`` on one of them is a published field
    nothing sends.

    Recorded addition (S4 unified start, 2026-12-03): ``agent.start`` is now
    the one method that also runs a start-with-resume, so it declares the two
    neutral resume refusals, and both send the harness from the lifecycle
    primitives (``primitives/resume.py`` and ``resume_support.py``):
    ``RESUME_SESSION_NOT_FOUND`` and ``STRICT_RESUME_FAILED``.  Both are
    neutral codes that name no harness; the harness arrives only as data.
    """

    document = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    method = next(
        entry for entry in document["x-hyprial-methods"] if entry["name"] == "agent.start"
    )
    declared = {error["code"]: error for error in method["errors"]}
    for code in ("HARNESS_CREDENTIAL_MISSING", "HARNESS_LAUNCH_UNTRUSTED"):
        assert code in declared, f"agent.start does not declare {code}"
    with_harness = {
        code
        for code, error in declared.items()
        if "harness" in ((error.get("dataSchema") or {}).get("properties") or {})
    }
    assert with_harness == {
        "HARNESS_CREDENTIAL_MISSING",
        "HARNESS_LAUNCH_UNTRUSTED",
        "HARNESS_ARGS_INVALID",
        "RESUME_SESSION_NOT_FOUND",
        "STRICT_RESUME_FAILED",
    }, f"agent.start codes whose data declares harness: {sorted(with_harness)}"
    for code in ("HARNESS_CREDENTIAL_MISSING", "HARNESS_LAUNCH_UNTRUSTED"):
        properties = (declared[code].get("dataSchema") or {}).get("properties") or {}
        assert properties["harness"].get("type") == "string", code


def test_scan_reports_the_nested_location_of_a_finding() -> None:
    """A finding names the array index and branch it sits behind."""

    document = {
        "x-hyprial-methods": [
            {
                "name": "synthetic.method",
                "paramsSchema": {"type": "object", "properties": {}},
                "resultSchema": {
                    "type": "object",
                    "properties": {
                        "agents": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "sharedCredentials": {
                                        "type": "array",
                                        "items": {
                                            "type": "object",
                                            "properties": {"targetPath": {"type": "string"}},
                                            "required": ["targetPath"],
                                        },
                                    }
                                },
                            },
                        }
                    },
                },
                "errors": [],
                "x-hyprial-examples": [],
            }
        ],
        "paths": {},
    }
    findings = scan(document)
    assert [f["kind"] for f in findings] == ["credential-location-field"] * 2
    assert {f["where"].rsplit(".", 1)[0] for f in findings} == {
        "synthetic.method:resultSchema.agents[].sharedCredentials[]"
    }


def test_http_projection_is_scanned_like_the_catalog() -> None:
    """The same leaks under ``paths`` are found with the route in the location.

    Three leaks are placed in three different places: a request schema, a
    named request example, and a response schema.  Each must be reported once,
    from the place it was put.
    """

    rows = {
        "type": "object",
        "properties": {"rows": {"type": "array", "items": {
            "type": "object", "properties": {"nativePath": {"type": "string"}}}}},
    }
    document = {
        "x-hyprial-methods": [],
        "paths": {
            "/daemon/request/synthetic.method": {
                "post": {
                    "operationId": "synthetic.method",
                    "requestBody": {"content": {"application/json": {
                        "schema": rows,
                        "examples": {"leak": {"value": {"names": ["ANTHROPIC_API_KEY"]}}},
                    }}},
                    "responses": {"200": {"content": {"application/json": {"schema": rows}}}},
                }
            }
        },
    }
    stem = "paths/daemon/request/synthetic.method.post"
    request = f"{stem}.requestBody.content.application/json"
    response = f"{stem}.responses.200.content.application/json"
    assert [(f["kind"], f["where"]) for f in scan(document)] == [
        ("credential-location-field", f"{request}.schema.rows[].nativePath"),
        ("vendor-credential-example", f"{request}.examples[leak].value.names[0]"),
        ("credential-location-field", f"{response}.schema.rows[].nativePath"),
    ]


def test_user_data_and_other_domains_are_not_credential_locations() -> None:
    """The two names read from the ruling but cleared by their producers.

    ``environmentNames`` is what the owner named a grant's variables;
    ``env`` is the service-connect guide.  Neither is a Harness/Provider
    location, so neither is in the field set, and a neutral value inside them
    is not flagged.  A harness's own auth variable inside them still is.
    """

    assert not {"environment", "environmentNames"} & CREDENTIAL_LOCATION_FIELDS
    document = _synthetic(field="environmentNames", example="EXAMPLE_API_KEY")
    document["x-hyprial-methods"][0]["resultSchema"]["properties"]["env"] = {
        "type": "object",
        "additionalProperties": {"type": "string"},
    }
    assert _kinds(document) == []
    assert _kinds(_synthetic(field="environmentNames", example="ANTHROPIC_API_KEY")) == [
        "vendor-credential-example"
    ]


def test_open_string_maps_are_listed_for_producer_classification() -> None:
    """The maps are listed, not judged; classifying them is a recorded decision."""

    document = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    maps = open_string_maps(document)
    assert "agent.list:resultSchema.agents[].config.oneOf[1].sharedCredentials" in maps
    assert "agent.create:resultSchema.agent.config.oneOf[1].sharedCredentials" in maps
