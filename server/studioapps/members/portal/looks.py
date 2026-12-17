"""How the member area looks to each member: their own light or dark, background and colour.

The colours are worked out in the browser by static/look.js, the same sums as StudioHub's
Appearance. Here are only the choices, for the account page, and the check on what's saved.
Groups keeps the same list, so a look chosen in one app means the same in the other.

A look is kept packed as `mode.light.dark.accent.at`: e.g. `dark.linen.charcoal.2d9cdb.sz2k1c`,
where `accent` is six hex digits or `app` (the business's own colour) and `at` is when it was
chosen (seconds, base 36), so the newest of the browser's copy and this one wins.
"""

from __future__ import annotations

import re
import time

COOKIE = "member_look"
PATTERN = re.compile(
    r"^(light|dark|system)\.(linen|white|mist)\.(navy|charcoal|black)\.(app|[0-9a-f]{6})\.[0-9a-z]{1,10}$"
)

MODES = [("light", "Light"), ("dark", "Dark"), ("system", "Match my device")]
# (id, name, background, text): drawn as the swatch itself.
BACKGROUNDS = {
    "light": [("linen", "Linen", "#f1ece2", "#2f2a22"), ("white", "White", "#f7f7f8", "#22252b"), ("mist", "Mist", "#e6ecf2", "#212b36")],
    "dark": [("navy", "Navy", "#172338", "#e9eef8"), ("charcoal", "Charcoal", "#1e1f22", "#ededee"), ("black", "Black", "#0b0c0e", "#ececee")],
}  # fmt: skip
ACCENTS = [
    ("d64541", "Red"), ("f58220", "Orange"), ("e5a50a", "Amber"), ("2e8b57", "Green"), ("1f8a8a", "Teal"), ("2d9cdb", "Sky"),
    ("4768da", "Blue"), ("5b4fcf", "Indigo"), ("8e44ad", "Purple"), ("d6478f", "Pink"), ("a34d26", "Rust"), ("5d6b7e", "Slate"),
]  # fmt: skip


def valid(look: str) -> bool:
    return bool(PATTERN.match(look))


def chosen(look: str) -> dict[str, str]:
    """A saved look as the account page's choices (the standard look if none)."""
    mode, light, dark, accent = look.split(".")[:4] if valid(look) else ["system", "linen", "navy", "app"]
    named = accent == "app" or any(hex == accent for hex, _ in ACCENTS)
    return {"mode": mode, "light": light, "dark": dark, "accent": accent, "custom": "" if named else accent}


def stamp() -> str:
    """Now, in seconds, base 36: when a look was chosen."""
    n, out = int(time.time()), ""
    while n:
        n, r = divmod(n, 36)
        out = "0123456789abcdefghijklmnopqrstuvwxyz"[r] + out
    return out or "0"
