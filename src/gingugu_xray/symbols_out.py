"""A method call on a value that came from another package, for ``beyond``.

``c = Client(url); c.send()`` and ``c = make(); c.send()`` are how a package is
mostly used, and neither names the package at the call: the receiver is a local.
The linker's typed receivers (``symbols_ext``) know what ``c`` is, so the call can
still be handed over as an out-call:

- the receiver is an instance of an external class (constructed, annotated, a
  typed field): ``(<class import path>, <method>)``;
- the receiver was made by a call to an external function, or by a method of an
  object of an external class: ``(<import path>, "return.<method>")`` /
  ``(<class>, "<maker>.return.<method>")``; the checkout that provides it knows
  what each returns (``Symbols.aliases``, key ``<callable>.return``);
- the receiver is a field holding such an object (``self.client.send()``,
  ``c.inner.run()``), or the method is inherited from a base class of another
  package (``self.ping()`` in ``class Mine(pkg.Base)``).

The second part is a member path the providing checkout reads left to right.
"""

from __future__ import annotations

MODULE = "<module>"
RETURN = "return"  # the alias key suffix for what a function returns; never a real name
# The item of a call that lands in a package the linker can name while it cannot name
# what in it is called (a long chain, a value of unknown type that came from the
# package). No reader finds a definition for it, so it is never followed and always
# counted: "unresolved" when the package was read, "not followed" when it was not.
OPAQUE = "?"


MAX_STEPS = 6  # how far back a value is traced through the calls and fields that made it


def _made_by(linker, rel: str, caller: str, var: str, types: dict, binds: dict, depth: int = 0):
    """``(spec, steps)`` when ``var`` holds something that came out of another package:
    what a function of it returned, a field of one of its objects, what a method of
    one returned - each step traced back through the variables that made it."""
    ext = linker.ext
    if depth > MAX_STEPS:
        return None
    for scope in linker._scopes(rel, caller):
        made = ext.made.get((rel, scope or MODULE, var))
        if made is None:
            continue
        form, x, y = made[3], made[4], made[5]
        s = scope or MODULE
        if form in ("n", "a"):
            maker = [s, form, x, y, 0]
            if linker._call(rel, maker, types, binds) == "external":
                spec = linker._ext_name(maker, binds)
                return (spec, [RETURN]) if spec else None
        if form not in ("a", "d"):
            return None
        step = [y, RETURN] if form == "a" else [y]  # a method's result, or a field
        own = x in ("self", "cls")
        holder = ext.this(rel, s) if own else ext.var_type(rel, s, x, types, binds)
        if holder is not None and holder[0] == "ext":
            return holder[1], step
        if holder is not None and form == "d":  # a field of a repo class holding such an object
            held = ext._field(holder, y)
            return (held[1], []) if held is not None and held[0] == "ext" else None
        before = _made_by(linker, rel, s, x, types, binds, depth + 1) if holder is None else None
        return (before[0], [*before[1], *step]) if before else None
    return None


def _path(*steps: str) -> str:
    return ".".join(s for s in steps if s)


def _from_a_base(linker, rel: str, cls: str, method: str) -> tuple[str, str] | None:
    """``self.method()`` that no repo class defines: the first base from another
    package in the class's line gets it (``class Mine(pkg.Base)``)."""
    for path, qual in linker.h.mro(rel, cls):
        for base in linker.h.bases_of(path, qual):
            dotted = linker.ext._ext_base(path, qual, base)
            if dotted:
                return dotted, method
    return None


def member(linker, rel: str, rec: list, types: dict, binds: dict) -> tuple[str, str] | None:
    """``(spec, member path)`` for call ``rec`` when its receiver came from another
    package. A member path is read left to right by the package's own reader: a
    field, a method, or ``return`` for "what the thing before it returns"."""
    caller, form, x, y = rec[0], rec[1], rec[2], rec[3]
    ext = linker.ext
    if form == "s":  # self.y()
        return _from_a_base(linker, rel, x, y) if y.isidentifier() else None
    if form in ("t", "f"):  # self.f.m() / v.f.m()
        field, _, method = y.partition(".")
        if not (field.isidentifier() and method.isidentifier()):
            return None
        holder = ("sym", rel, x) if form == "t" else ext.var_type(rel, caller, x, types, binds)
        if holder is not None and holder[0] == "ext":
            return holder[1], f"{field}.{method}"  # a field of the package's own class
        recv = ext._field(holder, field)
        if recv is not None and recv[0] == "ext":
            return recv[1], method
        made = _made_by(linker, rel, caller, x, types, binds) if holder is None else None
        return (made[0], _path(*made[1], field, method)) if made else None
    if form != "a" or not y.isidentifier():
        return None
    recv = ext.var_type(rel, caller, x, types, binds)
    if recv is not None:
        return (recv[1], y) if recv[0] == "ext" else None
    made = _made_by(linker, rel, caller, x, types, binds)
    return (made[0], _path(*made[1], y)) if made else None
