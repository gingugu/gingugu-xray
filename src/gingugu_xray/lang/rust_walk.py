"""The tree-sitter half of the Rust reader: one parsed file in, JSON-safe records out.

Depends on the file's bytes alone, so it is cached by content; ``rust.link`` places
the file in its crate's module tree later. Records (lists; lines are 1-based):

- ``mods``: ``[inline, name, path]`` - a ``mod name;`` declaration. ``inline`` is the
  chain of inline modules (``mod a { mod b; }`` -> ``["a"]``) it sits in; ``path`` is
  a literal ``#[path = "..."]`` or ``""``.
- ``inlines``: ``[inline, name]`` - a ``mod name { ... }`` with a body.
- ``uses``: ``[inline, segments, alias, glob, vis]`` - one path a ``use`` brings in,
  with
  groups flattened. ``segments`` keeps ``crate``/``self``/``super`` as written;
  ``alias`` is the ``as`` name or ``""`` (``_`` for ``as _``); ``glob`` marks ``::*``;
  ``vis`` is "pub" (a re-export any crate can reach), "crate" (``pub(crate)`` and
  the like) or "" (private).
- ``main``: whether the file defines a top-level ``fn main``.

Anything that does not fit is dropped and counted in ``dropped``, never guessed.
"""

from __future__ import annotations

MAX_RECS = 5000
MAX_SEGMENTS = 16
MAX_DEPTH = 8  # inline modules deep
_KEYWORDS = ("crate", "self", "super")
# Heads a path written with a leading `::`. A reserved word, so never a real name.
ABSOLUTE = "priv"


def txt(node) -> str:
    """A node's text; a raw identifier (``r#name``) as the name it spells."""
    if node is None:
        return ""
    text = node.text.decode("utf-8", errors="replace")
    return text.removeprefix("r#") if node.type.endswith("identifier") else text


def ident(name: object) -> bool:
    return isinstance(name, str) and 0 < len(name) <= 128 and name.isidentifier()


def segments(node, absolute: bool = False) -> list[str] | None:
    """A path expression as its segments; None for a shape that is no plain path.
    With ``absolute``, a path written ``::a::b`` is headed by ``ABSOLUTE``."""
    out: list[str] = []
    while node is not None:
        if node.type in ("scoped_identifier", "scoped_type_identifier"):
            out.append(txt(node.child_by_field_name("name")).removeprefix("r#"))
            lead = node.children[0].type == "::" if node.children else False
            node = node.child_by_field_name("path")
            if node is None and lead and absolute:
                out.append(ABSOLUTE)
        elif node.type in ("identifier", "type_identifier", *_KEYWORDS):
            out.append(txt(node).removeprefix("r#"))  # `r#name` is the name
            break
        elif node.type == "generic_type":  # Vec::<T>::new: the type's own path
            node = node.child_by_field_name("type")
        else:
            return None
        if len(out) > MAX_SEGMENTS:
            return None
    out.reverse()
    return out if out and all(s in _KEYWORDS or ident(s) for s in out) else None


class Uses:
    """Flattens ``use`` trees into one record per imported path."""

    def __init__(self) -> None:
        self.out: list[list] = []
        self.dropped = 0
        self.vis = ""  # of the declaration being added: "pub", "crate" or ""

    def add(self, inline: list[str], node, prefix: list[str], depth: int = 0) -> None:
        if node is None or len(self.out) >= MAX_RECS or depth > MAX_SEGMENTS:
            self.dropped += 1
            return
        t = node.type
        if t in ("scoped_identifier", "identifier", *_KEYWORDS):
            self._keep(inline, prefix, segments(node, not prefix), "", False)
        elif t == "use_as_clause":
            alias = txt(node.child_by_field_name("alias"))
            path = segments(node.child_by_field_name("path"), not prefix)
            self._keep(inline, prefix, path, alias, False)
        elif t == "use_wildcard":
            inner = next(iter(node.named_children), None)
            path = segments(inner, not prefix) if inner is not None else []
            self._keep(inline, prefix, path, "", True)
        elif t == "scoped_use_list":
            head = segments(node.child_by_field_name("path"), not prefix)
            if head is None and node.child_by_field_name("path") is not None:
                self.dropped += 1
                return
            for child in self._items(node.child_by_field_name("list")):
                self.add(inline, child, [*prefix, *(head or [])], depth + 1)
        elif t == "use_list":
            for child in self._items(node):
                self.add(inline, child, prefix, depth + 1)
        else:
            self.dropped += 1

    @staticmethod
    def _items(node) -> list:
        return list(node.named_children) if node is not None else []

    def _keep(self, inline, prefix, tail, alias: str, glob: bool) -> None:
        if tail is None or not (alias in ("", "_") or ident(alias)):
            self.dropped += 1
            return
        path = [*prefix, *tail]
        if path and path[-1] == "self" and len(path) > 1:  # use a::b::{self}: the module
            path = path[:-1]
        if not path or len(path) > MAX_SEGMENTS:
            self.dropped += 1
            return
        self.out.append([list(inline), path, alias, glob, self.vis])


def _path_attr(attr) -> str | None:
    """The string of a ``#[path = "..."]`` attribute item; None for any other."""
    inner = next((c for c in attr.named_children if c.type == "attribute"), None)
    if inner is None:
        return None
    kids = inner.named_children
    if len(kids) != 2 or txt(kids[0]) != "path" or kids[1].type != "string_literal":
        return None
    parts = [c for c in kids[1].named_children if c.type == "string_content"]
    return txt(parts[0]) if len(parts) == 1 else None


def modules(root) -> dict:
    """The ``mods``, ``inlines``, ``uses`` and ``main`` records of one parsed file."""
    mods: list[list] = []
    inlines: list[list] = []
    uses = Uses()
    main = False
    stack: list[tuple[object, list[str]]] = [(root, [])]
    while stack:
        node, inline = stack.pop()
        pending: str | None = None
        for child in node.children:
            t = child.type
            if t == "attribute_item":
                pending = _path_attr(child) or pending
                continue
            if t == "mod_item":
                name = txt(child.child_by_field_name("name"))
                body = child.child_by_field_name("body")
                if not ident(name) or len(mods) + len(inlines) >= MAX_RECS:
                    uses.dropped += 1
                elif body is None:
                    mods.append([list(inline), name, pending or ""])
                elif len(inline) < MAX_DEPTH:
                    inlines.append([list(inline), name])
                    stack.append((body, [*inline, name]))
            elif t == "use_declaration":
                vis = next((txt(c) for c in child.children if c.type == "visibility_modifier"), "")
                uses.vis = "pub" if vis == "pub" else ("crate" if vis else "")
                uses.add(inline, child.child_by_field_name("argument"), [])
            elif t == "extern_crate_declaration":  # `pub extern crate a as b;`: a use of `a`
                name, alias = (txt(child.child_by_field_name(f)) for f in ("name", "alias"))
                vis = next((txt(c) for c in child.children if c.type == "visibility_modifier"), "")
                uses.vis = "pub" if vis == "pub" else ("crate" if vis else "")
                if ident(name) and (not alias or ident(alias)) and len(uses.out) < MAX_RECS:
                    uses.out.append([list(inline), [name], alias, False, uses.vis])
            elif t == "function_item":
                if not inline and node is root and txt(child.child_by_field_name("name")) == "main":
                    main = True
                body = child.child_by_field_name("body")
                if body is not None:
                    stack.append((body, inline))  # a `use` inside a function still imports
            elif t in ("impl_item", "trait_item"):
                body = child.child_by_field_name("body")
                if body is not None:
                    stack.append((body, inline))
            elif t in ("block", "declaration_list", "expression_statement"):
                stack.append((child, inline))
            if t not in ("line_comment", "block_comment"):
                pending = None
    return {
        "mods": mods,
        "inlines": inlines,
        "uses": uses.out,
        "main": main,
        "dropped": uses.dropped,
    }
