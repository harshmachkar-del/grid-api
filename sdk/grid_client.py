"""Backward-compatible import path for the GridAPI Python SDK.

Prefer ``from gridapi import GridClient`` in new code.
"""

from gridapi.client import GridClient, GridClientError

__all__ = ["GridClient", "GridClientError"]
