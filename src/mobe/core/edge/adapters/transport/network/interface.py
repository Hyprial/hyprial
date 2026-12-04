"""Proxy-aware HTTP access for daemon operations."""

from .proxy_route import url_opener

__all__ = ["url_opener"]
