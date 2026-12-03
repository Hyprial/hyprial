from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from threading import Barrier, Event


class ScanWindow:
    """Synchronize two scan callers while their first dispatch effect is in flight."""

    def __init__(self) -> None:
        self.admissions = Barrier(2)
        self.entered = Event()
        self.finished = Event()
        self._release = Event()

    def hold_dispatch(self, accepted: bool) -> bool:
        self.entered.set()
        try:
            return self._release.wait(10) and accepted
        finally:
            self.finished.set()

    @contextmanager
    def after_both_scans(self, scan: Callable[[], object]) -> Iterator[None]:
        with ThreadPoolExecutor(max_workers=2) as pool:
            try:
                scans = [pool.submit(scan) for _ in range(2)]
                for result in scans:
                    result.result(timeout=5)
                yield
            finally:
                self._release.set()
