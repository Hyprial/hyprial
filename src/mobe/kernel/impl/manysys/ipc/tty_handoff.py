"""One non-inheritable, read/write TTY on an already admitted local IPC connection."""

from array import array
from collections.abc import Iterator
from contextlib import contextmanager
import os
import socket


def supported(transport) -> bool:
    return (
        isinstance(transport, socket.socket)
        and transport.family == getattr(socket, "AF_UNIX", None)
        and transport.type == socket.SOCK_STREAM
        and hasattr(transport, "sendmsg")
        and hasattr(transport, "recvmsg")
        and hasattr(socket, "SCM_RIGHTS")
    )


def _validate(fd: int) -> None:
    import fcntl

    if not os.isatty(fd) or fcntl.fcntl(fd, fcntl.F_GETFL) & os.O_ACCMODE != os.O_RDWR:
        raise ValueError("handoff requires a read/write terminal")
    if os.path.basename(os.ttyname(fd)) == "ptmx":
        raise ValueError("handoff requires a terminal, not its master")


@contextmanager
def send_tty(transport, fd: int) -> Iterator[None]:
    if not supported(transport):
        raise NotImplementedError("local transport cannot transfer a terminal")
    import termios

    _validate(fd)
    mode = termios.tcgetattr(fd)
    try:
        sent = transport.sendmsg(
            [b"T"], [(socket.SOL_SOCKET, socket.SCM_RIGHTS, array("i", [fd]))]
        )
        if sent != 1:
            raise BrokenPipeError("local terminal handoff failed")
        yield
    finally:
        termios.tcsetattr(fd, termios.TCSANOW, mode)


@contextmanager
def receive_tty(transport) -> Iterator[int]:
    if not supported(transport):
        raise NotImplementedError("local transport cannot transfer a terminal")
    import termios

    fds = array("i")
    data, anc, flags, _ = transport.recvmsg(
        1, socket.CMSG_SPACE(fds.itemsize), getattr(socket, "MSG_CMSG_CLOEXEC", 0)
    )
    try:
        for level, kind, payload in anc:
            if level == socket.SOL_SOCKET and kind == socket.SCM_RIGHTS:
                fds.frombytes(payload[: len(payload) // fds.itemsize * fds.itemsize])
        if data != b"T" or flags & socket.MSG_CTRUNC or len(fds) != 1:
            raise ValueError("expected exactly one terminal descriptor")
        fd = fds[0]
        os.set_inheritable(fd, False)
        _validate(fd)
        mode = termios.tcgetattr(fd)
        try:
            yield fd
        finally:
            termios.tcsetattr(fd, termios.TCSANOW, mode)
    finally:
        for fd in fds:
            os.close(fd)
