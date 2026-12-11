"""Dependency injection package."""

from app.configurations.database import get_db

__all__ = ["get_db"]
