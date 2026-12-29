"""Rust: the crate Cargo fetched, the one it vendored, or the path it points at.

Where a crate's source is, found by reading and by running nothing:

- a ``path`` dependency in the repo's ``Cargo.toml`` (``lib = { path = "../lib" }``):
  that folder, when it is a sibling checkout X-ray may read anyway;
- the repo's vendor directory (``cargo vendor``), when ``.cargo/config.toml``
  replaces crates.io with it: the folder in it whose ``Cargo.toml`` names the
  crate at the locked version, with its library there. A ``vendor/`` folder
  Cargo is not told to use is not what gets built, and once one is in use the
  registry is not read at all;
- Cargo's registry source: ``$CARGO_HOME/registry/src/<index>/<crate>-<version>``
  (``~/.cargo`` when the variable is unset or not absolute), at the one version
  the repo's ``Cargo.lock`` records as coming from a registry. A crate the lock
  holds at two versions is followed as neither: the lock does not say here which
  one a given call lands in.

A dependency the manifest takes from ``git`` or from a ``path`` is never looked
for in the registry, whatever version it carries: the registry copy of that name
is other code. A crate folder is believed only when its own ``Cargo.toml`` names
that crate. What it depends on in turn is read from that manifest, like any
checkout's.
"""

from __future__ import annotations

import os
import re
import tomllib
from pathlib import Path

from ..lang.rust_cargo import _join
from . import installed as ins
from . import siblings

_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")
MAX_INDEXES = 8  # registry indexes under one CARGO_HOME
MAX_LOCK_BYTES = 4_000_000
MAX_ROWS = 20_000  # `[[package]]` rows, and dependency keys, read for one plan
_FROM_REGISTRY = ("registry+", "sparse+")
_TABLES = ("dependencies", "dev-dependencies", "build-dependencies")


def _norm(name: str) -> str:
    return name.strip().replace("-", "_").lower()


def cargo_home() -> Path:
    given = os.environ.get("CARGO_HOME")
    return Path(given) if given and os.path.isabs(given) else Path.home() / ".cargo"


def _named(folder: Path) -> str | None:
    """The crate a folder's own ``Cargo.toml`` says it is, normalised."""
    name = siblings.table(siblings.toml(folder / "Cargo.toml"), "package", "name")
    return _norm(name) if isinstance(name, str) and _NAME.fullmatch(name) else None


def _tables(doc: dict) -> list[dict]:
    found = [doc.get(k) for k in _TABLES]
    found.append(siblings.table(doc, "workspace", "dependencies"))
    targets = doc.get("target")
    for target in targets.values() if isinstance(targets, dict) else ():
        found += [target.get(k) for k in _TABLES] if isinstance(target, dict) else []
    return [t for t in found if isinstance(t, dict)]


def _lock(folder: Path) -> list[dict]:
    path = folder / "Cargo.lock"
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_LOCK_BYTES:
            return []
        rows = tomllib.loads(path.read_bytes().decode("utf-8")).get("package")
    except (OSError, ValueError, RecursionError):
        return []
    return [r for r in rows[:MAX_ROWS] if isinstance(r, dict)] if isinstance(rows, list) else []


def _plan(env: ins.Installed) -> dict:
    """``versions``: crate -> {version: name as the lock spells it}, registry rows only.
    ``paths``: crate -> the folder a ``path`` dependency points at. ``elsewhere``: crates
    some manifest takes from ``git`` or a ``path``, so never from the registry."""
    if "rust" not in env.memo:
        versions: dict[str, dict[str, str]] = {}
        paths: dict[str, Path] = {}
        elsewhere: set[str] = set()
        for folder in env.manifest_dirs("Cargo.toml"):
            for table in _tables(siblings.toml(folder / "Cargo.toml")):
                for key, spec in list(table.items())[:MAX_ROWS]:
                    if not isinstance(key, str) or not isinstance(spec, dict):
                        continue
                    real = spec.get("package")
                    name = _norm(real if isinstance(real, str) else key)
                    if isinstance(spec.get("path"), str):
                        paths.setdefault(name, folder / spec["path"])
                    if "path" in spec or "git" in spec:
                        elsewhere.add(name)
            for row in _lock(folder):
                name, ver, source = row.get("name"), row.get("version"), row.get("source")
                if not isinstance(name, str) or not _NAME.fullmatch(name):
                    continue
                from_registry = isinstance(source, str) and source.startswith(_FROM_REGISTRY)
                # A row from anywhere else, or a second row for a version, is a crate the
                # lock holds more than once: kept as a version, never as a registry copy.
                held = versions.setdefault(_norm(name), {})
                held[str(ver)] = name if from_registry and str(ver) not in held else ""
        env.memo["rust"] = {"versions": versions, "paths": paths, "elsewhere": elsewhere}
    return env.memo["rust"]


def _indexes() -> list[Path]:
    base = cargo_home() / "registry" / "src"
    try:
        found = sorted(p for p in base.iterdir() if p.is_dir() and not p.is_symlink())
    except OSError:
        return []
    return found[:MAX_INDEXES]


def _vendor(env: ins.Installed) -> dict[str, list[Path]] | None:
    """The crates of the directory ``.cargo/config`` has Cargo take crates.io from, by
    name; None when it replaces nothing. ``config`` is read before ``config.toml``,
    as Cargo does, and only the chain that starts at ``crates-io`` counts."""
    if "rust.vendor" in env.memo:
        return env.memo["rust.vendor"]
    found = None
    for name in ("config", "config.toml"):
        if not (env.home / ".cargo" / name).is_file():
            continue
        if siblings.read(env.home / ".cargo" / name) is None:
            found = {}  # a config that will not be read here: what Cargo builds is not known
            break
        sources = siblings.toml(env.home / ".cargo" / name).get("source")
        sources = sources if isinstance(sources, dict) else {}
        crates_io = sources.get("crates-io")
        if isinstance(crates_io, dict) and "replace-with" in crates_io:
            found = {}  # replaced: by a directory read below, or by a source not read at all
        at, where = "crates-io", None
        for _ in range(MAX_INDEXES):
            source = sources.get(at)
            source = source if isinstance(source, dict) else {}
            where, at = source.get("directory"), source.get("replace-with")
            if not isinstance(at, str):
                break
        if isinstance(where, str) and where and not os.path.isabs(where):
            base = env.home / where
            folders = sorted(base.iterdir())[:MAX_ROWS] if ins.plain(env.home, base) else []
            for child in folders:
                crate = _named(child) if ins.plain(env.home, child) else None
                if crate is not None:
                    found.setdefault(crate, []).append(child)
        break
    env.memo["rust.vendor"] = found
    return found


def _is(folder: Path, want: str, ver: str) -> bool:
    """Whether ``folder`` is crate ``want`` at ``ver`` with its library in it."""
    data = siblings.toml(folder / "Cargo.toml")
    if _named(folder) != want or siblings.table(data, "package", "version") != ver:
        return False
    lib = siblings.table(data, "lib", "path")
    lib = _join("", lib) if isinstance(lib, str) else "src/lib.rs"
    if lib is None:  # a library outside the crate's own folder: not one to read
        return False
    return ins.plain(folder, (folder / lib).parent) and siblings.any_file(folder / lib)


def find(env: ins.Installed, declared: str, package: str, origin: Path, call) -> ins.Copy | None:
    want = _norm(declared)
    if not _NAME.fullmatch(declared.strip()):
        return None
    plan = _plan(env)
    pointed = plan["paths"].get(want)
    if pointed is not None:
        return ins.local_checkout(env, pointed, "path", f"rust:{want}")
    held = plan["versions"].get(want, {})
    if want in plan["elsewhere"] or len(held) != 1:
        return None  # from git, not in the lock, or there at more than one version
    [(ver, name)] = held.items()
    if not name or ins.version(ver) == "?":
        return None  # the lock's one row is not from a registry
    try:
        vendor = _vendor(env)
    except OSError:
        return None
    if vendor is not None:  # Cargo builds from there and nowhere else
        for child in vendor.get(want, ()):
            if _is(child, want, ver):
                return ins.Copy(child, f"vendored: {name} {ver}", f"rust:vendor:{want}@{ver}")
        return None
    for index in _indexes():
        folder = index / f"{name}-{ver}"
        if ins.plain(index, folder) and _is(folder, want, ver):
            return ins.Copy(folder, f"installed: {name} {ver}", f"rust:{name}@{ver}")
    return None
