"""GridAPI — official Python client for the GridAPI optimization service."""

from .client import GridClient, GridClientError

__version__ = "1.0.0"

__all__ = ["GridClient", "GridClientError", "__version__"]
