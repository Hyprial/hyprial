import hashlib
import json
from pathlib import Path
from urllib.parse import urlsplit

import pytest


@pytest.fixture
def tools_on_path(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[4] / "scripts/ci"))


@pytest.mark.parametrize("fault", ["", "github", "r2", "pypi", "extra-file"])
def test_compare_downloads_for_every_host(tmp_path, monkeypatch, tools_on_path, fault):
    import verify_public_stable as public

    version, sha = "0.5.5.5", "a" * 40
    from verify_tailcat_wheels import TARGETS
    wheels = [f"mobe-{version}-cp312-abi3-{fields[0]}.whl" for fields in TARGETS.values()]
    sums = {wheel: hashlib.sha256(wheel.encode()).hexdigest() for wheel in wheels}
    manifest = "".join(f"{value}  {name}\n" for name, value in sums.items()).encode()
    for wheel in wheels:
        (tmp_path / wheel).write_text(wheel)
    (tmp_path / "SHA256SUMS").write_bytes(manifest)
    rows = [{"filename": wheel, "url": f"https://files.pythonhosted.org/{wheel}", "packagetype": "bdist_wheel",
             "digests": {"sha256": sums[wheel]}} for wheel in wheels]
    if fault == "extra-file":
        rows.append({"filename": "mobe.tar.gz"})
    hosts = {"github.com": "github", urlsplit(public.PUBLIC_BASE).hostname: "r2", "files.pythonhosted.org": "pypi"}
    seen = []

    def download_digest(url):
        parsed = urlsplit(url)
        host, name = hosts[parsed.hostname], parsed.path.rsplit("/", 1)[1]
        seen.append((host, name))
        return "0" * 64 if host == fault and name == wheels[-1] else sums[name]

    monkeypatch.setenv("GITHUB_SERVER_URL", "https://github.com")
    monkeypatch.setenv("GITHUB_REPOSITORY", "Hyprial/mobe")
    monkeypatch.setattr(public, "resolve", lambda tag: sha)
    monkeypatch.setattr(public, "verify_release", lambda *args, **kwargs: sha)
    monkeypatch.setattr(public, "read", lambda url: manifest if url.endswith("/SHA256SUMS") else json.dumps({"urls": rows}))
    monkeypatch.setattr(public, "digest", download_digest)
    if fault:
        with pytest.raises(ValueError, match="digest mismatch|unexpected files"):
            public.verify(f"v{version}", tmp_path)
    else:
        public.verify(f"v{version}", tmp_path)
        assert sorted(seen) == sorted((host, name) for host in hosts.values() for name in wheels)


def test_public_index_install_checks_manual_and_scheduled_upgrade(tmp_path, monkeypatch, tools_on_path):
    import public_stable_smoke as smoke

    calls = []
    monkeypatch.setattr(smoke.subprocess, "run", lambda *args, **kwargs: None)

    def command(argv, **kwargs):
        calls.append(argv[1:])
        if argv[1] == "version":
            return json.dumps({"ok": True, "packageVersion": "0.5.5.5"})
        return json.dumps({"ok": True, "upgraded": False, "skipped": True, "skipReason": "uv tool upgrade mobe"})

    monkeypatch.setattr(smoke.subprocess, "check_output", command)
    smoke.check_install(tmp_path, "0.5.5.5", None, "pypi")
    assert calls == [["version", "--json"], ["daemon", "upgrade", "--json"], ["daemon", "upgrade", "run", "--json"]]
