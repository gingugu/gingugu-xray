"""Calls inside a macro invocation's arguments.

tree-sitter-rust parses a macro's body as a *token tree*: ``println!("{}", f())``
holds an identifier ``f`` followed by a parenthesised group, not a call
expression. So the ordinary walk saw no call there at all, and Rust code leans
on macros for logging, assertions, formatting and async plumbing.

``calls`` reads the token tree for the three shapes a call can take, and gives
back the same records the walk makes from real call expressions:

- ``name(...)``                 -> form "n"
- ``a::b::name(...)``           -> form "p" (``Self`` replaced by the impl's type)
- ``value.name(...)``           -> form "a" on a bare name, "s" on ``self``

A macro that *is* a query (``sqlx::query!`` and its family) is also recorded as
the call of that name, so the catalogue can list it as a database sink.

**A lower bound.** Not recovered: a turbofish call (``f::<T>(x)``), a call on
another call's result or on a field (``a.b.c()``, ``f().g()``), and whatever a
macro *builds* from its arguments rather than passes through. A name directly
after ``fn`` is a definition, a name followed by ``!`` is another macro (read in
turn), and the body of a ``macro_rules!`` written inside the arguments is a
template: none of those is a call.
"""

from __future__ import annotations

from ..surface_orm_rs import MACROS
from .rust_walk import MAX_SEGMENTS, segments, txt

MAX_DEPTH = 32
_OPEN = ("(", "[", "{")
_HEADS = ("identifier", "self", "crate", "super")


def _line(n) -> int:
    return n.start_point[0] + 1


def _path(tokens: list, at: int, owner: str | None) -> list[str] | None:
    """The ``a::b`` in front of the name at ``at`` (``tokens[at - 1]`` is ``::``)."""
    segs: list[str] = []
    i = at - 1
    while i >= 1 and tokens[i].type == "::" and tokens[i - 1].type in _HEADS:
        segs.append(txt(tokens[i - 1]))
        i -= 2
        if len(segs) > MAX_SEGMENTS:
            return None
    segs.reverse()
    if not segs or (i >= 0 and tokens[i].type in ("::", ".", ">")):
        return None  # a turbofish or a path hanging off an expression
    if segs[0] == "Self":
        return [owner, *segs[1:]] if owner else None
    return segs


def _call(tokens: list, i: int, scope: str, owner: str | None) -> list | None:
    """The record for ``tokens[i]``, a name followed by a parenthesised group."""
    name, line = txt(tokens[i]), _line(tokens[i])
    before = tokens[i - 1].type if i else ""
    if before == "fn":
        return None  # a definition written inside the macro
    if before == ".":
        value = tokens[i - 2] if i >= 2 else None
        hung = i >= 3 and tokens[i - 3].type in (".", "::")
        if value is None or hung:
            return None
        if value.type == "self":
            return [scope, "s", owner, name, line] if owner else None
        return [scope, "a", txt(value), name, line] if value.type == "identifier" else None
    if before == "::":
        segs = _path(tokens, i, owner)
        return [scope, "p", ".".join(segs), name, line] if segs else None
    return [scope, "n", name, "", line]


def calls(macro, scope: str, owner: str | None) -> list[list]:
    """Call records for every call shape in ``macro``'s token trees."""
    found: list[list] = []
    named = segments(macro.child_by_field_name("macro"))
    if named and named[-1] in MACROS:  # sqlx::query!(..) runs a query: the call `sqlx.query`
        head = [scope, "p", ".".join(named[:-1]), named[-1], _line(macro)]
        found.append(head if len(named) > 1 else [scope, "n", named[-1], "", _line(macro)])
    stack = [(c, 0) for c in macro.children if c.type == "token_tree"]
    while stack:
        tree, depth = stack.pop()
        tokens = tree.children
        skip = -1
        for i, tok in enumerate(tokens):
            if i <= skip:
                continue
            if tok.type == "identifier" and txt(tok) == "macro_rules":
                skip = i + 3  # `macro_rules ! name { ... }`: a template, not code that runs
                continue
            if tok.type != "token_tree":
                continue
            if depth < MAX_DEPTH:
                stack.append((tok, depth + 1))
            opener = tok.children[0].type if tok.children else ""
            head = tokens[i - 1] if i else None
            if opener != "(" or head is None or head.type != "identifier":
                continue  # `name!(..)` has `!` in front; `[..]` and `{..}` are no call
            rec = _call(tokens, i - 1, scope, owner)
            if rec is not None:
                found.append(rec)
    return found
