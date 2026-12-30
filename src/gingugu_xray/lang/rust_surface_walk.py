"""X7d, Rust: the entry points and built queries one file shows (``surface_records``).

Pure helpers for ``rust_symbols_walk``; none recurses past a call chain.

Entries:

- ``fn main`` at the top of a file: label ``main``.
- A function under an attribute macro whose first argument is a route literal:
  ``#[get("/p")]`` (actix-web, rocket; also written ``#[actix_web::get("/p")]``).
  The label is the verb, the function is the handler.
- A method-router handed to ``.route``: axum ``.route("/p", get(list).post(create))``
  and actix ``.route("/p", web::get().to(list))`` or
  ``web::resource("/p").route(web::post().to(create))``. One entry per verb, labelled
  ``route.<verb>``; the handler is a name, a ``module::name`` path, or an inline closure.

A route carries the prefixes it is nested under (``rust_mount_walk``): a
``web::scope`` or ``.nest`` it is written inside, and across functions and files
through mount records. warp filters are not read.

``sql``: a query-running call (``surface_catalog.SQL_METHODS``) whose first argument
is built at runtime - ``format!``, a ``+`` concatenation, or a name bound to one.
"""

from __future__ import annotations

from .. import surface_catalog as cat
from .. import surface_route as sr
from .rust_walk import ident, segments, txt

VERBS = frozenset("get post put patch delete head options".split())
_SCOPED = ("resource", "scope")
_PEEL = ("reference_expression", "parenthesized_expression", "try_expression")


def _line(n) -> int:
    return n.start_point[0] + 1


def args(call) -> list:
    a = call.child_by_field_name("arguments")
    return [c for c in a.named_children if "comment" not in c.type] if a is not None else []


def literal(node) -> str | None:
    """The text of a plain string literal; None for anything else."""
    if node is None or node.type != "string_literal":
        return None
    parts = [c for c in node.named_children]
    if not parts:
        return ""
    return txt(parts[0]) if len(parts) == 1 and parts[0].type == "string_content" else None


def _callee(call):
    fn = call.child_by_field_name("function")
    if fn is not None and fn.type == "generic_function":
        fn = fn.child_by_field_name("function")
    return fn


def _entry(scope, label, form, x, y, node, route: str, span=(0, 0), recv: str = ""):
    rec = [scope, label, form, x, y, _line(node), *span, sr.method_of(label), sr.clean(route), recv]
    return rec


def main(node) -> list:
    return _entry("main", "main", "d", "main", "", node, "")


def decorated(qual: str, attrs: list, node) -> list[list]:
    """Entries a function's attribute macros make it: ``#[get("/p")]``."""
    out = []
    for attr in attrs:
        inner = next((c for c in attr.named_children if c.type == "attribute"), None)
        kids = inner.named_children if inner is not None else []
        segs = segments(kids[0]) if kids else None
        tree = next((c for c in kids[1:] if c.type == "token_tree"), None)
        route = literal(next(iter(tree.named_children), None)) if tree is not None else None
        if segs and segs[-1] in VERBS and route is not None and route.startswith("/"):
            out.append(_entry(qual, segs[-1], "d", qual, "", attr, route))
    return out


def _handler(scope: str, verb: str, node, call, route: str) -> list | None:
    from . import rust_mount_walk as mw  # it reads this module's helpers

    label, recv = f"route.{verb}", mw.recv_of(call)
    route = sr.join(mw.prefix_of(call), route)  # a scope or a nest it is written inside
    while node is not None and node.type in _PEEL:
        node = next(iter(node.named_children), None)
    if node is None:
        return None
    if node.type == "identifier":
        return _entry(scope, label, "n", txt(node), "", call, route, recv=recv)
    if node.type == "scoped_identifier":
        segs = segments(node)
        if segs and len(segs) >= 2 and all(ident(s) for s in segs[-2:]):
            return _entry(scope, label, "a", segs[-2], segs[-1], call, route, recv=recv)
        return None
    if node.type == "closure_expression":
        span = (_line(node), node.end_point[0] + 1)
        return _entry(scope, label, "i", "", "", call, route, span, recv)
    return None


def _verb_of(call) -> str | None:
    """The verb a call like ``get(h)`` or ``web::post()`` names; None for any other."""
    segs = segments(_callee(call)) if call.type == "call_expression" else None
    return segs[-1] if segs and segs[-1] in VERBS else None


def _method_router(expr, scope: str, call, route: str) -> list[list]:
    out, node = [], expr
    for _ in range(16):  # get(a).post(b)... : one step per link of the chain
        if node is None or node.type != "call_expression":
            break
        fn, given = _callee(node), args(node)
        if fn is not None and fn.type == "field_expression":
            name, value = txt(fn.child_by_field_name("field")), fn.child_by_field_name("value")
            if name == "to" and value is not None and (verb := _verb_of(value)) and given:
                out.append(_handler(scope, verb, given[0], call, route))  # web::get().to(h)
                break
            if name in VERBS and given:
                out.append(_handler(scope, name, given[0], call, route))
            node = value
            continue
        if (verb := _verb_of(node)) and given:
            out.append(_handler(scope, verb, given[0], call, route))
        break
    return [e for e in out if e is not None]


def routes(call, scope: str) -> list[list]:
    """The entries a ``.route(...)`` call registers, or []."""
    fn = _callee(call)
    if (
        fn is None
        or fn.type != "field_expression"
        or txt(fn.child_by_field_name("field")) != "route"
    ):
        return []
    given = args(call)
    if len(given) == 2 and (path := literal(given[0])) is not None:
        return _method_router(given[1], scope, call, path)
    recv = fn.child_by_field_name("value")
    if len(given) == 1 and recv is not None and recv.type == "call_expression":
        segs = segments(_callee(recv))
        path = literal(next(iter(args(recv)), None))
        if segs and segs[-1] in _SCOPED and path is not None:
            return _method_router(given[0], scope, call, path)  # web::resource("/p").route(..)
    return []


def is_built(node, built: set[str]) -> bool:
    """Whether ``node`` is a string assembled at runtime (or a name bound to one)."""
    for _ in range(4):
        if node is None:
            return False
        if node.type in _PEEL:
            node = next(iter(node.named_children), None)
        elif node.type == "call_expression":  # x.as_str(), x.clone(): the value itself
            fn = _callee(node)
            if fn is None or fn.type != "field_expression" or args(node):
                return False
            node = fn.child_by_field_name("value")
        else:
            break
    if node is None:
        return False
    if node.type == "macro_invocation":
        return txt(node.child_by_field_name("macro")) == "format"
    if node.type == "binary_expression":
        return txt(node.child_by_field_name("operator")) == "+"
    return node.type == "identifier" and txt(node) in built


def sql(call, scope: str, built: set[str]) -> list | None:
    """``[scope, line]`` when ``call`` runs a query built at runtime."""
    fn = _callee(call)
    if fn is None:
        return None
    if fn.type == "field_expression":
        name = txt(fn.child_by_field_name("field"))
    else:
        segs = segments(fn)
        name = segs[-1] if segs else ""
    given = args(call)
    if name in cat.SQL_METHODS["rust"] and given and is_built(given[0], built):
        return [scope, _line(call)]
    return None
