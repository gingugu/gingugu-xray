"""The TS/JS walk's binding and export records: imports, ``require`` and ``export``.

Split from ``ts_symbols_walk``: the methods of ``Binds`` fill ``self.binds`` (see the
walk's ``bind`` records) and ``self.exports`` (``export``), and ``_Records`` mixes them in.
"""

from __future__ import annotations

from .. import symbols_walk
from . import ts_parse
from .ts_symbols_types import text


def _spec(node) -> str:
    return ts_parse.string_value(node) if node is not None else ""


# A function or class written without a name where it is exported.
ANONYMOUS = ("function_expression", "function", "generator_function", "arrow_function", "class")


class Binds:
    binds: list[list]
    exports: list[list]
    named: dict[int, str]  # node id -> the name the walk gives an anonymous definition

    @staticmethod
    def _require(value) -> str | None:
        if value is None or value.type != "call_expression":
            return None
        fn, args = value.child_by_field_name("function"), value.child_by_field_name("arguments")
        if fn is None or fn.type != "identifier" or text(fn) != "require" or args is None:
            return None
        first = next(iter(args.named_children), None)
        return _spec(first) if first is not None and first.type == "string" else None

    def _bind_require(self, name, spec: str) -> None:
        if name.type == "identifier":
            self.binds.append(["i", text(name), spec])
            return
        if name.type != "object_pattern":
            return
        for p in name.named_children:
            if p.type == "shorthand_property_identifier_pattern":
                self.binds.append(["f", text(p), spec, text(p)])
            elif p.type == "pair_pattern":
                key, val = p.child_by_field_name("key"), p.child_by_field_name("value")
                if val is not None and val.type == "identifier" and key is not None:
                    self.binds.append(["f", text(val), spec, text(key)])

    def imports(self, node) -> None:
        spec = _spec(node.child_by_field_name("source"))
        for clause in node.named_children:
            if clause.type == "import_require_clause":  # import x = require("m")
                name = next((c for c in clause.named_children if c.type == "identifier"), None)
                src = clause.child_by_field_name("source")
                if name is not None and src is not None:
                    self.binds.append(["i", text(name), _spec(src)])
            if clause.type != "import_clause":
                continue
            for part in clause.named_children:
                if part.type == "identifier":
                    self.binds.append(["f", text(part), spec, "default"])
                elif part.type == "namespace_import":
                    name = next((c for c in part.named_children if c.type == "identifier"), None)
                    if name is not None:
                        self.binds.append(["i", text(name), spec])
                elif part.type == "named_imports":
                    for s in part.named_children:
                        self._import_specifier(s, spec)

    def _import_specifier(self, node, spec: str) -> None:
        if node.type != "import_specifier":
            return
        name, alias = node.child_by_field_name("name"), node.child_by_field_name("alias")
        self.binds.append(["f", text(alias or name), spec, text(name)])

    def export(self, node) -> None:
        src = node.child_by_field_name("source")
        spec = _spec(src) if src is not None else ""
        clause = next((c for c in node.named_children if c.type == "export_clause"), None)
        if clause is not None:
            for s in clause.named_children:
                name, alias = s.child_by_field_name("name"), s.child_by_field_name("alias")
                if name is not None:
                    self.exports.append([text(alias or name), spec, text(name)])
        elif src is not None:
            ns = next((c for c in node.children if c.type == "namespace_export"), None)
            name = next((text(c) for c in ns.named_children), "") if ns is not None else ""
            if ns is None:
                self.exports.append(["*", spec, ""])
            elif name.isidentifier():  # `export * as ns from`: every export, under `ns.`
                self.exports.append([f"{name}.*", spec, ""])
        elif any(c.type == "default" for c in node.children):
            d = node.child_by_field_name("declaration") or node.child_by_field_name("value")
            if d is not None and d.type == "object":
                self._object_members(d, "default.")
            elif d is not None:
                name = text(d) if d.type == "identifier" else text(d.child_by_field_name("name"))
                if not name and d.type in ANONYMOUS:  # the walk defines it as ``default``
                    self.named[d.id] = name = "default"
                if symbols_walk.is_qual(name):
                    self.exports.append(["default", "", name])

    def commonjs(self, node) -> None:
        """``exports.k = v``, ``module.exports.k = v`` and ``module.exports = {k: v}``:
        one export record ``[k, "", name]`` each. An inline function or class is
        defined by the walk under the key (``self.named``)."""
        left, right = node.child_by_field_name("left"), node.child_by_field_name("right")
        if left is None or right is None or left.type != "member_expression":
            return
        whole = text(left) in ("module.exports", "exports")
        obj, prop = left.child_by_field_name("object"), left.child_by_field_name("property")
        if whole and right.type == "object":
            self._object_members(right, "")
        elif not whole and obj is not None and text(obj) in ("module.exports", "exports"):
            self._member(text(prop), right, "")

    def _member(self, key: str, value, prefix: str) -> None:
        if not (symbols_walk.is_qual(key) and "." not in key):
            return
        if value.type == "identifier":
            name = text(value)
        elif value.type in ANONYMOUS and not prefix:  # CommonJS only: `export default
            # {k: () => ...}` stays as it was, its inline members not guessed at
            self.named[value.id] = name = key  # an inline value: defined under its key
        else:
            return
        if symbols_walk.is_qual(name) and "." not in name:
            self.exports.append([f"{prefix}{key}", "", name])

    def _object_members(self, obj, prefix: str) -> None:
        """``export default {f, g: h}`` (prefix ``default.``) or ``module.exports = {...}``:
        each property naming a name in scope is an export record ``[<prefix><key>, "",
        <name>]``; a call is not guessed."""
        for p in obj.named_children:
            if p.type == "shorthand_property_identifier":
                key = text(p)
                if symbols_walk.is_qual(key) and "." not in key:
                    self.exports.append([f"{prefix}{key}", "", key])
            elif p.type == "pair":
                k, v = p.child_by_field_name("key"), p.child_by_field_name("value")
                if k is not None and v is not None and k.type == "property_identifier":
                    self._member(text(k), v, prefix)
