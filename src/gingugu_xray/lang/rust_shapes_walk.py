"""Walk records for a receiver that is not a bare name, and what types them.

- chain: ``[scope, root, x, y, steps, method, line]`` - a method call on a field or
  on another call's result. ``root`` is "v" (the variable ``x``), "s" (``self``; ``x``
  the impl's type), "n" (the call ``x()``) or "p" (the path call ``x::y()``, ``x``
  dotted). ``steps`` lead from the root to the receiver: ``["f", name]`` a field,
  ``["m", name]`` a method called on the way. ``make().engine.run()`` is root "n"
  ``make``, steps ``[["f", "engine"]]``, method ``run``.
- field: ``[type, field, path]`` - a named field of a struct and the dotted path of
  its declared type, through references and the wrapper types.
- ``generics``: a function's type parameters with a trait bound (``T: Runner``, or
  in a ``where`` clause) and the dotted path of the first bound: a parameter of
  type ``T`` is then a value of that trait, and its methods reach the implementers.
"""

from __future__ import annotations

from ..symbols_shape import is_qual
from .rust_walk import ident, segments, txt

MAX_STEPS = 6
_ROOTS = ("v", "s", "n", "p")
_KEYWORDS = ("crate", "self", "super")
_THROUGH = (
    "try_expression",
    "await_expression",
    "parenthesized_expression",
    "reference_expression",
)


def _line(n) -> int:
    return n.start_point[0] + 1


def _inner(node):
    while node is not None and node.type in _THROUGH:
        node = next(iter(node.named_children), None)
    return node


def chain(call, scope: str, owner: str | None) -> list | None:
    """The chain record of ``call``, or None when its callee is not that shape."""
    fn = call.child_by_field_name("function")
    if fn is None or fn.type != "field_expression":
        return None
    method, steps = txt(fn.child_by_field_name("field")), []
    node = _inner(fn.child_by_field_name("value"))
    root: tuple[str, str, str] | None = None
    while node is not None and len(steps) <= MAX_STEPS:
        t = node.type
        if t == "field_expression":
            steps.insert(0, ["f", txt(node.child_by_field_name("field"))])
            node = _inner(node.child_by_field_name("value"))
            continue
        if t == "call_expression":
            callee = node.child_by_field_name("function")
            if callee is not None and callee.type == "generic_function":
                callee = callee.child_by_field_name("function")
            if callee is not None and callee.type == "field_expression":
                steps.insert(0, ["m", txt(callee.child_by_field_name("field"))])
                node = _inner(callee.child_by_field_name("value"))
                continue
            if callee is not None and callee.type == "identifier":
                root = ("n", txt(callee), "")
            elif callee is not None and callee.type == "scoped_identifier":
                segs = segments(callee)
                if segs and segs[0] == "Self":
                    segs = [owner, *segs[1:]] if owner else None
                root = ("p", ".".join(segs[:-1]), segs[-1]) if segs and len(segs) > 1 else None
        elif t == "identifier":
            root = ("v", txt(node), "")
        elif t == "self" and owner:
            root = ("s", owner, "")
        break
    if root is None or (not steps and root[0] in ("v", "s")):
        return None  # nothing to chain through: the plain forms cover it
    rec = [scope, root[0], root[1], root[2], steps, method, _line(call)]
    return rec if valid_chain(rec) else None


def valid_chain(r: object) -> bool:
    if not (isinstance(r, list) and len(r) == 7 and r[1] in _ROOTS):
        return False
    if not (is_qual(r[0], module_ok=True) and is_qual(r[2]) and ident(r[5])):
        return False
    if not (isinstance(r[6], int) and not isinstance(r[6], bool) and r[6] >= 0):
        return False
    if not (r[3] == "" if r[1] != "p" else ident(r[3]) and r[3] not in _KEYWORDS):
        return False
    steps = r[4]
    return (
        isinstance(steps, list)
        and len(steps) <= MAX_STEPS
        and all(
            isinstance(s, list) and len(s) == 2 and s[0] in ("f", "m") and ident(s[1])
            for s in steps
        )
    )


def fields(struct, qual: str, type_path) -> list[list]:
    """``[qual, field, path]`` for each named field of ``struct`` with a nameable type."""
    body = struct.child_by_field_name("body")
    out: list[list] = []
    if body is None or body.type != "field_declaration_list":
        return out
    for child in body.named_children:
        if child.type != "field_declaration":
            continue
        name = txt(child.child_by_field_name("name"))
        path = type_path(child.child_by_field_name("type"), qual.rpartition(".")[2])
        if ident(name) and path and is_qual(path) and len(out) < 256:
            out.append([qual, name, path])
    return out


def valid_field(r: object) -> bool:
    return isinstance(r, list) and len(r) == 3 and is_qual(r[0]) and ident(r[1]) and is_qual(r[2])


def generics(fn, type_path, owner: str | None) -> dict[str, str]:
    """A function's bounded type parameters: name -> the dotted path of its first bound."""
    found: dict[str, str] = {}

    def bound(name: str, bounds) -> None:
        if not ident(name) or bounds is None or name in found:
            return
        for b in bounds.named_children:
            path = type_path(b, owner) if b.type != "lifetime" else None
            if path and is_qual(path):
                found[name] = path
                return

    params = fn.child_by_field_name("type_parameters")
    for p in params.named_children if params is not None else ():
        if p.type in ("type_parameter", "constrained_type_parameter"):
            name = p.child_by_field_name("name") or p.child_by_field_name("left")
            bound(txt(name) if name is not None else "", p.child_by_field_name("bounds"))
    where = next((c for c in fn.children if c.type == "where_clause"), None)
    for pred in where.named_children if where is not None else ():
        if pred.type == "where_predicate":
            left = pred.child_by_field_name("left")
            bound(txt(left) if left is not None else "", pred.child_by_field_name("bounds"))
    return found
