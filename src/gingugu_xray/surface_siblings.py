"""Which sibling checkout provides a package: the rule ``surface_beyond`` follows by.

A folder that merely contains ``pkg/__init__.py`` proves nothing: a vendored copy,
a stray ``utils.py`` or a clone made to be found first would all pass, and whoever
is followed decides what the map says an entry reaches. So a sibling is the
provider of the import name ``pkg`` only when all of these hold:

- the calling checkout *declares* a dependency of that name in its own
  ``pyproject.toml`` (``gingugu-xray`` for ``gingugu_xray``);
- the sibling's ``pyproject.toml`` names the project the same;
- the sibling holds the package (``src/pkg/__init__.py``, ``pkg/__init__.py``,
  ``src/pkg.py`` or ``pkg.py``);
- its folder has a plain name (it is printed to an agent);
- it is the *only* sibling that passes. Two candidates are not followed at all:
  which one is real is not X-ray's to guess.

Siblings are the checkouts directly inside the folders ``repo_id.roots`` lists
and inside their group folders. Nothing installed is read. A project whose
import name differs from its distribution name (``PyYAML``/``yaml``), or that
has no ``pyproject.toml``, is never a provider: its calls are counted as not
followed.
"""

from __future__ import annotations

import os
import re
import tomllib
from pathlib import Path

from . import repo_id

MAX_SIBLINGS = 400  # checkouts whose manifest is read for one map
MAX_GROUPS = 64  # group folders looked into per search root
MAX_MANIFEST_BYTES = 256_000
_FOLDER = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
_REQUIREMENT = re.compile(r"\s*([A-Za-z0-9][A-Za-z0-9._-]*)")


def normal(name: str) -> str:
    """A distribution name as the import name it usually has: ``My-Pkg`` -> ``my_pkg``."""
    return re.sub(r"[-_.]+", "_", name).lower()


def _manifest(root: Path) -> dict:
    path = root / "pyproject.toml"
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_MANIFEST_BYTES:
            return {}
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _table(data: object, *keys: str) -> object:
    for key in keys:
        data = data.get(key) if isinstance(data, dict) else None
    return data


def project(root: Path) -> str | None:
    """The checkout's own project name, normalised, or None."""
    data = _manifest(root)
    for name in (_table(data, "project", "name"), _table(data, "tool", "poetry", "name")):
        if isinstance(name, str) and name.strip():
            return normal(name.strip())
    return None


def declared(root: Path) -> frozenset[str]:
    """Every dependency ``root``'s ``pyproject.toml`` declares, normalised."""
    data = _manifest(root)
    specs: list[object] = []
    for found in (
        _table(data, "project", "dependencies"),
        *(_values(_table(data, "project", "optional-dependencies"))),
        *(_values(_table(data, "dependency-groups"))),
    ):
        specs.extend(found if isinstance(found, list) else ())
    names = {m.group(1) for s in specs if isinstance(s, str) and (m := _REQUIREMENT.match(s))}
    poetry = _table(data, "tool", "poetry")
    for table in (
        _table(poetry, "dependencies"),
        *(_table(g, "dependencies") for g in _values(_table(poetry, "group"))),
    ):
        names.update(k for k in table if isinstance(k, str)) if isinstance(table, dict) else None
    return frozenset(normal(n) for n in names)


def _values(table: object) -> list:
    return list(table.values()) if isinstance(table, dict) else []


def _holds(child: Path, pkg: str) -> bool:
    spots = (
        child / "src" / pkg / "__init__.py",
        child / pkg / "__init__.py",
        child / "src" / f"{pkg}.py",
        child / f"{pkg}.py",
    )
    try:
        return any(s.is_file() and not s.is_symlink() for s in spots)
    except OSError:
        return False


class Siblings:
    """The checkouts beside ``repo``, indexed by the project each one says it is."""

    def __init__(self, repo: Path) -> None:
        self._repo = os.path.realpath(repo)
        self._by_project: dict[str, list[Path]] | None = None

    def _index(self) -> dict[str, list[Path]]:
        if self._by_project is None:
            found: dict[str, list[Path]] = {}
            seen: set[str] = set()
            for base in repo_id.roots():
                for folder in (base, *repo_id.groups(base)[:MAX_GROUPS]):
                    for child in repo_id.entries(folder):
                        real = os.path.realpath(child)
                        if len(seen) >= MAX_SIBLINGS or real in seen or real == self._repo:
                            continue
                        if not (_FOLDER.fullmatch(child.name) and repo_id.is_checkout(child)):
                            continue
                        seen.add(real)
                        if name := project(child):
                            found.setdefault(name, []).append(child)
            self._by_project = found
        return self._by_project

    def provider(self, pkg: str) -> Path | None:
        """The one sibling that is project ``pkg`` and holds it; None for none or several."""
        named = [c for c in self._index().get(pkg.lower(), ()) if _holds(c, pkg)]
        return named[0] if len(named) == 1 else None
