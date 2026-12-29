"""TypeScript and JavaScript: an npm package in the sibling checkout that is that package.

The sibling is the package when its root ``package.json`` is named so. Where its
code starts is read the way a bundler would, with one difference: ``main``,
``module`` and ``exports`` usually name build output (``dist/index.js``), and a
checkout holds the source, so a target that is not there is looked for under
``src/`` (and at the root) with a source extension.

A package inside a monorepo (``packages/x/package.json``) is not a provider:
only the checkout's own root manifest names it. A wildcard ``exports`` key is
not expanded.
"""

from __future__ import annotations

import posixpath
from collections.abc import Callable
from pathlib import Path

from .. import dep_scan, repo_id
from ..lang import jsonc
from ..lang.ts_config import leaves
from ..lang.typescript import ADAPTER
from ..symbols import Symbols
from ..symbols_model import Node
from ..symbols_out import RETURN
from . import Declaring, siblings

_BUILD = ("dist", "build", "lib", "out", "esm", "cjs")  # where a package's output usually lands
_SOURCE = (".ts", ".tsx", ".mts", ".cts", ".js", ".jsx", ".mjs", ".cjs")
_STRIP = (".d.ts", *_SOURCE)
MAX_TRIES = 400  # candidate paths tried for one specifier
MAX_FOLDERS = 64  # folders looked into for any source file at all


def _plain_dir(path: Path) -> bool:
    try:
        return path.is_dir() and not path.is_symlink() and not path.name.startswith(".")
    except OSError:
        return False


def _manifest(root: Path) -> dict:
    data = siblings.read(root / "package.json")
    try:
        parsed = jsonc.loads(data) if data is not None else None
    except ValueError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _stem(path: str) -> str:
    for ext in _STRIP:
        if path.endswith(ext):
            return path[: -len(ext)]
    return path


def _candidates(target: str) -> list[str]:
    """The files ``target`` (a manifest value or a subpath) may be as source."""
    target = posixpath.normpath(target.lstrip("./") or ".")
    if target.startswith("..") or posixpath.isabs(target) or "*" in target:
        return []
    bases = [target] if target != "." else []
    stem = _stem(target) if target != "." else ""
    first, _, rest = stem.partition("/")
    if first in _BUILD and rest:
        bases += [f"src/{rest}", rest]  # build output: the source it was built from
    elif stem and not stem.startswith("src/"):
        bases.append(f"src/{stem}")
    out: list[str] = []
    for base in bases:
        b = _stem(base)
        out += [base] + [b + ext for ext in _SOURCE] + [f"{b}/index{ext}" for ext in _SOURCE]
    return list(dict.fromkeys(out))


def entry(data: dict, sub: str, exists: Callable[[str], bool]) -> str | None:
    """The source file the package's root (``sub`` empty) or a subpath starts in."""
    exports = data.get("exports")
    if sub:
        declared = exports.get(f"./{sub}") if isinstance(exports, dict) else None
        targets = [*leaves(declared), sub]
    else:
        if isinstance(exports, dict) and "." in exports:
            exports = exports["."]
        elif isinstance(exports, dict) and any(str(k).startswith("./") for k in exports):
            exports = None  # a subpath-only map names no root entry
        targets = [*leaves(exports), *leaves(data.get("module")), *leaves(data.get("main"))]
        targets += ["src/index", "index"]
    tried = 0
    for target in targets:
        for path in _candidates(target):
            tried += 1
            if tried > MAX_TRIES:
                return None
            if exists(path):
                return path
    return None


class TypeScriptReader(Declaring):
    lang = "typescript"
    extensions = ADAPTER.extensions

    def identity(self, root: Path) -> str | None:
        name = _manifest(root).get("name")
        return name if dep_scan.valid_name(name) else None

    def same(self, declared: str) -> str:
        return declared

    def holds(self, root: Path, package: str) -> bool:
        """A root entry, or (a package used only by subpath has none) any source
        file at the root, under ``src/`` or one folder down."""
        if entry(_manifest(root), "", lambda p: siblings.any_file(root / p)) is not None:
            return True
        folders = [root, *(c for c in repo_id.entries(root) if _plain_dir(c))][:MAX_FOLDERS]
        return any(
            f.name.endswith(_SOURCE) and siblings.any_file(f)
            for folder in folders
            for f in repo_id.entries(folder)
        )

    def locate(self, root: Path, sym: Symbols, package: str, spec: str, name: str) -> list[Node]:
        sub = spec[len(package) :].strip("/")
        start = entry(_manifest(root), sub, lambda p: p in sym.defs)
        node = self._definition(sym, start, name) if start else None
        return [node] if node else []

    @staticmethod
    def _definition(sym: Symbols, path: str, name: str) -> Node | None:
        made, _, method = name.partition(f".{RETURN}.")
        head, _, rest = made.partition(".")
        home: Node | None = (path, head) if head in sym.defs.get(path, {}) else None
        if head == "default" or home is None:
            home = sym.aliases.get((path, head)) or sym.aliases.get((path, f"default.{head}"))
        if home is None:
            return None
        if method:  # `make.return.send`: the method of the class the function returns
            home = sym.aliases.get((home[0], f"{home[1]}{'.' + rest if rest else ''}.{RETURN}"))
            rest = method
            if home is None:
                return None
        defs = sym.defs.get(home[0], {})
        if rest:
            member = f"{home[1]}.{rest}"
            if member in defs:
                return (home[0], member)
            return sym.aliases.get((home[0], member))  # inherited from a base it extends
        if defs.get(home[1], ("",))[0] != "class":
            return home
        ctor = f"{home[1]}.constructor"  # `new X()` runs it; a class without one has no body to run
        return (home[0], ctor) if ctor in defs else home

    def shown(self, spec: str, name: str) -> str:
        return f"{spec}.{name}"


READER = TypeScriptReader()
