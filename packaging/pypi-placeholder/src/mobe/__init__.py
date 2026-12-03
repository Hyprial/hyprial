"""Placeholder for the mobe distribution on PyPI; it carries no product code."""

from __future__ import annotations

import sys

MESSAGE = (
    "mobe is not published on PyPI yet; this 0.0.0 release only reserves the name.\n"
    "Install mobe by following https://github.com/Hyprial/mobe\n"
)


def main() -> int:
    """Explain where to get mobe and fail, so scripts never mistake this for the product."""

    sys.stderr.write(MESSAGE)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
