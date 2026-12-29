"""Which sibling checkout provides a package: the rule ``surface_beyond`` follows by.

A folder that merely contains the package proves nothing: a vendored copy, a
stray file or a clone made to be found first would all pass, and whoever is
followed decides what the map says an entry reaches. So a sibling is the
provider only when all of these hold:

- the calling checkout *declares* the dependency in a manifest at its root
  (``dep_scan.declared`` and ``dep_scan.match``, as the dependency map reads them);
- the sibling's own manifest names it that project (the language's
  ``Reader.identity``);
- the sibling really holds the package (``Reader.holds``);
- its folder has a plain name (it is printed to an agent);
- it is the *only* sibling that passes. Two candidates are not followed at all:
  which one is real is not X-ray's to guess.

Siblings are the checkouts directly inside the folders ``repo_id.roots`` lists
and inside their group folders. The copy a repo has *installed* is asked for
first (``beyond/installed.py``); this rule is for what is not installed.
"""

from __future__ import annotations

import fnmatch
import os
import re
import tomllib
from pathlib import Path

from .. import dep_scan, repo_id

MAX_SIBLINGS = 400  # checkouts looked at for one map
MAX_GROUPS = 64  # group folders looked into per search root
MAX_MANIFEST_BYTES = 256_000
MAX_MANIFESTS = 24  # manifest files read at one root (requirements*.txt can be many)
MANIFESTS = dep_scan.MANIFESTS  # the root-level files that declare dependencies
MAX_MANIFEST_FOLDERS = 64  # folders one level down looked into for a manifest
_NOT_OURS = frozenset(
    {"node_modules", "vendor", "venv", "dist", "build", "target", "site-packages"}
)
_FOLDER = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")


def read(path: Path) -> bytes | None:
    """A manifest's bytes: a real file (never a link) of a sane size, or None."""
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_MANIFEST_BYTES:
            return None
        return path.read_bytes()
    except OSError:
        return None


def toml(path: Path) -> dict:
    data = read(path)
    try:
        parsed = tomllib.loads(data.decode("utf-8")) if data is not None else {}
    except (ValueError, RecursionError):  # a manifest nested to the hilt is no manifest
        return {}
    return parsed if isinstance(parsed, dict) else {}


def table(data: object, *keys: str) -> object:
    for key in keys:
        data = data.get(key) if isinstance(data, dict) else None
    return data


def any_file(*spots: Path) -> bool:
    """Whether any of ``spots`` is a real file (a link proves nothing)."""
    try:
        return any(s.is_file() and not s.is_symlink() for s in spots)
    except OSError:
        return False


def declared(root: Path, own: bool = True) -> list[dep_scan.Declared]:
    """Every dependency the manifests at ``root`` declare, those one folder down
    (a repo often keeps a manifest in ``ui/`` or ``backend/``) and each
    ``package.json`` further below (``nested_packages``). Each row's ``path`` says
    where its manifest sits."""
    found: dict[str, bytes] = {}
    folders = [root]
    for child in repo_id.entries(root):
        name = child.name
        if any(fnmatch.fnmatch(name, pattern) for pattern in MANIFESTS):
            if len(found) < MAX_MANIFESTS and (data := read(child)) is not None:
                found[name] = data
        elif len(folders) <= MAX_MANIFEST_FOLDERS and _plain_folder(child):
            folders.append(child)
    for folder in folders[1:]:
        for child in repo_id.entries(folder):
            if any(fnmatch.fnmatch(child.name, pattern) for pattern in MANIFESTS):
                if (data := read(child)) is not None:
                    found[f"{folder.name}/{child.name}"] = data
    for path, data in nested_packages(root).items():
        found.setdefault(path, data)
    return dep_scan.declared(found) + (_also(root) if own else [])


def _also(root: Path) -> list[dep_scan.Declared]:
    """What a language's reader adds to the manifests' own list (a Go ``replace``)."""
    from . import READERS

    rows: list[dep_scan.Declared] = []
    for reader in READERS:
        try:
            rows += getattr(reader, "also_declared", lambda _root: ())(root)
        except Exception:  # noqa: BLE001 - a manifest that trips a reader declares nothing more
            continue
    return rows


MAX_NESTED = 50  # package.json files read below the root
MAX_NESTED_DEPTH = 3  # folders down: ui/, packages/x/, apps/web/client/
_NOT_SOURCE = ("node_modules", "dist", "build", "vendor")


def nested_packages(root: Path) -> dict[str, bytes]:
    """``{path: bytes}`` of each ``package.json`` in a folder below ``root``.

    A JS project often keeps its manifest beside its code, not at the repo root
    (``ui/package.json``), and a monorepo has one per package. A dependency any
    of them declares counts as declared by the checkout: the follower is not
    told which file a call sits in, so the nearest manifest cannot be picked."""
    found: dict[str, bytes] = {}
    level = [(root, "")]
    for _ in range(MAX_NESTED_DEPTH):
        below = []
        for folder, prefix in level:
            for child in repo_id.entries(folder):
                name = child.name
                try:
                    plain = child.is_dir() and not child.is_symlink()
                except OSError:
                    continue
                if not plain or name.startswith(".") or name in _NOT_SOURCE:
                    continue
                rel = f"{prefix}{name}"
                data = read(child / "package.json")
                if data is not None and len(found) < MAX_NESTED:
                    found[f"{rel}/package.json"] = data
                below.append((child, f"{rel}/"))
        level = below[:MAX_SIBLINGS]
    return found


def _plain_folder(child: Path) -> bool:
    """A folder that may hold a manifest of the repo's own: not hidden, not a link,
    not where dependencies or build output live."""
    try:
        return (
            not child.name.startswith(".")
            and child.name not in _NOT_OURS
            and child.is_dir()
            and not child.is_symlink()
        )
    except OSError:
        return False


class Siblings:
    """The checkouts beside ``repo``; each language asks which one is a project."""

    def __init__(self, repo: Path) -> None:
        self._repo = os.path.realpath(repo)
        self._all: list[Path] | None = None
        self._by_identity: dict[str, dict[str, list[Path]]] = {}  # lang -> identity -> checkouts

    def _checkouts(self) -> list[Path]:
        if self._all is None:
            found, seen = [], set()
            for base in repo_id.roots():
                for folder in (base, *repo_id.groups(base)[:MAX_GROUPS]):
                    for child in repo_id.entries(folder):
                        real = os.path.realpath(child)
                        if len(seen) >= MAX_SIBLINGS or real in seen or real == self._repo:
                            continue
                        if _FOLDER.fullmatch(child.name) and repo_id.is_checkout(child):
                            seen.add(real)
                            found.append(child)
            self._all = found
        return self._all

    def provider(self, reader, declared_name: str, package: str) -> Path | None:
        """The one sibling that is project ``declared_name`` in ``reader``'s language
        and holds ``package``; None for none or several."""
        if reader.lang not in self._by_identity:
            index: dict[str, list[Path]] = {}
            for child in self._checkouts():
                try:
                    names = reader.identity(child) or ()
                except Exception:  # noqa: BLE001 - a checkout that cannot say who it is, is nobody
                    names = ()
                for name in (names,) if isinstance(names, str) else names:
                    index.setdefault(name, []).append(child)
            self._by_identity[reader.lang] = index
        named = self._by_identity[reader.lang].get(reader.same(declared_name), ())
        held = [c for c in named if reader.holds(c, package)]
        return held[0] if len(held) == 1 else None

    def known(self, path: Path) -> Path | None:
        """The sibling checkout that IS the folder ``path``, or None: the same plain
        name and the same caps apply as to one found by name."""
        try:
            real = os.path.realpath(path)
        except OSError:
            return None
        return next((c for c in self._checkouts() if os.path.realpath(c) == real), None)
