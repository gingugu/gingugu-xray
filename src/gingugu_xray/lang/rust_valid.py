"""The shape check for the Rust walk's records: the parse cache is untrusted.

Every name here can end up in a path or in the agent's context, so every one must
be a plain identifier (or one of the three path keywords).
"""

from __future__ import annotations

from ..surface_records import KEYS
from ..surface_records import valid as surface_valid
from ..symbols_shape import is_qual
from .rust_shapes_walk import valid_chain, valid_field
from .rust_symbols_walk import valid_call
from .rust_walk import MAX_DEPTH, MAX_SEGMENTS, ident

_KEYWORDS = ("crate", "self", "super")
MAX_ATTR = 512
_KEYS = {"mods", "inlines", "uses", "main", "dropped", "err", "sym"}
_KINDS = ("function", "method", "class")
_SYM = {"defs", "homes", "calls", "types", "results", "impls", "traits", "other", *KEYS}
_SYM |= {"chains", "fields"}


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
        and len(r) == 5
        and r[4] in ("pub", "crate", "")
        and _inline(r[0])
        and isinstance(r[1], list)
        and 0 < len(r[1]) <= MAX_SEGMENTS
        and all(isinstance(s, str) and (s in _KEYWORDS or ident(s)) for s in r[1])
        and (r[2] in ("", "_") or ident(r[2]))
        and isinstance(r[3], bool)
    )


def _count(v: object) -> bool:
    return isinstance(v, int) and not isinstance(v, bool) and v >= 0


def _def(r: object) -> bool:
    ok = isinstance(r, list) and len(r) == 4 and is_qual(r[0]) and isinstance(r[1], str)
    return ok and r[1] in _KINDS and _count(r[2]) and _count(r[3])


def _type(r: object) -> bool:
    if not (isinstance(r, list) and len(r) == 5 and is_qual(r[0], module_ok=True) and ident(r[1])):
        return False
    if r[2] == "?":
        return r[3] == "" and r[4] == ""
    if r[2] == "t":
        return is_qual(r[3]) and r[4] == ""
    return r[2] == "c" and (r[3] == "" or is_qual(r[3])) and ident(r[4])


def _pair(r: object) -> bool:
    return isinstance(r, list) and len(r) == 2 and is_qual(r[0])


def _home(r: object) -> bool:
    return _pair(r) and _inline(r[1])


def _result(r: object) -> bool:
    return _pair(r) and is_qual(r[1])


def _impl(r: object) -> bool:
    ok = isinstance(r, list) and len(r) == 3 and is_qual(r[0])
    return ok and ident(r[1]) and _inline(r[2])


def _trait(r: object) -> bool:
    ok = _pair(r) and isinstance(r[1], list) and len(r[1]) <= 256
    return ok and all(ident(m) for m in r[1])


_CHECKS = {
    "defs": _def,
    "homes": _home,
    "calls": valid_call,
    "types": _type,
    "results": _result,
    "impls": _impl,
    "traits": _trait,
    "chains": valid_chain,
    "fields": valid_field,
}


def _symbols(s: object) -> bool:
    if not isinstance(s, dict) or set(s) != _SYM or not _count(s["other"]):
        return False
    if not all(isinstance(s[k], list) and all(map(check, s[k])) for k, check in _CHECKS.items()):
        return False
    return surface_valid(s, "rust")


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
    if not (inlines_ok and all(map(_mod, raw["mods"])) and all(map(_use, raw["uses"]))):
        return False
    return _symbols(raw["sym"])
