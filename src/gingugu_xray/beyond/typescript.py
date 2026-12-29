"""TypeScript and JavaScript: an npm package in the sibling checkout that is that package.

The sibling is the package when its root ``package.json`` is named so. Where its
code starts is read the way a bundler would, with one difference: ``main``,
``module`` and ``exports`` usually name build output (``dist/index.js``), and a
checkout holds the source, so a target that is not there is looked for under
``src/`` (and at the root) with a source extension.

A checkout provides the package its root manifest names and each package its
workspaces hold (``workspaces`` in the root manifest: ``packages/*``, a literal
folder), as long as exactly one manifest in it names that package. An ``exports``
key with one ``*`` (``"./*": "./dist/*.js"``) is matched against the subpath.

``item`` is a path inside the package (``lang/ts_out.py``): an exported name,
then members - a method, a field (``Symbols.aliases`` says what it holds),
``return`` (what the function before it returns).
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
MAX_WORKSPACES = 200  # workspace folders whose manifest is read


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


def _workspaces(root: Path) -> list[str]:
    """The folders the root manifest's ``workspaces`` name, relative to ``root``."""
    spec = _manifest(root).get("workspaces")
    spec = spec.get("packages") if isinstance(spec, dict) else spec
    out: list[str] = []
    for pattern in spec if isinstance(spec, list) else ():
        if not isinstance(pattern, str) or len(out) >= MAX_WORKSPACES:
            continue
        base = posixpath.normpath(pattern.removesuffix("/*"))
        if base.startswith("..") or posixpath.isabs(base) or "*" in base:
            continue  # a deeper glob is not expanded
        if pattern.endswith("/*"):
            found = [c.name for c in repo_id.entries(root / base) if _plain_dir(c)]
            out += [f"{base}/{name}" for name in found][: MAX_WORKSPACES - len(out)]
        elif _plain_dir(root / base):
            out.append(base)
    return out


def packages(root: Path) -> dict[str, list[str]]:
    """Package name -> the folders under ``root`` whose manifest names it ("" is the root)."""
    names: dict[str, list[str]] = {}
    for folder in ("", *_workspaces(root)):
        name = _manifest(root / folder).get("name")
        if dep_scan.valid_name(name):
            names.setdefault(name, []).append(folder)
    return names


def _home(root: Path, package: str) -> str | None:
    """The one folder of ``root`` that is ``package``; None for none or several."""
    folders = packages(root).get(package, ())
    return folders[0] if len(folders) == 1 else None


def _starred(exports: dict, sub: str) -> list[str]:
    """What a one-star ``exports`` key (``"./*"``, ``"./features/*.js"``) maps ``sub`` to."""
    out: list[str] = []
    for key, value in exports.items():
        if not (isinstance(key, str) and key.startswith("./") and key.count("*") == 1):
            continue
        pre, post = key[2:].split("*")
        if sub.startswith(pre) and sub.endswith(post) and len(sub) >= len(pre) + len(post):
            star = sub[len(pre) : len(sub) - len(post)]
            out += [leaf.replace("*", star) for leaf in leaves(value)]
    return out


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
        starred = _starred(exports, sub) if isinstance(exports, dict) and declared is None else []
        targets = [*leaves(declared), *starred, sub]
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

    def identity(self, root: Path) -> list[str]:
        return [name for name, folders in packages(root).items() if len(folders) == 1]

    def same(self, declared: str) -> str:
        return declared

    def holds(self, root: Path, package: str) -> bool:
        """A root entry, or (a package used only by subpath has none) any source
        file at the package's root, under ``src/`` or one folder down."""
        home = _home(root, package)
        if home is None:
            return False
        here = root / home
        if entry(_manifest(here), "", lambda p: siblings.any_file(here / p)) is not None:
            return True
        folders = [here, *(c for c in repo_id.entries(here) if _plain_dir(c))][:MAX_FOLDERS]
        return any(
            f.name.endswith(_SOURCE) and siblings.any_file(f)
            for folder in folders
            for f in repo_id.entries(folder)
        )

    def locate(self, root: Path, sym: Symbols, package: str, spec: str, name: str) -> list[Node]:
        home = _home(root, package)
        if home is None:
            return []
        sub = spec[len(package) :].strip("/")
        prefix = f"{home}/" if home else ""
        start = entry(_manifest(root / home), sub, lambda p: prefix + p in sym.defs)
        node = self._definition(sym, prefix + start, name) if start else None
        return [node] if node else []

    @staticmethod
    def _start(sym: Symbols, path: str, parts: list[str]) -> tuple[Node | None, int]:
        """The definition the first segment(s) name in the entry file, and how many
        segments that took: a definition, an alias, ``ns.name``, a default member."""
        head, defs = parts[0], sym.defs.get(path, {})
        if head in defs:
            return (path, head), 1
        if (path, head) in sym.aliases:
            return sym.aliases[(path, head)], 1
        if len(parts) > 1 and (path, f"{head}.{parts[1]}") in sym.aliases:
            return sym.aliases[(path, f"{head}.{parts[1]}")], 2
        return sym.aliases.get((path, f"default.{head}")), 1

    @classmethod
    def _definition(cls, sym: Symbols, path: str, name: str) -> Node | None:
        """Walk ``name`` from the entry file, one segment a step."""
        parts = name.split(".")
        cur, used = cls._start(sym, path, parts)
        for seg in parts[used:]:
            if cur is None:
                return None
            defs = sym.defs.get(cur[0], {})
            if seg == RETURN:  # what the function returns; `new X()` gives an X
                if defs.get(cur[1], ("",))[0] != "class":
                    cur = sym.aliases.get((cur[0], f"{cur[1]}.{RETURN}"))
                continue
            member = f"{cur[1]}.{seg}"  # its own, else inherited or what the field holds
            cur = (cur[0], member) if member in defs else sym.aliases.get((cur[0], member))
        if cur is None or cur[1] not in sym.defs.get(cur[0], {}):
            return None
        if sym.defs[cur[0]][cur[1]][0] != "class":
            return cur
        ctor = f"{cur[1]}.constructor"  # `new X()` runs it; a class without one has no body to run
        return (cur[0], ctor) if ctor in sym.defs[cur[0]] else cur

    def shown(self, spec: str, name: str) -> str:
        return f"{spec}.{name}"


READER = TypeScriptReader()
