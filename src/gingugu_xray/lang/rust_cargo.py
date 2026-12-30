"""``Cargo.toml`` read as data: the crates a package builds and where each one starts.

Never runs ``cargo``. A manifest gives a package name, and the crate roots follow
from Cargo's own layout rules: ``src/lib.rs`` (the library, importable by the
package's name with ``-`` as ``_``), ``src/main.rs`` and ``src/bin/*.rs`` (programs),
and ``tests/``, ``benches/`` and ``examples/`` (each file its own crate). ``[lib]``
and ``[[bin]]`` may name another path. A manifest that is not valid TOML, or
names nothing usable, yields no crate and is reported as malformed.
"""

from __future__ import annotations

import bisect
import itertools
import tomllib
from dataclasses import dataclass, field
from pathlib import PurePosixPath

MAX_NAME = 64
MAX_TARGETS = 256
_SIDE_DIRS = ("tests", "benches", "examples")
# with the spellings Cargo read before the 2024 edition
_DEP_TABLES = (
    "dependencies",
    "dev-dependencies",
    "build-dependencies",
    "dev_dependencies",
    "build_dependencies",
)


@dataclass
class Package:
    directory: str  # "" at the repo root
    name: str  # as an import name: ``my-crate`` -> ``my_crate``
    lib: str | None = None  # the library root, repo-relative
    programs: list[str] = field(default_factory=list)  # bin roots
    side: list[str] = field(default_factory=list)  # tests, benches, examples
    deps: list[str] = field(default_factory=list)  # declared dependency import names
    local: dict[str, str] = field(
        default_factory=dict
    )  # import name -> a `path` dependency's folder
    shared: list[str] = field(default_factory=list)  # `name = { workspace = true }`
    renamed: set[str] = field(default_factory=set)  # keys of ``local`` written with `package =`
    edition: str = "2015"  # Cargo's default when the manifest names none


def crate_name(raw: object) -> str | None:
    if not isinstance(raw, str) or not 0 < len(raw) <= MAX_NAME:
        return None
    name = raw.replace("-", "_")
    return name if name.isidentifier() and name.isascii() else None


def _join(directory: str, rel: str) -> str | None:
    """``rel`` under ``directory``, normalised; None when it leaves the repo."""
    if not isinstance(rel, str) or not rel or rel.startswith("/") or "\\" in rel:
        return None
    parts: list[str] = [p for p in directory.split("/") if p]
    for part in rel.split("/"):
        if part in ("", "."):
            continue
        if part == "..":
            if not parts:
                return None
            parts.pop()
        else:
            parts.append(part)
    return "/".join(parts)


def _table(data: object, key: str) -> dict:
    found = data.get(key) if isinstance(data, dict) else None
    return found if isinstance(found, dict) else {}


def _dep_tables(data: dict) -> list[dict]:
    tables = [_table(data, k) for k in _DEP_TABLES]
    for target in list(_table(data, "target").values())[:MAX_TARGETS]:
        tables += [_table(target, k) for k in _DEP_TABLES]
    return tables


def _paths(directory: str, tables: list[dict]) -> tuple[dict[str, str], set[str]]:
    """Key -> the folder a ``path`` dependency points at, inside the repo, and the keys
    written with ``package =``. A key some table takes from anywhere else is left out:
    which one the code gets depends on what is being built."""
    seen: dict[str, set] = {}
    renamed: set[str] = set()
    for table in tables:
        for key, spec in list(table.items())[:MAX_TARGETS]:
            name = crate_name(key)
            if name is None:
                continue
            where = _join(directory, spec.get("path")) if isinstance(spec, dict) else None
            seen.setdefault(name, set()).add(where)
            if isinstance(spec, dict) and "package" in spec:
                renamed.add(name)
    found = {n: next(iter(w)) for n, w in seen.items() if len(w) == 1 and None not in w}
    return found, renamed & set(found)


def workspace_paths(path: str, data: bytes) -> tuple | None:
    """What ``[workspace.dependencies]`` of the manifest ``path`` points at by ``path``,
    the renamed keys, and its ``members`` and ``exclude`` patterns; None for no workspace root."""
    try:
        doc = tomllib.loads(data.decode("utf-8"))
    except (ValueError, UnicodeDecodeError, RecursionError):
        return None
    if not isinstance(doc.get("workspace"), dict):
        return None
    parent = str(PurePosixPath(path).parent)
    table = _table(doc["workspace"], "dependencies")
    lists = [doc["workspace"].get(k) for k in ("members", "exclude")]
    members, exclude = (
        [m for m in (found if isinstance(found, list) else [])[:MAX_TARGETS] if isinstance(m, str)]
        for found in lists
    )
    return (*_paths("" if parent == "." else parent, [table]), members, exclude)


def _inside(directory: str, rel: str | None) -> str | None:
    """``rel`` when it is in the package's own folder: a manifest claims no other's file."""
    if rel is None or (directory and not rel.startswith(directory + "/")):
        return None
    return rel


def _dep_names(data: dict) -> list[str]:
    names: dict[str, None] = {}
    for table in _dep_tables(data):
        for key, spec in list(table.items())[:MAX_TARGETS]:
            # `alias = { package = "real-name" }`: the code imports the alias.
            name = crate_name(key)
            if name and isinstance(spec, (str, dict)):
                names[name] = None
    return list(names)[:MAX_TARGETS]


def read(
    path: str, data: bytes, files: set[str], ordered: list[str] | None = None
) -> Package | None:
    """The package ``path`` (a ``Cargo.toml``) declares, with the crate roots that
    exist among ``files`` (``ordered``: the same, sorted, when the caller has it);
    None for a workspace-only or malformed manifest."""
    try:
        doc = tomllib.loads(data.decode("utf-8"))
    except (ValueError, UnicodeDecodeError, RecursionError):
        return None
    name = crate_name(_table(doc, "package").get("name"))
    if name is None:
        return None
    parent = str(PurePosixPath(path).parent)
    directory = "" if parent == "." else parent
    pkg = Package(directory, name, deps=_dep_names(doc))
    pkg.local, pkg.renamed = _paths(directory, _dep_tables(doc))
    edition = _table(doc, "package").get("edition", "2015")
    pkg.edition = edition if isinstance(edition, str) else "2021"  # inherited: a workspace's
    pkg.shared = [
        n
        for table in _dep_tables(doc)
        for key, spec in list(table.items())[:MAX_TARGETS]
        if isinstance(spec, dict) and spec.get("workspace") is True and (n := crate_name(key))
    ]
    lib = _table(doc, "lib")
    pkg.name = crate_name(lib.get("name")) or name
    spot = lib.get("path") if isinstance(lib.get("path"), str) else "src/lib.rs"
    root = _inside(directory, _join(directory, spot))
    pkg.lib = root if root in files else None
    wanted = [_join(directory, "src/main.rs")]
    bins = doc.get("bin")
    for target in (bins if isinstance(bins, list) else [])[:MAX_TARGETS]:
        if isinstance(target, dict) and isinstance(target.get("path"), str):
            wanted.append(_inside(directory, _join(directory, target["path"])))
    prefix = _join(directory, "src/bin") or "src/bin"
    ordered = sorted(files) if ordered is None else ordered
    first = bisect.bisect_left(ordered, directory + "/") if directory else 0
    for rel in itertools.islice(ordered, first, None):
        if directory and not rel.startswith(directory + "/"):
            break  # past the package's own folder
        if rel.startswith(prefix + "/") and rel.endswith(".rs"):
            tail = rel[len(prefix) + 1 :]
            if "/" not in tail or (tail.count("/") == 1 and tail.endswith("/main.rs")):
                wanted.append(rel)
        for side in _SIDE_DIRS:
            base = _join(directory, side) or side
            if rel.startswith(base + "/") and rel.endswith(".rs"):
                tail = rel[len(base) + 1 :]
                if "/" not in tail or (tail.count("/") == 1 and tail.endswith("/main.rs")):
                    pkg.side.append(rel)
    pkg.programs = [r for r in dict.fromkeys(wanted) if r in files][:MAX_TARGETS]
    pkg.side = pkg.side[:MAX_TARGETS]
    return pkg


def is_workspace(data: bytes) -> bool:
    """A manifest that only groups other packages: no crate of its own, and no fault."""
    try:
        doc = tomllib.loads(data.decode("utf-8"))
    except (ValueError, UnicodeDecodeError, RecursionError):
        return False
    return isinstance(doc.get("workspace"), dict) and "package" not in doc
