"""What StudioHub's automations can ask Members to do."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from pydantic import BaseModel

ACTIONS: dict[str, tuple[type[BaseModel], Callable[..., dict[str, Any]]]] = {}
MANIFEST_ACTIONS: list[dict[str, Any]] = []
