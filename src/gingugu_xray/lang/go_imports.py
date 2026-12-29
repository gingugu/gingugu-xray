"""What a Go file calls each package it imports.

An import with an alias says so, and a package of the repo is called what its
``package`` clause says. For a package from another module neither is in hand: Go
names it by a clause the linker cannot read. Its last path segment is the usual
answer (past a ``/vN`` major version) and stays the default here.

Where that default is wrong the calls through it used to carry no import at all,
so nothing could say they leave the repo. ``names`` also offers what such a path
is commonly called - ``gopkg.in/yaml.v3`` is ``yaml``, ``github.com/mattn/go-sqlite3``
is ``sqlite3``, ``github.com/nats-io/nats.go`` is ``nats`` - and binds one of them
only when the file really uses it as a qualifier, nothing in the package or the
file already answers to it, and exactly one import offers it.

Still unbound: a package whose name has nothing to do with its path, and a dot
import, whose names are used bare.
"""

from __future__ import annotations

import re

_VERSION = re.compile(r"v\d+")
_DOT_VERSION = re.compile(r"\.v\d+$")
_IDENT = re.compile(r"[A-Za-z_]\w*")
_QUALIFIED = (("calls", 2), ("chains", 2), ("kcalls", 2), ("deeps", 2), ("fields", 2))


def default_name(path: str) -> str:
    """What an import is called when no alias and no in-repo clause says: the last
    segment, past a ``/vN`` major-version suffix."""
    parts = path.split("/")
    return parts[-2] if len(parts) > 1 and _VERSION.fullmatch(parts[-1]) else parts[-1]


def candidates(path: str) -> set[str]:
    """The other names a package at ``path`` commonly has."""
    base = default_name(path)
    found = {base}
    for _ in range(3):  # the rewrites stack: ``go-yaml.v3`` is ``yaml``
        for name in list(found):
            found.add(_DOT_VERSION.sub("", name))
            found.add(name.removesuffix(".go"))
            found.add(name.removeprefix("go-").removeprefix("go."))
            found.add(name.removesuffix("-go"))
            found.add(name.replace("-", ""))
            found.add(name.replace("-", "_"))
    return {n for n in found if n != base and _IDENT.fullmatch(n)}


def _used(raw: dict) -> set[str]:
    """Every name the file uses as a qualifier: ``x`` of ``x.f()``, ``x.T``..."""
    used = {r[at] for key, at in _QUALIFIED for r in raw.get(key, ())}
    used.update(t[3] for t in raw.get("types", ()) if t[2] != "?")
    used.update(r[1] for r in raw.get("results", ()))
    return used - {""}


def names(raw: dict, clause: dict[str, str], taken: set[str]) -> dict[str, str]:
    """name -> import path for one file. ``clause`` gives the declared name of the
    repo's own packages; ``taken`` holds the package's own top-level names, which
    an import guessed at must never hide."""
    out: dict[str, str] = {}
    offers: dict[str, set[str]] = {}
    for alias, path in raw["binds"]:
        if alias in ("_", "."):
            continue
        out[alias or clause.get(path) or default_name(path)] = path
        if not alias and path not in clause:
            for name in candidates(path):
                offers.setdefault(name, set()).add(path)
    if offers:
        used = _used(raw)
        for name, paths in offers.items():
            if len(paths) == 1 and name in used and name not in out and name not in taken:
                out[name] = next(iter(paths))
    return out
