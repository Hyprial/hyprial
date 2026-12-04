from .test_release_tracks import remote, repo as repo, run


def candidate(repo, version="0.5.5.5", notes="Public wheels."):
    work, git, _ = repo
    (work / "VERSION").write_text(version + "\n")
    (work / "CHANGELOG.md").write_text(f"## [{version}] - 2026-12-05\n\n{notes}\n")
    git("add", "VERSION", "CHANGELOG.md")
    git("commit", "-qm", "release preparation")
    git("push", "origin", "HEAD:refs/heads/dev")
    return git("rev-parse", "HEAD")


def test_formal_dry_run_then_atomic_publication(repo):
    sha = candidate(repo)
    args = ("release_candidate.py", "v0.5.5.5", sha)
    checked = run(repo, *args)
    assert checked.returncode == 0, checked.stderr
    assert remote(repo, "v0.5.5.5") == ""
    assert remote(repo, "stable") == repo[2][0]
    created = run(repo, *args, "--create")
    assert created.returncode == 0, created.stderr
    assert all(remote(repo, tag) == sha for tag in ["v0.5.5.5", "stable", "nightly"])
    assert remote(repo, "internal") == repo[2][2]
    assert run(repo, *args, "--create").returncode != 0
    assert run(repo, *args, "--create", "--resume").returncode == 0
    repo[1]("push", "--force", "origin", f"{repo[2][0]}:refs/tags/stable")
    assert run(repo, *args, "--create", "--resume").returncode != 0
    assert remote(repo, "stable") == repo[2][0]


def test_static_checks_read_candidate_objects(repo):
    sha = candidate(repo, notes="")
    assert run(repo, "release_candidate.py", "v0.5.5.5", sha).returncode != 0
    sha = candidate(repo, version="1.2.3")
    assert run(repo, "release_candidate.py", "v0.5.5.5", sha).returncode != 0
    assert run(repo, "release_candidate.py", "v1.2.3", sha[:7]).returncode != 0
    repo[1]("push", "--force", "origin", f"{repo[2][2]}:refs/heads/dev")
    assert run(repo, "release_candidate.py", "v1.2.3", sha).returncode != 0

def test_release_tag_accepts_existing_five_component_version_format(repo):
    sha = candidate(repo, version="0.5.5.3.5")
    checked = run(repo, "release_candidate.py", "v0.5.5.3.5", sha)
    assert checked.returncode == 0, checked.stderr
