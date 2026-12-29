"""A method call on a value that came from another package, for ``beyond``.

``c = Client(url); c.send()`` and ``c = make(); c.send()`` are how a package is
mostly used, and neither names the package at the call: the receiver is a local.
The linker's typed receivers (``symbols_ext``) know what ``c`` is, so the call can
still be handed over as an out-call:

- the receiver is an instance of an external class (constructed, annotated, a
  typed field): ``(<class import path>, <method>)``;
- the receiver was made by a call to an external function: ``(<function import
  path>, <method>)``; the checkout that provides it knows what it returns
  (``Symbols.aliases``, key ``<function>.return``).

In both, the second part is a member of what the first part is or returns.
"""

from __future__ import annotations

MODULE = "<module>"
RETURN = "return"  # the alias key suffix for what a function returns; never a real name
# The item of a call that lands in a package the linker can name while it cannot name
# what in it is called (a long chain, a value of unknown type that came from the
# package). No reader finds a definition for it, so it is never followed and always
# counted: "unresolved" when the package was read, "not followed" when it was not.
OPAQUE = "?"


def member(linker, rel: str, rec: list, types: dict, binds: dict) -> tuple[str, str] | None:
    """``(spec, member)`` for call ``rec`` when its receiver came from another package."""
    caller, form, x, y = rec[0], rec[1], rec[2], rec[3]
    if form != "a" or not y.isidentifier():
        return None
    recv = linker.ext.var_type(rel, caller, x, types, binds)
    if recv is not None:
        return (recv[1], y) if recv[0] == "ext" else None
    for scope in linker._scopes(rel, caller):
        made = linker.ext.made.get((rel, scope or MODULE, x))
        if made is None:
            continue
        maker = [scope or MODULE, made[3], made[4], made[5], rec[4]]
        if made[3] in ("n", "a") and linker._call(rel, maker, types, binds) == "external":
            spec = linker._ext_name(maker, binds)
            return (spec, y) if spec else None
        return None
    return None
