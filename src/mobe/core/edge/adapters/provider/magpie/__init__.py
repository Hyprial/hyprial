"""Magpie implementation selected by the application composition root."""

from .admin import MagpieManagement
from .service import MagpieProvider

__all__ = ["MagpieManagement", "MagpieProvider"]
