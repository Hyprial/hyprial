"""mobe Python implementation."""

from importlib.metadata import PackageNotFoundError, version


try:
    __version__ = version("mobe")
except PackageNotFoundError:  # Source-only imports have no distribution metadata.
    __version__ = "0+unknown"
