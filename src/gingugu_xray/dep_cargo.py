"""X8, Rust: what ``Cargo.toml`` declares, what ``Cargo.lock`` resolved, what a file names.

Pure and checkout-free, like the rest of the dependency scan.

- ``cargo_toml``: one entry per dependency key in ``[dependencies]``,
  ``[dev-dependencies]`` (dev), ``[build-dependencies]`` (build),
  ``[workspace.dependencies]`` and each ``[target.<cfg>.*]`` copy of the three. The
  name is the key - what the code writes - also when ``package = "real-name"``
  renames it; the spec is the version, or ``path:<p>``, ``git:<url>`` or
  ``workspace`` for the forms that give none, with ``package:<real-name>`` in
  front for a rename.
- ``cargo_lock``: one ``Locked`` per ``[[package]]``, with the names it depends on.
- ``imports``: the crate names a Rust file reaches for - the head of each ``use``,
  each ``extern crate``, and each lower-case ``name::`` path head. A head is a
  crate or a local module; ``dep_map`` drops the local ones.
"""

from __future__ import annotations

import re
import tomllib

from .dep_manifests import Entry

_TABLES = (("dependencies", False, False), ("dev-dependencies", True, False),
           ("build-dependencies", False, True))  # fmt: skip
# The head must be followed by what only code writes (``::``, ``;``, ``as``): a line of
# prose in a doc comment that starts with "use" names no crate.
_VIS = r"^[ \t]*(?:pub(?:\([a-z: ]{1,24}\))?[ \t]+)?use[ \t]+(?:::)?"
_USE = re.compile(_VIS + r"([A-Za-z_]\w{0,63})[ \t]*(?:::|;|[ \t]as[ \t])", re.M)
_GROUP = re.compile(_VIS + r"\{", re.M)
_ITEM = re.compile(r"\s*(?:::)?([A-Za-z_]\w{0,63})\s*(?:::|,|\}|\s+as\s)")
MAX_GROUP = 4000
_EXTERN = re.compile(r"^[ \t]*(?:pub[ \t]+)?extern[ \t]+crate[ \t]+([A-Za-z_]\w{0,63})", re.M)
_HEAD = re.compile(r"(?<![\w:.>])([a-z_][a-z0-9_]{0,63})::")
NOT_CRATES = frozenset(
    "crate self super std core alloc proc_macro test rustfmt clippy rustdoc "
    "bool char str u8 u16 u32 u64 u128 usize i8 i16 i32 i64 i128 isize f32 f64".split()
)


def same(a: str, b: str) -> bool:
    """Whether two spellings name one crate: ``-`` and ``_`` are the same letter."""
    return a.replace("-", "_").lower() == b.replace("-", "_").lower()


def _spec(value: object) -> str:
    if isinstance(value, str):
        return value
    if not isinstance(value, dict):
        return ""
    real = value.get("package")
    head = f"package:{real} " if isinstance(real, str) else ""
    if isinstance(value.get("version"), str):
        return head + value["version"]
    for key in ("path", "git"):
        if isinstance(value.get(key), str):
            return f"{head}{key}:{value[key]}"
    return head + ("workspace" if value.get("workspace") is True else "")


MAX_SEARCHES = 64  # whole-file searches for a key not found where it should be


def _line(lines: list[str], name: str, start: int, spent: list[int]) -> int:
    if spent[0] >= MAX_SEARCHES:  # keys the text never spells (escaped ones): stop looking
        return start + 1
    pattern = re.compile(rf"^\s*(?:\[[\w.\-\"' ()=]*\.)?[\"']?{re.escape(name)}[\"']?\s*[=\]]")
    for i in range(start, len(lines)):
        if pattern.match(lines[i]):
            return i + 1
    spent[0] += 1
    for i, line in enumerate(lines):
        if pattern.match(line):
            return i + 1
    return 1


def cargo_toml(text: str) -> list[Entry]:
    doc = tomllib.loads(text)
    lines = text.splitlines()
    out: list[Entry] = []
    groups: list[tuple[object, bool, bool]] = [
        (doc.get(k), dev, build) for k, dev, build in _TABLES
    ]
    workspace = doc.get("workspace")
    if isinstance(workspace, dict):
        groups.append((workspace.get("dependencies"), False, False))
    targets = doc.get("target")
    for target in targets.values() if isinstance(targets, dict) else ():
        if isinstance(target, dict):
            groups += [(target.get(k), dev, build) for k, dev, build in _TABLES]
    at, spent = 0, [0]
    for table, dev, build in groups:
        for name, value in table.items() if isinstance(table, dict) else ():
            if isinstance(name, str) and isinstance(value, (str, dict)):
                at = _line(lines, name, at, spent) - 1
                out.append(Entry(name, _spec(value), at + 1, dev, False, build))
    return out


def package_names(text: str) -> list[str]:
    """The crate names a manifest's own package answers to (package and ``[lib]``)."""
    try:
        doc = tomllib.loads(text)
    except (ValueError, UnicodeDecodeError, RecursionError):
        return []
    found = []
    for table in ("package", "lib"):
        section = doc.get(table)
        name = section.get("name") if isinstance(section, dict) else None
        if isinstance(name, str):
            found.append(name)
    return found


def cargo_lock(text: str, path: str) -> list[tuple[str, str, tuple[str, ...]]]:
    """``(name, version, dependency names)`` per ``[[package]]`` of a ``Cargo.lock``."""
    out = []
    listed = tomllib.loads(text).get("package", [])
    for pkg in listed if isinstance(listed, list) else []:
        if not isinstance(pkg, dict) or not isinstance(pkg.get("name"), str):
            continue
        deps = pkg.get("dependencies")
        names = (
            [d.split(" ", 1)[0] for d in deps if isinstance(d, str)]
            if isinstance(deps, list)
            else []
        )
        out.append((pkg["name"], str(pkg.get("version", "")), tuple(dict.fromkeys(names))))
    return out


_USE_STATEMENT = re.compile(r"\buse\s+([^;]{1,4000});")
_MOD = re.compile(r"\bmod\s+([A-Za-z_]\w{0,63})")
_WORD = re.compile(r"[A-Za-z_]\w*")
_GLOB_OF = re.compile(r"([A-Za-z_]\w*)\s*::\s*\*")
_PRIMITIVES = frozenset(
    "u8 u16 u32 u64 u128 usize i8 i16 i32 i64 i128 isize f32 f64 bool char str".split()
)


def _grouped(text: str) -> list[tuple[int, str]]:
    """The heads of ``use {a::b, c::d};``: one per top-level item of the braces."""
    out = []
    for m in _GROUP.finditer(text):
        depth, starts = 1, [m.end()]
        for i in range(m.end(), min(len(text), m.end() + MAX_GROUP)):
            c = text[i]
            depth += (c == "{") - (c == "}")
            if depth == 0:
                break
            if depth == 1 and c == ",":
                starts.append(i + 1)
        for start in starts:
            item = _ITEM.match(text, start)
            if item:
                out.append((item.start(1), item.group(1)))
    return out


def imports(text: str) -> list[str]:
    """Every crate name ``text`` reaches for, in order, duplicates kept.

    A bare ``name::`` head counts only when no ``use`` in the file brought that name
    in and no ``mod`` declares it: ``io::Result`` after ``use std::io`` names no
    crate, and neither does ``usize::MAX``."""
    heads = [(m.start(1), m.group(1)) for rx in (_USE, _EXTERN) for m in rx.finditer(text)]
    heads += _grouped(text)
    bound: set[str] = set(_PRIMITIVES) | set(_MOD.findall(text))
    for statement in _USE_STATEMENT.findall(text):
        bound.update(_WORD.findall(statement))
    bound -= {name for _, name in heads}  # a crate named in a `use` is still that crate
    # A glob import brings in names this file never spells, a parent's modules among them:
    # after `use super::*;` a bare `util::` head may be one, so it names no crate.
    # (`use Kind::*` is an enum's variants, not a module's names: its head is upper case.)
    globbed = any(
        not owner[:1].isupper()
        for statement in _USE_STATEMENT.findall(text)
        for owner in _GLOB_OF.findall(statement)
    )
    paths = [
        (m.start(1), m.group(1))
        for m in ([] if globbed else _HEAD.finditer(text))
        if m.group(1) not in bound
    ]
    # A crate name is lower case: `use Kind::*` brings in an enum's variants.
    return [n for _, n in sorted({*heads, *paths}) if n not in NOT_CRATES and n == n.lower()]
