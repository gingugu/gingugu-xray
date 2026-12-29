"""The shape check for the Rust walk's records: the parse cache is untrusted.

Every name here can end up in a path or in the agent's context, so every one must
be a plain identifier (or one of the three path keywords).
"""

from __future__ import annotations

from .rust_walk import MAX_DEPTH, MAX_SEGMENTS, ident

_KEYWORDS = ("crate", "self", "super")
MAX_ATTR = 512
_KEYS = {"mods", "inlines", "uses", "main", "dropped", "err"}


def _inline(v: object) -> bool:
    return isinstance(v, list) and len(v) <= MAX_DEPTH and all(ident(s) for s in v)


def _mod(r: object) -> bool:
    return (
        isinstance(r, list)
        and len(r) == 3
        and _inline(r[0])
        and ident(r[1])
        and isinstance(r[2], str)
        and len(r[2]) <= MAX_ATTR
        and r[2].isprintable()
    )


def _use(r: object) -> bool:
    return (
        isinstance(r, list)
        and len(r) == 4
        and _inline(r[0])
        and isinstance(r[1], list)
        and 0 < len(r[1]) <= MAX_SEGMENTS
        and all(isinstance(s, str) and (s in _KEYWORDS or ident(s)) for s in r[1])
        and (r[2] in ("", "_") or ident(r[2]))
        and isinstance(r[3], bool)
    )


def valid(raw: object) -> bool:
    """Whether ``raw`` has exactly the shape ``RustAdapter.parse`` returns."""
    if not isinstance(raw, dict) or set(raw) != _KEYS:
        return False
    if not (isinstance(raw["main"], bool) and isinstance(raw["err"], bool)):
        return False
    if not (isinstance(raw["dropped"], int) and not isinstance(raw["dropped"], bool)):
        return False
    lists = (raw["mods"], raw["inlines"], raw["uses"])
    if not all(isinstance(v, list) for v in lists):
        return False
    inlines_ok = all(
        isinstance(r, list) and len(r) == 2 and _inline(r[0]) and ident(r[1])
        for r in raw["inlines"]
    )
    return inlines_ok and all(map(_mod, raw["mods"])) and all(map(_use, raw["uses"]))
