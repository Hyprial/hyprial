"""The pre-tag PyPI rehearsal consumes a matching successful dry-run artifact."""
import json
from pathlib import Path

import pytest
import yaml

from tests.support.ci_download.gate_scope_policy import job_permission_offenders

ROOT = Path(__file__).resolve().parents[4]
SHA = "a" * 40
TAG = "v0.5.5.5"


@pytest.mark.parametrize("dry,tag,run_id,accepted", [
    ("true", TAG, "123", True),
    ("false", TAG, "123", False),
    ("true", "v0.5.5.4", "123", False),
    ("true", TAG, "", False),
])
def test_rehearsal_requires_explicit_candidate_and_real_dry_run(monkeypatch, tmp_path, dry, tag, run_id, accepted):
    monkeypatch.syspath_prepend(str(ROOT / "scripts/ci"))
    import wheel_release_run as producer

    output = tmp_path / "output"
    values = {
        "DRY_RUN": dry, "MOBE_RELEASE_TRACK": "stable", "SOURCE_SHA": SHA,
        "GITHUB_SHA": SHA, "STAGED_RUN_ID": run_id, "GITHUB_OUTPUT": str(output),
        "GITHUB_REPOSITORY": "owner/mobe",
    }
    for name, value in values.items():
        monkeypatch.setenv(name, value)
    def git(*args):
        if args[0] == "merge-base":
            assert args == ("merge-base", "--is-ancestor", SHA, SHA)
            return ""
        return TAG[1:] if args == ("show", f"{SHA}:VERSION") else SHA
    def lookup(args):
        assert args == ["gh", "api", "repos/owner/mobe/actions/runs/123"]
        return json.dumps({
            "id": 123, "head_sha": SHA, "head_repository": {"full_name": "owner/mobe"},
            "event": "workflow_dispatch", "head_branch": "dev", "run_attempt": 2,
            "conclusion": "success", "status": "completed", "path": ".github/workflows/wheel-release.yml",
            "display_title": f"wheel-release stable {SHA} dry_run=true",
        })
    monkeypatch.setattr(producer, "git", git)
    monkeypatch.setattr(producer.subprocess, "check_output", lookup)
    if accepted:
        producer.admit(rehearsal_tag=tag)
        assert f"artifact=mobe-wheels-stable-{SHA}-2" in output.read_text().splitlines()
    else:
        with pytest.raises(ValueError):
            producer.admit(rehearsal_tag=tag)
        assert not output.exists()


def test_candidate_download_is_read_only_but_publish_requires_the_public_release():
    path = ROOT / ".github/workflows/pypi-publish.yml"
    flow = yaml.safe_load(path.read_text())
    jobs = flow["jobs"]
    candidate = jobs["candidate"]
    assert candidate["permissions"] == {"actions": "read", "contents": "read"}
    assert "environment" not in candidate
    assert job_permission_offenders(flow, path.name) == []
    assert "candidate" in jobs["smoke"]["needs"] and len(jobs["smoke"]["strategy"]["matrix"]["include"]) == 5
    assert jobs["publish"]["needs"] == ["release", "smoke"] and "inputs.target == 'release'" in jobs["publish"]["if"]
    assert jobs["publish"]["environment"]["name"] == "pypi"
    steps = candidate["steps"]
    download, = (s for s in steps if "actions/download-artifact@" in s.get("uses", ""))
    assert download["with"]["run-id"] == "${{ inputs.staged_run_id }}"
    commands = "\n".join(s.get("run", "") for s in steps)
    for required in ("admit-candidate", "verify_tailcat_wheels.py", "check-manifest"):
        assert required in commands
    candidate["permissions"]["actions"] = "write"
    assert job_permission_offenders(flow, path.name)
    candidate["permissions"]["actions"] = "read"
    candidate["if"] = "inputs.target == 'candidate'"
    assert job_permission_offenders(flow, path.name)
