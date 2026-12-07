"""Importing this registers every background job with the worker."""

from __future__ import annotations

from . import access, billing, deliveries, events, mailout, sessions
from .worker import JOBS

__all__ = ["JOBS", "access", "billing", "deliveries", "events", "mailout", "sessions"]
