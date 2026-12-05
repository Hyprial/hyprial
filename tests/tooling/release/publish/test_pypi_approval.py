"""A production upload needs a configured reviewer and an approval for its run."""
import io
import json
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[4]
ENV = {"name": "pypi", "id": 17}
RULE = {"type": "required_reviewers", "reviewers": [{"type": "Team", "reviewer": {"id": 81}}]}
REVIEW = {"state": "approved", "environments": [ENV]}


@pytest.mark.parametrize("environment, reviews, accepted", [
    ({**ENV, "protection_rules": []}, [REVIEW], False),
    ({**ENV, "protection_rules": [{"type": "wait_timer", "wait_timer": 5}]}, [REVIEW], False),
    ({**ENV, "protection_rules": [{**RULE, "reviewers": []}]}, [REVIEW], False),
    ({**ENV, "protection_rules": [RULE]}, [], False),
    ({**ENV, "protection_rules": [RULE]}, [{**REVIEW, "state": "rejected"}], False),
    ({**ENV, "protection_rules": [RULE]}, [{**REVIEW, "environments": [{**ENV, "id": 18}]}], False),
    ({**ENV, "protection_rules": [RULE]}, [REVIEW], True),
    ({**ENV, "protection_rules": [{**RULE, "reviewers": [{"type": "User", "reviewer": {"id": 42}}]}]}, [REVIEW], True),
])
def test_production_checks_the_live_environment_and_its_run(monkeypatch, environment, reviews, accepted):
    monkeypatch.syspath_prepend(str(ROOT / "scripts/ci"))
    import stable_release

    base = "https://api.github.com/repos/owner/mobe"
    responses = {f"{base}/environments/pypi": environment, f"{base}/actions/runs/123/approvals": reviews}
    requested = []

    def api(request, *, timeout):
        assert request.get_method() == "GET" and not request.has_header("Authorization")
        requested.append(request.full_url)
        return io.BytesIO(json.dumps(responses[request.full_url]).encode())

    monkeypatch.setattr(stable_release, "urlopen", api)
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/mobe")
    monkeypatch.setenv("GITHUB_RUN_ID", "123")
    if accepted:
        stable_release.require_pypi_approval()
        assert requested == list(responses)
    else:
        with pytest.raises(ValueError):
            stable_release.require_pypi_approval()


def test_approval_is_required_at_the_actual_upload_only():
    jobs = yaml.safe_load((ROOT / ".github/workflows/pypi-publish.yml").read_text())["jobs"]
    sequences = [(job, step["run"].splitlines()) for job, data in jobs.items()
                 for step in data.get("steps", []) if "run" in step]
    protected = [(job, lines) for job, lines in sequences if any("--require-approval" in line for line in lines)]
    assert len(protected) == 1
    job, lines = protected[0]
    assert job == "publish" and "!inputs.dry_run" in jobs[job]["if"]
    assert lines[0] == "set -euo pipefail"
    check = next(i for i, line in enumerate(lines) if "stable_release.py" in line and "--require-approval" in line)
    upload = next(i for i, line in enumerate(lines) if line.startswith("uv publish "))
    assert check < upload
    assert jobs[job]["permissions"] == {"contents": "read", "id-token": "write"}


@pytest.mark.parametrize("arguments, expected", [([], []), (["--require-approval"], ["approval"])])
def test_stable_release_cli_requests_approval_only_for_upload(monkeypatch, tmp_path, arguments, expected):
    monkeypatch.syspath_prepend(str(ROOT / "scripts/ci"))
    import stable_release

    decisions = []
    monkeypatch.setattr(stable_release, "verify_release", lambda *_args: "candidate")
    monkeypatch.setattr(stable_release, "resolve", lambda _tag: "candidate")
    monkeypatch.setattr(stable_release, "require_pypi_approval", lambda: decisions.append("approval"))
    stable_release.main(["v0.5.5.5", str(tmp_path), *arguments])
    assert decisions == expected
