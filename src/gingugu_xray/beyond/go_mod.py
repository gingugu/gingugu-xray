"""What a checkout's ``go.mod`` and ``go.work`` say about where Go modules live.

Read as data, line by line, through ``siblings.read`` (a real file of a sane
size, never a link). Nothing here runs ``go`` or reads the module cache.

- ``modules``: the modules a checkout holds - its root ``go.mod`` and those up
  to ``MAX_DEPTH`` folders down (a monorepo's ``services/api/go.mod``).
- ``replaces``: the ``replace old => new`` directives of the root ``go.mod``. Go
  itself resolves the import through them, so they are the declaration.
- ``uses``: the ``use`` directories of a root ``go.work``.
"""

from __future__ import annotations

from pathlib import Path

from .. import repo_id
from ..lang import golang
from . import siblings

MAX_DEPTH = 2  # folders below the root a module is looked for in
MAX_MODULES = 64  # modules kept for one checkout
MAX_FOLDERS = 400  # folders looked into for one checkout
_SKIP = frozenset({"vendor", "node_modules", "testdata", "third_party"})


def modules(root: Path) -> list[tuple[str, str]]:
    """``(folder relative to root, module path)`` for each module, the root's first."""
    found: list[tuple[str, str]] = []
    level, seen = [(root, "")], 0
    for _ in range(MAX_DEPTH + 1):
        nxt: list[tuple[Path, str]] = []
        for folder, rel in level:
            data = siblings.read(folder / "go.mod")
            name = golang.module_path(data) if data is not None else None
            if name is not None and len(found) < MAX_MODULES:
                found.append((rel, name))
            for child in repo_id.entries(folder):
                seen += 1
                plain = not child.name.startswith((".", "_")) and child.name not in _SKIP
                if seen > MAX_FOLDERS or not plain or child.is_symlink() or not child.is_dir():
                    continue
                nxt.append((child, f"{rel}/{child.name}" if rel else child.name))
        level = nxt
    return found


def _directives(path: Path, verb: str) -> list[list[str]]:
    """The words of every ``verb ...`` line and ``verb ( ... )`` block line of a file."""
    data = siblings.read(path)
    out: list[list[str]] = []
    inside = False
    for line in data.decode("utf-8", "replace").splitlines() if data is not None else ():
        words = line.split("//", 1)[0].split()
        if not words:
            continue
        if inside:
            inside = words != [")"]
            out += [words] if inside else []
        elif words[0] == verb:
            inside = words[1:] == ["("]
            out += [] if inside or len(words) < 2 else [words[1:]]
    return [[w.strip('"`') for w in row] for row in out]


def replaces(root: Path) -> list[tuple[str, str]]:
    """``(replaced module, what replaces it)``: a module path, or a directory
    written ``./x``, ``../x`` or absolute."""
    out = []
    for words in _directives(root / "go.mod", "replace"):
        if "=>" in words:
            at = words.index("=>")
            if at >= 1 and len(words) > at + 1:
                out.append((words[0], words[at + 1]))
    return out


def uses(root: Path) -> list[str]:
    """The directories a root ``go.work`` puts in the workspace."""
    return [words[0] for words in _directives(root / "go.work", "use") if words]


def is_directory(target: str) -> bool:
    """Whether a ``replace`` target names a directory rather than a module."""
    return target.startswith(("./", "../", "/")) or target in (".", "..")
