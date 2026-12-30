"""X7d, Rust: the prefixes a router is nested under (``surface_records`` mounts).

Two ways a Rust route gets a prefix it does not spell itself:

- axum: ``parent.nest("/api", child)`` (and ``.merge(child)``, no prefix). The child
  is a call (``api()``, ``v1::routes()``: every router that function builds), a
  name bound in the function (``let admin = Router::new()...``), or a router
  written in place.
- actix-web: whatever is registered on a ``web::scope("/api")`` -
  ``.route("/list", ...)``, ``.service(handler)``, ``.service(web::scope("/v2")...)``.

``prefix_of`` gives the prefix one registering call already sits under *inside its
own expression*: the scope at the root of its receiver chain, and every ``nest``
or scope whose argument it is written in. ``mounts`` records what crosses an
expression - a nested function's routers, a named router, a handler registered as
a service - for the linker to compose across functions and files
(``surface_mounts``). Routers are told apart by function, and by the name a
``let`` gives one: two unnamed routers built in one function are one.

Not read: ``App::configure(f)`` and routers passed as arguments, ``Router::with_state``
wrappers that change nothing, warp filters.
"""

from __future__ import annotations

from .. import surface_records as rec
from .. import surface_route as sr
from .rust_surface_walk import _callee, args, literal
from .rust_walk import ident, segments, txt

ROUTER = "router"  # the unnamed routers a function builds, as one receiver
_MOUNTING = ("nest", "nest_service", "merge", "service")
MAX_CLIMB = 64


def _method(call) -> tuple[str, object] | None:
    """``(method name, receiver)`` of ``recv.name(...)``; None for any other call."""
    fn = _callee(call) if call.type == "call_expression" else None
    if fn is None or fn.type != "field_expression":
        return None
    return txt(fn.child_by_field_name("field")), fn.child_by_field_name("value")


def _scope_root(call) -> str:
    """The ``web::scope("/p")`` at the root of ``call``'s receiver chain, or ""."""
    node = call
    for _ in range(MAX_CLIMB):
        found = _method(node)
        if found is None:
            break
        node = found[1]
        if node is None or node.type != "call_expression":
            return ""
    if node is None or node.type != "call_expression":
        return ""
    segs = segments(_callee(node))
    lit = literal(next(iter(args(node)), None))
    return lit if segs and segs[-1] == "scope" and lit is not None else ""


def prefix_of(call) -> str:
    """The prefix ``call`` is registered under within its own expression."""
    prefix, node = _scope_root(call), call
    for _ in range(MAX_CLIMB):
        parent = node.parent
        if parent is None or parent.type in ("function_item", "let_declaration"):
            break
        if parent.type == "arguments" and parent.parent is not None:
            outer = parent.parent
            found = _method(outer)
            if found is not None and found[0] in _MOUNTING:
                given = args(outer)
                lit = literal(given[0]) if found[0].startswith("nest") and given else None
                if lit is not None:
                    prefix = sr.join(lit, prefix)
                prefix = sr.join(_scope_root(outer), prefix)
        node = parent
    return prefix


def recv_of(call) -> str:
    """The name a ``let`` gives the router ``call`` is part of; "" for none."""
    node = call
    for _ in range(MAX_CLIMB):
        parent = node.parent
        if parent is None or parent.type in ("function_item", "arguments", "closure_expression"):
            return ""
        if parent.type == "let_declaration":
            pattern = parent.child_by_field_name("pattern")
            while pattern is not None and pattern.type == "mut_pattern":
                pattern = next(iter(pattern.named_children), None)
            name = txt(pattern) if pattern is not None and pattern.type == "identifier" else ""
            return name if ident(name) else ""
        node = parent
    return ""


def _child(node) -> list[tuple[str, str, str]]:
    """``(form, x, y)`` for what is mounted: a name, or a call of a function."""
    while node is not None and node.type in ("reference_expression", "parenthesized_expression"):
        node = next(iter(node.named_children), None)
    if node is None:
        return []
    if node.type == "identifier":  # a router bound above, or a handler function
        return [("n", txt(node), ""), ("cn", txt(node), "")]
    target = _callee(node) if node.type == "call_expression" else node
    if target is not None and target.type == "identifier" and node.type == "call_expression":
        return [("cn", txt(target), "")]
    if target is not None and target.type == "scoped_identifier":
        segs = segments(target)
        if segs and len(segs) >= 2 and all(ident(s) for s in segs[-2:]):
            return [("ca", segs[-2], segs[-1])]
    return []


def mounts(call, scope: str) -> list[list]:
    """The mount records of one ``.nest`` / ``.merge`` / ``.service`` call."""
    found = _method(call)
    if found is None or found[0] not in _MOUNTING:
        return []
    given = args(call)
    nested = found[0].startswith("nest")
    if not given or (nested and len(given) < 2):
        return []
    lit = literal(given[0]) if nested else ""
    if lit is None:
        return []
    prefix = sr.clean(sr.join(prefix_of(call), lit)) if lit else sr.clean(prefix_of(call))
    parent = recv_of(call) or ROUTER
    out = [
        [scope, call.start_point[0] + 1, parent, prefix, form, x, y, 0]
        for form, x, y in _child(given[1] if nested else given[0])
    ]
    return [r for r in out if rec.is_mount(r)]
