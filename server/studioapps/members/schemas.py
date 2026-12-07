"""Shared request-model pieces and validation rules."""

from __future__ import annotations

import re
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

_TAG = re.compile(r"^[a-z0-9][a-z0-9 _&/.-]{0,49}$")
_DIGITS = re.compile(r"\D+")


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


def normalise_email(email: str) -> str:
    return email.strip().lower()


def phone_digits(phone: str) -> str:
    """Digits only, keeping a leading + as 00 so +61 and 0061 match."""
    cleaned = phone.strip()
    digits = _DIGITS.sub("", cleaned)
    return ("00" + digits) if cleaned.startswith("+") else digits


def normalise_tag(tag: str) -> str:
    cleaned = " ".join(tag.strip().lower().split())
    if not _TAG.match(cleaned):
        raise ValueError(f"Invalid tag {tag!r}: use 1-50 letters, digits, spaces or - _ & / .")
    return cleaned


Short = Annotated[str, Field(max_length=200)]
Medium = Annotated[str, Field(max_length=2000)]
Long = Annotated[str, Field(max_length=100_000)]
Label = Annotated[str, Field(max_length=40)]
