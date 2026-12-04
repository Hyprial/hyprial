"""Extract a teleport bundle tar into a fresh directory, validating every member.

Decisions:

- ``tarfile.extractall`` is never used.  Each member is checked before a byte
  is written: only regular files, relative names without empty, ``.`` or
  ``..`` components, no duplicates, and the running sum of declared sizes must
  stay within ``total``.
- Files are created with ``O_EXCL | O_NOFOLLOW`` and their mode is set with
  ``chmod`` so the process umask cannot change it; only permission bits
  (0777) are restored, never setuid/setgid/sticky.  Directories are 0700.
- ``dest`` must not exist.  Any rejection removes the ``dest`` this call
  created and raises the caller's invalid-stream exception; I/O errors unrelated to
  the stream content also clean up but propagate unchanged.
"""

from __future__ import annotations

import os
import shutil
import tarfile
from collections.abc import Callable
from pathlib import Path, PurePosixPath

from mobe.kernel import harden_private_path

_COPY = 1 << 20
_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)


def _safe_parts(name: str, invalid_stream: Callable[[str], Exception]) -> tuple[str, ...]:
    if not name or "\x00" in name or "\\" in name or name.startswith("/"):
        raise invalid_stream(f"unsafe member name: {name!r}")
    parts = PurePosixPath(name).parts
    if name.endswith("/") or any(part in ("", ".", "..") for part in name.split("/")):
        raise invalid_stream(f"unsafe member name: {name!r}")
    return parts


def _make_dirs(
    dest: Path, parts: tuple[str, ...], invalid_stream: Callable[[str], Exception]
) -> Path:
    current = dest
    for part in parts[:-1]:
        current = current / part
        try:
            os.mkdir(current, 0o700)
        except FileExistsError:
            if current.is_symlink() or not current.is_dir():
                raise invalid_stream(f"member path collides with a file: {current.name!r}")
        else:
            harden_private_path(current, mode=0o700)
    return current / parts[-1]


def _write_member(
    archive: tarfile.TarFile,
    member: tarfile.TarInfo,
    path: Path,
    invalid_stream: Callable[[str], Exception],
) -> None:
    source = archive.extractfile(member)
    if source is None:
        raise invalid_stream(f"unreadable member: {member.name!r}")
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | _NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as out:
        written = 0
        while block := source.read(_COPY):
            out.write(block)
            written += len(block)
        if written != member.size:
            raise invalid_stream(f"short member: {member.name!r}")
        out.flush()
        os.fsync(out.fileno())
    os.chmod(path, member.mode & 0o777)


def _extract(
    source: Path, dest: Path, total: int, invalid_stream: Callable[[str], Exception]
) -> None:
    seen: set[str] = set()
    used = 0
    with tarfile.open(source, "r:") as archive:
        for member in archive:
            if not member.isreg():
                raise invalid_stream(f"member is not a regular file: {member.name!r}")
            parts = _safe_parts(member.name, invalid_stream)
            key = "/".join(parts)
            if key in seen:
                raise invalid_stream(f"duplicate member: {member.name!r}")
            used += member.size
            if used > total:
                raise invalid_stream("stream holds more bytes than declared total")
            path = _make_dirs(dest, parts, invalid_stream)
            seen.add(key)
            _write_member(archive, member, path, invalid_stream)
    if not seen:
        raise invalid_stream("stream holds no members")


def unpack_stream(
    path: os.PathLike[str] | str,
    dest: os.PathLike[str] | str,
    *,
    total: int,
    invalid_stream: Callable[[str], Exception],
) -> None:
    source = Path(path)
    target = Path(dest)
    os.mkdir(target, 0o700)
    harden_private_path(target, mode=0o700)
    try:
        _extract(source, target, total, invalid_stream)
    except (tarfile.TarError, EOFError, FileExistsError, NotADirectoryError, IsADirectoryError) as exc:
        shutil.rmtree(target, ignore_errors=True)
        raise invalid_stream(f"invalid stream: {exc}") from exc
    except BaseException:
        shutil.rmtree(target, ignore_errors=True)
        raise
