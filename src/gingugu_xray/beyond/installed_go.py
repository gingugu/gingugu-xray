"""Go: the module the build would use - a ``replace``, ``vendor/``, else the module cache.

Read from the analysed repo's own ``go.mod`` (never by running ``go``):

- ``replace M => ../path``: a local directory stands in for the module. It is the
  code that runs, so it is what is followed.
- ``replace M => N v1.2.3``: module ``N`` at that version, from the cache.
- ``vendor/modules.txt`` lists ``M``: the copy under ``vendor/M`` (Go itself
  prefers it over the cache).
- otherwise ``<cache>/<M, case-encoded>@<version>``, the version from the repo's
  ``require`` (which lists indirect modules too), else from the ``go.mod`` of the
  module making the call. The cache is ``$GOMODCACHE``, else ``$GOPATH/pkg/mod``,
  else ``~/go/pkg/mod``.

A vendored or cached copy need not carry a ``go.mod`` naming the import path the
caller used, so the copy is read by a reader that knows which module it is.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

from .. import dep_manifests
from . import go as go_reader
from . import installed as ins
from . import siblings

_MODULE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._~/-]{0,200}")
_VERSION = re.compile(r"v[0-9][A-Za-z0-9.+-]{0,80}")
MAX_LINES = 20000


class _Known(go_reader.GoReader):
    """The Go reader for a copy whose module path is known from outside it."""

    def __init__(self, module: str) -> None:
        super().__init__()
        self._module = module

    def _held(self, root: Path) -> list[tuple[str, str]]:
        return [("", self._module)]  # the copy's root is that module, whatever it says

    def identity(self, root: Path) -> list[str]:
        return [self._module]


def _encode(module: str) -> str:
    """Go's case-encoding of a module path in the cache: ``X`` is ``!x``."""
    return "".join(f"!{c.lower()}" if c.isupper() else c for c in module)


def _replaces(text: str) -> dict[str, tuple[str, str]]:
    """module -> (target, version): a path target has an empty version."""
    out: dict[str, tuple[str, str]] = {}
    block = False
    for raw in text.splitlines()[:MAX_LINES]:
        line = raw.partition("//")[0].strip()
        if block and line.startswith(")"):
            block = False
            continue
        if line.startswith("replace") and line[7:].strip().startswith("("):
            block = True
            continue
        body = line if block else (line[7:].strip() if line.startswith("replace ") else "")
        old, arrow, new = body.partition("=>")
        if not arrow:
            continue
        left, right = old.split(), new.split()
        if left and right:
            out[left[0]] = (right[0], right[1] if len(right) > 1 else "")
    return out


def _plan(env: ins.Installed) -> dict:
    if "go" not in env.memo:
        requires: dict[str, str] = {}
        replaces: dict[str, tuple[Path, str, str]] = {}
        for folder in env.manifest_dirs("go.mod"):
            data = siblings.read(folder / "go.mod")
            text = data.decode("utf-8", "replace") if data else ""
            for entry in dep_manifests.go_mod(text):
                requires.setdefault(entry.name, entry.spec)
            for module, (target, ver) in _replaces(text).items():
                replaces.setdefault(module, (folder, target, ver))
        vendored: dict[str, str] = {}
        listed = siblings.read(env.home / "vendor" / "modules.txt")
        for line in (listed.decode("utf-8", "replace") if listed else "").splitlines()[:MAX_LINES]:
            words = line.split()
            if len(words) >= 3 and words[0] == "#" and words[1] not in ("explicit",):
                vendored.setdefault(words[1], words[2])
        env.memo["go"] = {"requires": requires, "replaces": replaces, "vendored": vendored}
    return env.memo["go"]


def cache_dir() -> Path:
    if os.environ.get("GOMODCACHE"):
        return Path(os.environ["GOMODCACHE"])
    first = (os.environ.get("GOPATH") or "").split(os.pathsep)[0]
    return (Path(first) if first else Path.home() / "go") / "pkg" / "mod"


def _cached(module: str, ver: str, shown: str) -> ins.Copy | None:
    if not _MODULE.fullmatch(module) or ".." in module.split("/") or not _VERSION.fullmatch(ver):
        return None
    base = cache_dir()
    folder = base.joinpath(*f"{_encode(module)}@{ver}".split("/"))
    if not ins.plain(base, folder):
        return None
    key = f"go:{module}@{ver}"
    return ins.Copy(folder, f"installed: {shown} {ver}", key, reader=_Known(shown))


def find(env: ins.Installed, declared: str, package: str, origin: Path, call) -> ins.Copy | None:
    plan = _plan(env)
    if declared.startswith(go_reader._DIR):
        return None  # a replace or go.work folder: the Go reader names that checkout itself
    if declared.startswith(go_reader._MOD):  # a replace to another module at a version
        target = declared[len(go_reader._MOD) :]
        hit = next(((m, r) for m, r in plan["replaces"].items() if r[1] == target), None)
        return _cached(target, hit[1][2], hit[0]) if hit and hit[1][2] else None
    if not _MODULE.fullmatch(declared):
        return None
    reader = _Known(declared)
    replaced = plan["replaces"].get(declared)
    if replaced is not None:
        folder, target, ver = replaced
        if ver:  # another module at a version, read under the path the caller imports
            return _cached(target, ver, declared)
        if not target.startswith(("./", "../")):
            return None
        return ins.local_checkout(folder / target, "replaced", f"go:{declared}", reader=reader)
    ver = plan["vendored"].get(declared)
    if ver is not None:
        vendor = env.home / "vendor"
        folder = vendor.joinpath(*declared.split("/"))
        if ".." in declared.split("/") or not ins.plain(env.home, folder):
            return None
        label = f"vendored: {declared} {ins.version(ver)}"
        return ins.Copy(folder, label, f"go:vendor:{declared}@{ver}", reader=reader)
    ver = plan["requires"].get(declared)
    if ver is None and origin != env.home:  # the calling module's own requirement
        ver = next((d.spec for d in siblings.declared(origin) if d.name == declared), None)
    return _cached(declared, ver, declared) if ver else None
