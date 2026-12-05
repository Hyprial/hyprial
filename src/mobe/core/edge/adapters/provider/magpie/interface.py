"""Public construction interface for the application composition root."""

from .accounts import MagpieAccounts
from .admin import MagpieManagement
from .service import MagpieProvider

__all__ = ["MagpieAccounts", "MagpieManagement", "MagpieProvider"]
