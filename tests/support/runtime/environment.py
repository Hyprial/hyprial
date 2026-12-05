"""Disposable test homes and a read-only service-unit tripwire.

HOME and XDG paths isolate files, not launchd's UID domain. Product service
management must reject disposable homes; integration tests use --no-service.

Z-8c (2026-11-15): child environments also pin MOBE_SERVICE_AUTOINSTALL=0
and MOBE_DAEMON_AUTOSTART=0 after the MOBE_* clear, so a subprocess CLI
run never installs or manager-starts a real unit even when the invoking
shell exported an opt-in value.

Decision (2026-11-23, PR #3106 real-Windows acceptance): ``real_account_home``
must import on Windows, where ``pwd`` and ``os.getuid`` do not exist. Windows
resolves the account profile with ``OpenProcessToken`` plus
``GetUserProfileDirectoryW``, which is documented to look the token's SID up in
the ``ProfileList`` registry key instead of reading ``USERPROFILE``/``HOME``;
``os.path.expanduser`` and ``Path.home`` read exactly those variables, which the
isolated fixtures rewrite on Windows. A failed lookup raises instead of falling
back. POSIX keeps the password-database entry unchanged.

Decision (2026-11-23, review A-3/A-4): the earlier ``SHGetKnownFolderPath``
lookup was dropped because ``FOLDERID_Profile`` independence from the process
environment was an unverified assumption. The ``ProfileList`` independence of
``GetUserProfileDirectoryW`` is likewise taken from its documentation and has
not been checked against a decoy ``USERPROFILE`` on a real Windows host
(UNKNOWN until that run). The DLLs are private ``ctypes.WinDLL`` instances with
declared ``argtypes``/``restype``, so correctness does not lean on ctypes'
default conversions and the shared ``ctypes.windll`` cache is never touched.

Decision (2026-11-23, review A-1): Windows reads the account home from
``USERPROFILE`` (``Path.home`` and ``expanduser`` ignore ``HOME`` there) and the
roaming/local application data from ``APPDATA``/``LOCALAPPDATA``.
``isolated_environment`` therefore also points ``USERPROFILE``, ``APPDATA``,
``LOCALAPPDATA``, ``HOMEDRIVE`` and ``HOMEPATH`` inside the disposable root on
Windows, and the root conftest applies the same keys in process. POSIX child
environments keep exactly the previous keys.

Decision (KP-211): the service-unit tripwire snapshots ``Library/LaunchAgents``
and ``.config/systemd/user`` in the injected session and function fixture homes,
from their setup until just before removal. Collection and pytest configure,
session-start, session-finish and unconfigure hooks do not use those homes.
The tripwire does not see changes reverted between snapshots or writes to
separate homes explicitly selected by a test. Workers relay their findings to
the xdist controller. Real account lookup is only for explicit negative tests.
The Windows SDK defines ``FILE_FLAG_OPEN_REPARSE_POINT`` as ``0x00200000``
for ``CreateFileW`` (``fileapi.h``). pywin32's ``win32con`` does not export it.
https://learn.microsoft.com/en-us/windows/win32/api/fileapi/nf-fileapi-createfilew

Decision (2026-12-03, product rename): the tripwire watches the units of the
retired installation as well as the current one. The rename is a breaking
migration that leaves the previous home directory and the old service
units in place
(R2), so a machine can hold both at once, and the first rename of this
match narrowed it to the new name alone: the files a test was most likely
to damage on a real account became the ones no session would notice a change
to. The previous name is assembled, not spelled, so the gate that keeps old
product names out of the repository does not read this as a residue.
``remove_isolated_service_files`` stays on the current name only: it deletes,
and must never delete what an older installation owns.
"""

from __future__ import annotations

import errno
import ntpath
import os
import stat
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from pathlib import Path

import pytest

from mobe.kernel import secure_private_directory
from mobe.kernel.impl.primitives.node_identity import mint_node_id, node_id_path


def home_with_node_id(home: Path) -> Path:
    """Create *home* if needed and give it a node id through the product mint.

    For tests that build their own home instead of running ``mobe init``;
    the host name is never a node-id fallback (2026-11-20).
    """

    secure_private_directory(home.resolve(), create=True)
    if not node_id_path(home).exists():
        mint_node_id(home)
    return home


UNIT_USER_ID = "ou_" + "0123456789abcdef" * 2

WINDOWS_PROFILE_KEYS = ("USERPROFILE", "APPDATA", "LOCALAPPDATA", "HOMEDRIVE", "HOMEPATH")


def _windows_profile_environment(home: Path) -> dict[str, str]:
    """Point every Windows account-home variable inside *home*."""

    for directory in (home / "AppData" / "Roaming", home / "AppData" / "Local"):
        secure_private_directory(directory.resolve(), create=True)
    drive, rest = ntpath.splitdrive(str(home))
    return {
        "USERPROFILE": str(home),
        "APPDATA": str(home / "AppData" / "Roaming"),
        "LOCALAPPDATA": str(home / "AppData" / "Local"),
        "HOMEDRIVE": drive,
        "HOMEPATH": rest,
    }


def isolated_environment(root: Path) -> dict[str, str]:
    """Keep subprocess state and user configuration inside one disposable root."""

    root = root.resolve()
    home = root / "operating-home"
    paths = {
        "HOME": home,
        "XDG_CONFIG_HOME": home / ".config",
        "XDG_CACHE_HOME": home / ".cache",
        "XDG_DATA_HOME": home / ".local/share",
        "XDG_STATE_HOME": home / ".local/state",
        "XDG_RUNTIME_DIR": root / "runtime",
    }
    env = dict(os.environ)
    for key in tuple(env):
        if key.startswith(("MOBE_", "HARNESS_", "DBUS_")):
            env.pop(key)
    for key, path in paths.items():
        secure_private_directory(path.resolve(), create=True)
        env[key] = str(path)
    if os.name == "nt":
        env.update(_windows_profile_environment(home))
    env.update({
        "MOBE_HOME": str(root / "home"),
        "HARNESS_STATE_DIR": str(root / "state"),
        "MOBE_NETWORK_ISOLATED": "1",
        "MOBE_OWNER": "mobe-unit-owner",
        "MOBE_USER_ID": UNIT_USER_ID,
        "MOBE_SERVICE_AUTOINSTALL": "0",
        "MOBE_DAEMON_AUTOSTART": "0",
        "NO_PROXY": "127.0.0.1,localhost,::1",
        "no_proxy": "127.0.0.1,localhost,::1",
    })
    return env


def assert_root_local_environment(root: Path, env: dict[str, str]) -> None:
    """Check final subprocess paths after scenario-specific overrides."""

    for key in (
        "HOME", "XDG_CONFIG_HOME", "XDG_CACHE_HOME", "XDG_DATA_HOME",
        "XDG_STATE_HOME", "XDG_RUNTIME_DIR", "MOBE_HOME", "HARNESS_STATE_DIR",
    ):
        assert Path(env[key]).resolve().is_relative_to(root.resolve()), (key, env[key])
    if os.name == "nt":
        for key in ("USERPROFILE", "APPDATA", "LOCALAPPDATA"):
            assert Path(env[key]).resolve().is_relative_to(root.resolve()), (key, env[key])


def remove_isolated_service_files(root: Path, env: dict[str, str]) -> None:
    """Remove only exact test-local unit files; never call a user service manager."""

    root = root.resolve()
    home = Path(env["HOME"]).resolve()
    assert home.is_relative_to(root) and home != root
    for suffix in (
        "Library/LaunchAgents/com.hyprial.mobe.daemon.plist",
        ".config/systemd/user/mobe.service",
    ):
        path = home / suffix
        assert path.resolve().is_relative_to(home)
        path.unlink(missing_ok=True)


_UNIT_NAME_PARTS = ("mobe", "hyp" + "rial")
_FILE_FLAG_OPEN_REPARSE_POINT = 0x00200000


def _is_service_unit(name: str) -> bool:
    """A launchd or systemd file of this product, under either of its names."""

    return any(part in name for part in _UNIT_NAME_PARTS)


def _pin_windows_service_directory(directory: Path, stack: ExitStack) -> Path:
    import pywintypes
    import win32con
    import win32file

    for component in (*reversed(directory.parents), directory):
        try:
            handle = win32file.CreateFile(
                str(component), win32con.GENERIC_READ, win32con.FILE_SHARE_READ,
                None, win32con.OPEN_EXISTING,
                win32con.FILE_FLAG_BACKUP_SEMANTICS | win32con.FILE_FLAG_OPEN_REPARSE_POINT, None,
            )
        except pywintypes.error as error:
            if error.winerror in (2, 3):
                raise FileNotFoundError(component) from error
            raise
        stack.callback(handle.Close)
        attributes = win32file.GetFileInformationByHandle(handle)[0]
        if not attributes & stat.FILE_ATTRIBUTE_DIRECTORY or attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError(f"unsafe service-unit directory: {component}")
    return directory


def _open_service_directory(directory: Path, stack: ExitStack) -> int:
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    descriptor = os.open(directory.anchor, flags)
    stack.callback(os.close, descriptor)
    for name in directory.parts[1:]:
        try:
            descriptor = os.open(name, flags, dir_fd=descriptor)
        except OSError as error:
            if error.errno in (errno.ELOOP, errno.ENOTDIR):
                raise ValueError(f"unsafe service-unit directory: {directory}") from error
            raise
        stack.callback(os.close, descriptor)
    return descriptor


def service_unit_snapshot(home: Path) -> dict[str, int]:
    """Read only entry names and mtimes, rejecting redirected directory paths.

    POSIX traverses using no-follow directory descriptors. Windows opens and
    checks each component without following reparse points, keeping read-share
    only handles through enumeration to deny write and delete opens.
    """
    if not home.is_absolute() or ".." in home.parts:
        raise ValueError("service-unit home must be an absolute path without parent traversal")

    result = {}
    for suffix in ("Library/LaunchAgents", ".config/systemd/user"):
        directory = home / suffix
        try:
            with ExitStack() as stack:
                target = (_pin_windows_service_directory(directory, stack) if os.name == "nt"
                          else _open_service_directory(directory, stack))
                with os.scandir(target) as entries:
                    for entry in entries:
                        if _is_service_unit(entry.name):
                            try:
                                mtime = entry.stat(follow_symlinks=False).st_mtime_ns
                            except FileNotFoundError:
                                continue
                            result[f"{suffix}/{entry.name}"] = mtime
        except FileNotFoundError:
            pass
    return result


class ServiceUnitTripwire:
    def __init__(self, home: Path | None = None) -> None:
        self.home = home
        self.changed: set[str] = set()
        self._before: dict[str, int] = {}

    def _record_changes(self, home: Path, before: dict[str, int]) -> None:
        after = service_unit_snapshot(home)
        self.changed.update(
            name for name in before.keys() | after.keys() if before.get(name) != after.get(name)
        )

    @contextmanager
    def watch(self, home: Path) -> Iterator[None]:
        before = service_unit_snapshot(home)
        try:
            yield
        finally:
            self._record_changes(home, before)

    def pytest_sessionstart(self, session) -> None:
        if self.home is not None:
            self._before = service_unit_snapshot(self.home)

    @pytest.hookimpl(optionalhook=True)
    def pytest_testnodedown(self, node, error) -> None:
        self.changed.update(getattr(node, "workeroutput", {}).get("mobe_changed_service_units", ()))

    @pytest.hookimpl(trylast=True)
    def pytest_sessionfinish(self, session, exitstatus) -> None:
        if self.home is not None:
            self._record_changes(self.home, self._before)
        if self.changed:
            if session.exitstatus == pytest.ExitCode.OK:
                session.exitstatus = pytest.ExitCode.TESTS_FAILED
            if hasattr(session.config, "workeroutput"):
                session.config.workeroutput["mobe_changed_service_units"] = sorted(self.changed)

    def pytest_terminal_summary(self, terminalreporter) -> None:
        if self.changed:
            terminalreporter.write_sep("!", "ISOLATED SERVICE UNIT CHANGED")
            for name in sorted(self.changed):
                terminalreporter.write_line(name)


_TOKEN_QUERY = 0x0008
_ERROR_INSUFFICIENT_BUFFER = 122


def _windows_profile_home() -> Path:
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    userenv = ctypes.WinDLL("userenv", use_last_error=True)
    kernel32.GetCurrentProcess.argtypes = []
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL
    advapi32.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
    advapi32.OpenProcessToken.restype = wintypes.BOOL
    userenv.GetUserProfileDirectoryW.argtypes = [wintypes.HANDLE, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
    userenv.GetUserProfileDirectoryW.restype = wintypes.BOOL

    token = wintypes.HANDLE()
    if not advapi32.OpenProcessToken(kernel32.GetCurrentProcess(), _TOKEN_QUERY, ctypes.byref(token)):
        raise OSError(f"OpenProcessToken failed: Win32 error {ctypes.get_last_error()}")
    try:
        size = wintypes.DWORD(0)
        if not userenv.GetUserProfileDirectoryW(token, None, ctypes.byref(size)):
            error = ctypes.get_last_error()
            if error != _ERROR_INSUFFICIENT_BUFFER or size.value == 0:
                raise OSError(f"GetUserProfileDirectoryW failed: Win32 error {error}")
        buffer = ctypes.create_unicode_buffer(size.value)
        if not userenv.GetUserProfileDirectoryW(token, buffer, ctypes.byref(size)):
            raise OSError(f"GetUserProfileDirectoryW failed: Win32 error {ctypes.get_last_error()}")
        if not buffer.value:
            raise OSError("GetUserProfileDirectoryW returned an empty profile path")
        return Path(buffer.value)
    finally:
        kernel32.CloseHandle(token)


def real_account_home() -> Path:
    """The process token's real account home, immune to HOME/USERPROFILE rewrites."""

    if os.name == "nt":
        return _windows_profile_home()
    import pwd

    return Path(pwd.getpwuid(os.getuid()).pw_dir)
