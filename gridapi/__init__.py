"""GridAPI — official Python client for the GridAPI optimization service."""

from .client import GridClient, GridClientError

__version__ = "0.9.2"

__all__ = ["GridClient", "GridClientError", "__version__"]
