"""Terraform -> Lambda code: what one file says about where a function's code lives.

Read from the structure-only skeleton ``terraform_parse`` builds (strings keep
their text, with any brace inside one blanked to ``_``, so ``"${path.module}/x"``
reads ``"$_path.module_/x"``). Two record kinds, bytes alone, never raising:

- ``archives``: ``[name, "dir"|"file", path]`` of each ``data "archive_file"``;
- ``lambdas``: ``[handler, how, value, line, address, family]`` of each
  ``aws_lambda_function`` resource or ``module`` block with a ``handler``: ``how``
  is ``archive`` (value: the archive's name), ``path`` (a ``source_path``) or ``zip``
  (value: the stem of the package's ``.zip`` name, from
  ``s3_key``/``key``/``filename``/``local_existing_package``). ``line`` is the block's
  first line, ``address`` its Terraform address (``aws_lambda_function.router``,
  ``module.api``) and ``family`` the runtime's: ``python``, ``node``, or ``other``
  (a runtime whose handler string names no definition: ``how`` and ``value`` are
  empty, and the row only says the function exists).

A path is kept only when it is literal past a ``${path.module}`` or
``${path.root}`` prefix; ``link`` resolves it against the file's directory.
"""

from __future__ import annotations

import re

MAX_ITEMS = 10_000
MAX_VALUE = 1024
MAX_LINE = 10_000_000

_TOK = re.compile(
    r"(?P<b>[{}])"
    r'|(?P<hdr>^[ \t]*(?:(?P<k2>resource|data)[ \t]+"(?P<t>[^"\n]*)"[ \t]+"(?P<n>[^"\n]*)"'
    r'|(?P<mod>module)[ \t]+"(?P<mn>[^"\n]*)"))'
    r"|(?P<kv>^[ \t]*(?P<key>[A-Za-z_][\w-]*)[ \t]*=(?!=)[ \t]*"
    r'(?P<val>"[^"\n]*"|data\.archive_file\.(?P<arc>[A-Za-z_][\w-]*)\.output_path)?)',
    re.MULTILINE,
)
_HANDLER = re.compile(r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)+")
# Node: ``<path to the module>.<export>``, the path with slashes (``src/api/index.handler``).
_NODE_HANDLER = re.compile(r"(?!/)(?:[\w-]+/)*[\w-]+(?:\.[\w-]+)*\.[A-Za-z_$][\w$]*")
PYTHON, NODE, OTHER = "python", "node", "other"


class Lines:
    """The 1-based line of rising offsets into one text, counted once."""

    def __init__(self, text: str) -> None:
        self._text, self._pos, self._line = text, 0, 1

    def at(self, pos: int) -> int:
        self._line += self._text.count("\n", self._pos, pos)
        self._pos = max(pos, self._pos)
        return self._line


_STEM = re.compile(r"[\w.-]{1,200}")
_PREFIXES = ("$_path.module_/", "$_path.root_/")
_ZIP_KEYS = ("s3_key", "key", "filename", "local_existing_package")


def _local(text: str) -> str | None:
    """A literal path, its ``${path.module}``/``${path.root}`` prefix dropped."""
    if text in ("$_path.module_", "$_path.root_"):
        return "."
    for prefix in _PREFIXES:
        if text.startswith(prefix):
            text = text[len(prefix) :]
            break
    if not text or "$" in text or len(text) > MAX_VALUE:
        return None
    return text


def _stem(text: str) -> str | None:
    base = text.rsplit("/", 1)[-1]
    if "$" in base or not base.endswith(".zip"):
        return None
    stem = base[: -len(".zip")]
    return stem if _STEM.fullmatch(stem) else None


Values = dict[str, list[tuple[str | None, str | None]]]  # key -> [(literal, archive name)]


def _first(kv: Values, key: str, at: int = 0) -> str | None:
    found = kv.get(key) or [(None, None)]
    return found[0][at]


def _family(handler: str, runtime: str | None) -> str | None:
    """Which language's handler string this is; None when it is not one at all."""
    if runtime is None or runtime.startswith("python"):
        return PYTHON if _HANDLER.fullmatch(handler) else None
    if runtime.startswith("nodejs"):
        return NODE if _NODE_HANDLER.fullmatch(handler) and ".." not in handler else OTHER
    return OTHER


def _lambda(kv: Values) -> list[str] | None:
    """``[handler, how, value, family]``; the caller adds the line and the address."""
    handler = _first(kv, "handler")
    if not handler or len(handler) > MAX_VALUE:
        return None
    family = _family(handler, _first(kv, "runtime"))
    if family is None:
        return None
    if family == OTHER:  # deployed, but its handler names no definition X-ray can find
        return [handler if _NODE_HANDLER.fullmatch(handler) else "", "", "", OTHER]
    found = _located(kv, handler)
    return [*found, family] if found else None


def _located(kv: Values, handler: str) -> list[str] | None:
    archive = _first(kv, "filename", 1)
    if archive:
        return [handler, "archive", archive]
    source = _first(kv, "source_path")
    if source is not None:
        path = _local(source)
        return [handler, "path", path] if path else None
    for key in _ZIP_KEYS:
        for lit, _ in kv.get(key, []):
            stem = _stem(lit) if lit else None
            if stem:
                return [handler, "zip", stem]
    return None


def _archive(name: str, kv: Values) -> list[str] | None:
    for key, kind in (("source_dir", "dir"), ("source_file", "file")):
        lit = _first(kv, key)
        path = _local(lit) if lit is not None else None
        if path:
            return [name[:MAX_VALUE], kind, path]
    return None


def scan(skel: str) -> tuple[list[list], list[list[str]]]:
    """(lambdas, archives) of one file's skeleton."""
    lambdas: list[list] = []
    archives: list[list[str]] = []
    depth = 0
    pending: tuple[str, str, int] | None = None  # (kind, name or address, line)
    cur: tuple[str, str, int] | None = None
    kv: Values = {}
    lines = Lines(skel)
    for m in _TOK.finditer(skel):
        if m["b"] == "{":
            if depth == 0:
                cur, pending, kv = pending, None, {}
            depth += 1
        elif m["b"] == "}":
            depth = max(depth - 1, 0)
            if depth == 0 and cur is not None:
                if cur[0] == "fn":
                    row = _lambda(kv)
                    row = [*row[:3], cur[2], cur[1], row[3]] if row else None
                else:
                    row = _archive(cur[1], kv)
                into = lambdas if cur[0] == "fn" else archives
                if row and len(into) < MAX_ITEMS:
                    into.append(row)
                cur = None
        elif m["kv"] and depth > 0 and cur is not None and m["val"]:
            lit = m["val"][1:-1] if m["val"].startswith('"') else None
            found = kv.setdefault(m["key"], [])
            if len(found) < 64:
                found.append((lit, m["arc"]))
        elif m["hdr"] and depth == 0:
            line = lines.at(m.start("hdr"))
            if m["mod"]:
                pending = ("fn", f"module.{m['mn']}"[:MAX_VALUE], line)
            elif m["k2"] == "resource" and m["t"] == "aws_lambda_function":
                pending = ("fn", f"aws_lambda_function.{m['n']}"[:MAX_VALUE], line)
            elif m["k2"] == "data" and m["t"] == "archive_file":
                pending = ("archive", m["n"], line)
            else:
                pending = None
    return lambdas, archives


def _texts(row: list) -> bool:
    return all(isinstance(s, str) and len(s) <= MAX_VALUE for s in row)


def _lambda_row(r: object) -> bool:
    return (
        isinstance(r, list)
        and len(r) == 6
        and _texts([*r[:3], r[4]])
        and type(r[3]) is int
        and 0 < r[3] <= MAX_LINE
        and r[5] in (PYTHON, NODE, OTHER)
    )


def _rows(value: object, row) -> bool:
    return isinstance(value, list) and len(value) <= MAX_ITEMS and all(row(r) for r in value)


def valid(raw: dict) -> bool:
    return _rows(raw.get("lambdas"), _lambda_row) and _rows(
        raw.get("archives"), lambda r: isinstance(r, list) and len(r) == 3 and _texts(r)
    )
