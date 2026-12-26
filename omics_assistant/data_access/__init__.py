"""Read-only access to public research data."""

from .cbioportal import query_cbioportal

__all__ = ["query_cbioportal"]
