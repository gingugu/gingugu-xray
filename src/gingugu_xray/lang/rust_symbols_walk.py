"""The AST half of the Rust symbol graph: one parsed file in, JSON-safe records out.

Bytes alone, so it is cached by content; ``rust_symbols.link`` resolves the
records against the crate's module tree later. Lines are 1-based.

- def: ``[qual, kind, line, end]``. A function is ``name``, a method or associated
  function ``Type.name`` (the ``impl`` block's type, whichever trait it is for), a
  trait's default method ``Trait.name``, a struct, enum, union, trait or type alias
  ``Name`` (kind "class"). Items inside an inline module carry its names in front
  (``outer.Type.name``). A trait method with no body is not a def.
- home: ``[qual, inline]`` - the inline-module chain a def sits in.
- call: ``[caller, form, x, y, line]``. Form "n" is ``x()``; "p" a path call
  ``a::b::y()`` with ``x`` the dotted path in front (``Self`` already replaced by the
  impl's type); "a" is ``x.y()`` on a bare name; "s" is ``self.y()`` with ``x`` the
  impl's type. A call on anything else is only counted in ``other``. A call inside
  a macro's arguments is read from its token tree (``rust_macro_walk``).
- type: ``[scope, var, form, x, y]``. Form "t": ``var`` holds a ``x`` (a dotted type
  path); "c": the result of calling ``x::y()`` (``x`` empty for a bare ``y()``); "?":
  declared, type not modelled - it shadows and stays unresolved.
- result: ``[qual, type]`` - a function's declared result, through references,
  ``Result``/``Option`` and the smart pointers.
- chain, field: a method on a field or a call's result, and a struct's field types
  (``rust_shapes_walk``).
- impl: ``[trait, type, inline]`` for ``impl Trait for Type``; trait: ``[qual, methods]``.
- entries, sql, mounts: the X7d records (``rust_surface_walk``; shape in ``surface_records``).
"""

from __future__ import annotations

from ..symbols_shape import is_qual
from ..symbols_walk import MODULE
from . import rust_macro_walk, rust_mount_walk
from . import rust_shapes_walk as shapes
from . import rust_surface_walk as surface
from .rust_walk import ident, segments, txt

MAX_RECS = 20000
_WRAPPERS = frozenset("Box Arc Rc RefCell Cell Mutex RwLock Option Result Pin".split())
_TYPES = ("struct_item", "enum_item", "union_item", "type_item")
_KEYWORDS = ("crate", "self", "super")


def _line(n) -> int:
    return n.start_point[0] + 1


def type_path(node, owner: str | None) -> str | None:
    """The dotted path of the type ``node`` names, through references, pointers,
    ``dyn``/``impl`` and the wrapper types; None when it names no single type."""
    for _ in range(8):
        if node is None:
            return None
        t = node.type
        if t in ("reference_type", "pointer_type"):
            node = node.child_by_field_name("type")
        elif t in ("dynamic_type", "abstract_type"):
            node = next((c for c in node.named_children if c.type != "lifetime"), None)
        elif t == "generic_type":
            base = node.child_by_field_name("type")
            segs = segments(base)
            if segs and segs[-1] in _WRAPPERS:
                args = node.child_by_field_name("type_arguments")
                node = next((c for c in args.named_children if c.type != "lifetime"), None)
            else:
                node = base
        else:
            segs = segments(node)
            if segs is None:
                return None
            if segs[0] == "Self":
                segs = [owner, *segs[1:]] if owner else None
            return ".".join(segs) if segs else None
    return None


class _Walk:
    def __init__(self) -> None:
        keys = ("defs", "homes", "calls", "types", "results", "impls", "traits", "entries", "sql")
        keys += ("chains", "fields", "mounts")
        self.out: dict[str, list] = {k: [] for k in keys}
        self.other = 0
        self.built: dict[str, set[str]] = {}  # scope -> names bound to a built string

    def _keep(self, key: str, rec: list) -> None:
        if len(self.out[key]) < MAX_RECS:
            self.out[key].append(rec)
        else:
            self.other += 1

    def type(self, scope: str, var: str, form: str, x: str = "", y: str = "") -> None:
        if ident(var) and var != "_":
            self._keep("types", [scope, var, form, x, y])

    def define(self, qual: str, kind: str, node, inline: list[str]) -> bool:
        if not is_qual(qual):
            return False
        self._keep("defs", [qual, kind, _line(node), node.end_point[0] + 1])
        self._keep("homes", [qual, list(inline)])
        return True

    # --- items --------------------------------------------------------------------------

    def items(self, container, inline: list[str], owner: str | None, stack: list) -> None:
        attrs: list = []
        for child in container.children:
            t = child.type
            if t == "attribute_item":
                attrs.append(child)
                continue
            mine, attrs = attrs, [] if "comment" not in t else attrs
            if t == "function_item":
                self.function(child, inline, owner, stack, mine)
            elif t == "impl_item":
                segs = segments(self._bare(child.child_by_field_name("type")))
                body = child.child_by_field_name("body")
                # `impl T for str`, for a slice, a tuple, `dyn X`: no type of the repo to
                # hang the methods on, but their bodies are code like any other.
                name = segs[-1] if segs else f"Impl{child.start_point[0] + 1}"
                if body is not None:
                    trait = type_path(child.child_by_field_name("trait"), None)
                    if trait:
                        self._keep("impls", [trait, name, list(inline)])
                    stack.append(("items", body, inline, name))
            elif t == "trait_item":
                name = txt(child.child_by_field_name("name"))
                qual = ".".join([*inline, name])
                body = child.child_by_field_name("body")
                if self.define(qual, "class", child, inline) and body is not None:
                    names = [
                        txt(c.child_by_field_name("name"))
                        for c in body.children
                        if c.type in ("function_signature_item", "function_item")
                    ]
                    self._keep("traits", [qual, [n for n in names if ident(n)][:256]])
                    stack.append(("items", body, inline, name))
            elif t in _TYPES:
                qual = ".".join([*inline, txt(child.child_by_field_name("name"))])
                if self.define(qual, "class", child, inline) and t == "struct_item":
                    for rec in shapes.fields(child, qual, type_path):
                        self._keep("fields", rec)
            elif t == "mod_item":
                body = child.child_by_field_name("body")
                name = txt(child.child_by_field_name("name"))
                if body is not None and ident(name):  # past 8 deep: read as the 8th's own
                    deeper = [*inline, name] if len(inline) < 8 else inline
                    stack.append(("items", body, deeper, None))
            elif t in ("const_item", "static_item"):
                value = child.child_by_field_name("value")
                if value is not None:
                    stack.append(("body", value, MODULE, owner))
            elif t == "macro_invocation":  # lazy_static! { .. }: code at module level
                stack.append(("body", child, MODULE, owner))

    @staticmethod
    def _bare(node):
        """A type with its generic arguments and references taken off."""
        while node is not None and node.type in ("generic_type", "reference_type"):
            node = node.child_by_field_name("type")
        return node

    def function(self, node, inline, owner: str | None, stack: list, attrs=()) -> None:
        name = txt(node.child_by_field_name("name"))
        qual = ".".join([*inline, *([owner] if owner else []), name])
        body = node.child_by_field_name("body")
        if not self.define(qual, "method" if owner else "function", node, inline):
            return
        params = node.child_by_field_name("parameters")
        bounds = shapes.generics(node, type_path, owner)
        for p in params.named_children if params is not None else ():
            if p.type == "parameter":
                self.declare(qual, p.child_by_field_name("pattern"),
                             p.child_by_field_name("type"), None, owner, bounds)  # fmt: skip
        result = type_path(node.child_by_field_name("return_type"), owner)
        if result and is_qual(result):
            self._keep("results", [qual, result])
        for rec in surface.decorated(qual, list(attrs), node):
            self._keep("entries", rec)
        if qual == "main" and body is not None:
            self._keep("entries", surface.main(node))
        if body is not None:
            stack.append(("body", body, qual, owner))

    # --- bodies -------------------------------------------------------------------------

    def declare(self, scope: str, pattern, annotated, value, owner, bounds=None) -> None:
        while pattern is not None and pattern.type in ("mut_pattern", "ref_pattern"):
            pattern = next(iter(pattern.named_children), None)
        if pattern is None or pattern.type != "identifier":
            return  # a destructuring pattern: its names stay unknown
        var = txt(pattern)
        if annotated is not None:
            found = type_path(annotated, owner)
            found = (bounds or {}).get(found, found)  # a `T: Trait` parameter is a Trait
            (
                self.type(scope, var, "t", found)
                if found and is_qual(found)
                else self.type(scope, var, "?")
            )
            return
        while value is not None and value.type in (
            "reference_expression", "try_expression", "await_expression", "parenthesized_expression"
        ):  # fmt: skip
            value = next(iter(value.named_children), None)
        if value is not None and value.type == "struct_expression":
            found = type_path(value.child_by_field_name("name"), owner)
            if found and is_qual(found):
                return self.type(scope, var, "t", found)
        if value is not None and value.type == "call_expression":
            rec = self._callee(value, scope, owner)
            if rec is not None and rec[1] in ("n", "p"):
                return self.type(
                    scope, var, "c", rec[2], rec[3] or rec[2] if rec[1] == "p" else rec[2]
                )
        self.type(scope, var, "?")

    def _callee(self, node, scope: str, owner: str | None) -> list | None:
        fn = node.child_by_field_name("function")
        if fn is not None and fn.type == "generic_function":
            fn = fn.child_by_field_name("function")
        if fn is None:
            return None
        if fn.type == "identifier":
            return [scope, "n", txt(fn), "", _line(node)]
        if fn.type == "scoped_identifier":
            segs = segments(fn, True)
            if segs and segs[0] == "Self":
                segs = [owner, *segs[1:]] if owner else None
            if segs and len(segs) > 1:
                return [scope, "p", ".".join(segs[:-1]), segs[-1], _line(node)]
            return None
        if fn.type == "field_expression":
            value, field = fn.child_by_field_name("value"), txt(fn.child_by_field_name("field"))
            if value is not None and value.type == "self" and owner:
                return [scope, "s", owner, field, _line(node)]
            if value is not None and value.type == "identifier":
                return [scope, "a", txt(value), field, _line(node)]
        return None

    def body(self, root, scope: str, owner: str | None) -> None:
        stack = [root]
        while stack:
            node = stack.pop()
            t = node.type
            if t == "call_expression":
                rec = self._callee(node, scope, owner)
                if rec is not None and valid_call(rec):
                    self._keep("calls", rec)
                elif (far := shapes.chain(node, scope, owner)) is not None:
                    self._keep("chains", far)
                else:
                    self.other += 1
                for entry in surface.routes(node, scope):
                    self._keep("entries", entry)
                for mount in rust_mount_walk.mounts(node, scope):
                    self._keep("mounts", mount)
                if (flag := surface.sql(node, scope, self.built.get(scope, set()))) is not None:
                    self._keep("sql", flag)
            elif t == "macro_invocation":  # a token tree: its calls are read apart
                for rec in rust_macro_walk.calls(node, scope, owner):
                    self._keep("calls", rec) if valid_call(rec) else None
                continue
            elif t == "macro_definition":
                continue  # a template: nothing in it runs here
            elif t == "let_declaration":
                pattern, value = node.child_by_field_name("pattern"), node.child_by_field_name(
                    "value"
                )
                self.declare(scope, pattern, node.child_by_field_name("type"), value, owner)
                if value is not None and surface.is_built(value, self.built.get(scope, set())):
                    self.built.setdefault(scope, set()).add(txt(pattern))
            elif t == "closure_parameters":
                for p in node.named_children:
                    pat = p.child_by_field_name("pattern") if p.type == "parameter" else p
                    self.declare(scope, pat, None, None, owner)
            stack.extend(reversed(node.children))


def valid_call(r: object) -> bool:
    if not (isinstance(r, list) and len(r) == 5) or r[1] not in ("n", "p", "a", "s"):
        return False
    if not (is_qual(r[0], module_ok=True) and isinstance(r[4], int) and not isinstance(r[4], bool)):
        return False
    x_ok = is_qual(r[2]) and (r[1] == "p" or "." not in r[2] or r[1] == "s")
    y_ok = r[3] == "" if r[1] == "n" else (ident(r[3]) and r[3] not in _KEYWORDS)
    return x_ok and y_ok and r[4] >= 0


def walk(root) -> dict:
    """Definitions, call sites and value types of one parsed Rust file."""
    w = _Walk()
    stack: list[tuple] = [("items", root, [], None)]
    while stack:
        kind, node, a, b = stack.pop()
        if kind == "items":
            w.items(node, a, b, stack)
        else:
            w.body(node, a, b)
    return {**w.out, "other": w.other}
