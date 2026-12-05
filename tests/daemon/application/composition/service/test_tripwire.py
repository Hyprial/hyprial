"""Exercise the session tripwire against fake homes, never real service files."""

import os
import stat
import subprocess
import sys
import tempfile
import types
from pathlib import Path

import pytest

from tests.support.runtime._tmp import mobe_test_tmp_root
from tests.support.runtime.environment import isolated_environment, service_unit_snapshot


def _child_environment(tmp_path):
    env = isolated_environment(tmp_path)
    repository = Path(__file__).resolve().parents[5]
    env["PYTHONPATH"] = os.pathsep.join((str(repository / "src"), str(repository)))
    env["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
    env.pop("PYTEST_ADDOPTS", None)
    env.pop("PYTEST_PLUGINS", None)
    return env


@pytest.mark.parametrize(("workers", "scope", "early_exit"), [
    (0, "session", False), (0, "function", False), (2, "function", False), (0, "session", True),
])
def test_root_conftest_watches_disposable_fixture_homes(tmp_path, workers, scope, early_exit):
    env = _child_environment(tmp_path)
    ambient = Path(env["HOME"])
    root = Path(mobe_test_tmp_root()).resolve()
    (tmp_path / "conftest.py").write_text(
        "from tests.support.runtime import environment\n"
        "def unexpected_account_lookup():\n"
        "    raise AssertionError('tripwire looked up the real account home')\n"
        "environment.real_account_home = unexpected_account_lookup\n"
        "pytest_plugins = ['tests.conftest']\n"
        "from pathlib import Path\n"
        "import pytest\n"
        f"ambient = Path({str(ambient)!r})\n"
        "@pytest.hookimpl(trylast=True)\n"
        "def pytest_configure(config):\n"
        "    assert Path.home() == ambient\n"
        "def pytest_unconfigure(config):\n"
        "    assert Path.home() == ambient\n",
        encoding="utf-8",
    )
    launchd = "Library/LaunchAgents/mobe-test.plist"
    systemd = ".config/systemd/user/mobe.service"
    (tmp_path / "test_change.py").write_text(
        "from pathlib import Path\n"
        "import pytest\n"
        f"@pytest.fixture(scope={scope!r})\n"
        "def watched_home():\n"
        "    home = Path.home()\n"
        f"    assert home != Path({str(ambient)!r})\n"
        "    Path('watched-home').write_text(str(home), encoding='utf-8')\n"
        "    yield home\n"
        f"    for suffix in ({launchd!r}, {systemd!r}):\n"
        "        unit = home / suffix\n"
        "        unit.parent.mkdir(parents=True, exist_ok=True)\n"
        "        unit.touch()\n"
        "def test_change(watched_home):\n"
        f"    assert (Path.home() == watched_home) == ({scope!r} == 'function')\n"
        f"    if {early_exit!r}:\n"
        "        pytest.exit('intentional fixture teardown at session finish', returncode=0)\n",
        encoding="utf-8",
    )
    with tempfile.TemporaryDirectory(prefix="su-", dir=root) as raw:
        basetemp = Path(raw) / "base"
        basetemp.mkdir()
        env["MOBE_TEST_TMP_ROOT"] = str(basetemp)
        args = [sys.executable, "-m", "pytest", "-q", "--confcutdir", str(tmp_path),
                "--basetemp", str(basetemp), "test_change.py"]
        if workers:
            args.extend(("-p", "xdist.plugin", "-n", str(workers)))
        result = subprocess.run(args, env=env, cwd=tmp_path, capture_output=True, text=True, timeout=90)
        output = result.stdout + result.stderr
        assert result.returncode == 1, output
        assert ("intentional fixture teardown at session finish" if early_exit else "1 passed") in output, output
        assert "ISOLATED SERVICE UNIT CHANGED" in output, output
        assert launchd in output and systemd in output, output
        watched_home = Path((tmp_path / "watched-home").read_text(encoding="utf-8"))
        assert watched_home.is_relative_to(basetemp)
        assert not watched_home.parent.exists()
    assert service_unit_snapshot(ambient) == {}


@pytest.mark.skipif(os.name == "nt", reason="POSIX symlink traversal regression")
@pytest.mark.parametrize("component", ["home", "Library", "LaunchAgents", ".config", "systemd", "user"])
def test_snapshot_does_not_traverse_redirected_service_directories(tmp_path, component):
    home = tmp_path / "home"
    suffix = (".config/systemd/user" if component in {".config", "systemd", "user"}
              else "Library/LaunchAgents")
    directory = home / suffix
    link = next(path for path in (directory, *directory.parents) if path.name == component)
    link.parent.mkdir(parents=True, exist_ok=True)
    outside = tmp_path / "outside"
    fake_target = outside / directory.relative_to(link)
    fake_target.mkdir(parents=True)
    (fake_target / "mobe-outside.service").touch()
    link.symlink_to(outside, target_is_directory=True)

    with pytest.raises(ValueError, match="unsafe service-unit directory"):
        service_unit_snapshot(home)


@pytest.mark.parametrize("redirect", [None, "junction", "sharing violation"])
def test_windows_scan_pins_directories_before_enumeration(tmp_path, monkeypatch, redirect):
    from tests.support.runtime import environment

    home = tmp_path / "home"
    directory = home / "Library" / "LaunchAgents"
    directory.mkdir(parents=True)
    (directory / "mobe-test.plist").touch()
    pinned = []

    class WinError(Exception):
        def __init__(self, code):
            self.winerror = code

    class Handle:
        def __init__(self, path):
            self.path = path
            pinned.append(path)

        def Close(self):
            assert pinned.pop() == self.path

    def open_directory(name, access, share, security, creation, flags, template):
        assert (access, share, security, creation, flags, template) == (0x80000000, 1, None, 3, 0x2200000, None)
        path = Path(name)
        if path == directory and redirect == "sharing violation":
            raise WinError(32)
        if not path.is_dir():
            raise WinError(3)
        return Handle(path)

    def file_information(handle):
        attrs = stat.FILE_ATTRIBUTE_DIRECTORY
        if redirect == "junction" and handle.path == directory.parent:
            attrs |= stat.FILE_ATTRIBUTE_REPARSE_POINT
        return (attrs,)

    def scan(path):
        assert redirect is None
        assert pinned == [*reversed(path.parents), path]
        return os.scandir(path)

    monkeypatch.setitem(sys.modules, "win32file", types.SimpleNamespace(
        CreateFile=open_directory, GetFileInformationByHandle=file_information,
    ))
    monkeypatch.setitem(sys.modules, "win32con", types.SimpleNamespace(
        GENERIC_READ=0x80000000, FILE_SHARE_READ=1, OPEN_EXISTING=3,
        FILE_FLAG_BACKUP_SEMANTICS=0x2000000,
    ))
    monkeypatch.setitem(sys.modules, "pywintypes", types.SimpleNamespace(error=WinError))
    monkeypatch.setattr(environment, "os", types.SimpleNamespace(name="nt", scandir=scan))
    if redirect == "sharing violation":
        with pytest.raises(WinError):
            service_unit_snapshot(home)
    elif redirect == "junction":
        with pytest.raises(ValueError, match="unsafe service-unit directory"):
            service_unit_snapshot(home)
    else:
        assert list(service_unit_snapshot(home)) == ["Library/LaunchAgents/mobe-test.plist"]
    assert pinned == []


@pytest.mark.parametrize("change", ["new", "mtime", "removed", "unchanged"])
def test_tripwire_controls_pytest_exit_status(tmp_path, change):
    env = _child_environment(tmp_path)
    home = Path(env["HOME"])
    unit = home / "Library/LaunchAgents/com.hyprial.test.plist"
    unit.parent.mkdir(parents=True)
    if change != "new":
        unit.write_text("contents must not be read")
    (tmp_path / "conftest.py").write_text(
        "from pathlib import Path\n"
        "from tests.support.runtime.environment import ServiceUnitTripwire\n"
        "def pytest_configure(config):\n"
        f"    config.pluginmanager.register(ServiceUnitTripwire(Path({str(home)!r})))\n"
    )
    action = {
        "new": "unit.touch()",
        "mtime": "os.utime(unit, ns=(1, 1))",
        "removed": "unit.unlink()",
        "unchanged": "pass",
    }[change]
    (tmp_path / "test_change.py").write_text(
        "from pathlib import Path\nimport os\n"
        f"def test_change():\n    unit = Path({str(unit)!r})\n    {action}\n"
    )
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "--confcutdir", str(tmp_path), str(tmp_path)],
        env=env, cwd=tmp_path, capture_output=True, text=True, timeout=30,
    )
    assert result.returncode == (0 if change == "unchanged" else 1), result.stdout + result.stderr
    assert ("ISOLATED SERVICE UNIT CHANGED" in result.stdout) == (change != "unchanged")


def test_the_snapshot_still_watches_the_units_of_the_retired_installation(tmp_path):
    """The rename left every old installation's service units in place (R2).

    A user who follows the uninstall note runs the new version beside units
    still named after the previous product.  The rename narrowed the snapshot
    to the new name, which made exactly those files the ones no test session
    would notice a change to; found 2026-12-03 when this module's own
    ``com.hyprial.test.plist`` stopped being counted.
    """

    previous = "hyp" + "rial"
    retired = [tmp_path / suffix for suffix in (
        f"Library/LaunchAgents/com.hyprial.{previous}.{previous}.daemon.plist",
        f".config/systemd/user/{previous}.service",
    )]
    for unit in retired:
        unit.parent.mkdir(parents=True)
        unit.write_text("not read")
    before = service_unit_snapshot(tmp_path)
    changed = retired[0].relative_to(tmp_path).as_posix()
    mtime_ns = 1_000_000_000
    os.utime(retired[0], ns=(mtime_ns, mtime_ns))
    after = service_unit_snapshot(tmp_path)

    assert sorted(before) == sorted(
        unit.relative_to(tmp_path).as_posix() for unit in retired
    )
    assert after[changed] == mtime_ns
    assert {name for name in before if before[name] != after[name]} == {changed}


def test_snapshot_covers_both_managers_without_reading_contents(tmp_path, monkeypatch):
    units = [tmp_path / suffix for suffix in (
        "Library/LaunchAgents/com.hyprial.test.plist",
        ".config/systemd/user/mobe.service",
    )]
    for unit in units:
        unit.parent.mkdir(parents=True)
        unit.write_text("not read")
    monkeypatch.setattr(Path, "read_text", lambda *a, **k: pytest.fail("read contents"))
    before = service_unit_snapshot(tmp_path)
    os.utime(units[1], ns=(1, 1))
    after = service_unit_snapshot(tmp_path)
    assert len(before) == 2
    assert before != after


def test_cleanup_removes_only_exact_isolated_units(tmp_path):
    from tests.support.runtime.environment import remove_isolated_service_files

    env = isolated_environment(tmp_path)
    home = Path(env["HOME"])
    for suffix in ("Library/LaunchAgents/com.hyprial.mobe.daemon.plist", ".config/systemd/user/mobe.service"):
        unit = home / suffix
        unit.parent.mkdir(parents=True, exist_ok=True)
        unit.touch()
    unrelated = home / "Library/LaunchAgents/unrelated.plist"
    unrelated.touch()
    remove_isolated_service_files(tmp_path, env)
    assert service_unit_snapshot(home) == {}
    assert unrelated.exists()


def test_cleanup_rejects_a_symlink_outside_the_isolated_home(tmp_path):
    from tests.support.runtime.environment import remove_isolated_service_files

    env = isolated_environment(tmp_path / "test")
    home = Path(env["HOME"])
    outside = tmp_path / "outside"
    outside.mkdir()
    sentinel = outside / "com.hyprial.mobe.daemon.plist"
    sentinel.touch()
    (home / "Library").mkdir()
    (home / "Library/LaunchAgents").symlink_to(outside, target_is_directory=True)
    with pytest.raises(AssertionError):
        remove_isolated_service_files(tmp_path / "test", env)
    assert sentinel.exists()
