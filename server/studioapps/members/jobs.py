"""Importing this registers every background job with the worker."""

from __future__ import annotations

from . import access, billing, mailout, sessions
from .worker import JOBS

__all__ = ["JOBS", "access", "billing", "mailout", "sessions"]
