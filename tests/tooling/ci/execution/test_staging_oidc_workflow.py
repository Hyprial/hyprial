from tests.support.ci_download import gate_scope_policy as scope
from tests.support.ci_download import github_gate_policy as policy


WORKFLOW = "staging-oidc-e2e.yml"
ACCOUNT_SECRET = "${{ secrets.MOBE_STAGING_ACCOUNTS_JSON }}"


def test_staging_oidc_is_manual_dev_only_and_read_only():
    tree = scope.tree_documents()
    workflow = tree[WORKFLOW]
    assert policy.triggers(workflow) == "workflow_dispatch"
    assert workflow["permissions"] == {"contents": "read"}
    assert not {"env", "secrets"} & workflow.keys()

    (job,) = policy.jobs_of(workflow).values()
    assert job["environment"] == "staging"
    assert job["if"] == "github.ref == 'refs/heads/dev'"
    assert job["runs-on"] == "ubuntu-latest"
    assert not {"permissions", "env", "secrets", "continue-on-error"} & job.keys()

    steps = job["steps"]
    assert steps[0]["with"]["persist-credentials"] is False
    assert steps[-1]["run"] == "node scripts/ci/staging-oidc-e2e.mjs"
    assert steps[-1]["env"] == {
        "MOBE_STAGING_ISSUER": "${{ vars.MOBE_STAGING_ISSUER }}",
        "MOBE_PROD_ISSUER": "${{ vars.MOBE_PROD_ISSUER }}",
        "MOBE_STAGING_ACCOUNTS_JSON": ACCOUNT_SECRET,
    }
    assert all("secrets." not in str(step) for step in steps[:-1])
    assert all("continue-on-error" not in step for step in steps)
    assert scope.gate_scope_offenders(tree) == []
