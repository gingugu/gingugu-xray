"""Rust: the crate Cargo fetched, the one it vendored, or the path it points at.

Where a crate's source is, found by reading and by running nothing:

- a ``path`` dependency in the repo's ``Cargo.toml`` (``lib = { path = "../lib" }``):
  that folder, when it is a sibling checkout X-ray may read anyway;
- ``vendor/<crate>`` in the repo (``cargo vendor``), when its own ``Cargo.toml``
  names the crate;
- Cargo's registry source: ``$CARGO_HOME/registry/src/<index>/<crate>-<version>``
  (``~/.cargo`` when the variable is unset), at the one version the repo's
  ``Cargo.lock`` records. A crate the lock holds at two versions is followed as
  neither: the lock does not say here which one a given call lands in.

A crate folder is believed only when its own ``Cargo.toml`` names that crate.
What it depends on in turn is read from that manifest, like any checkout's.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

from .. import dep_cargo
from . import installed as ins
from . import siblings

_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")
MAX_INDEXES = 8  # registry indexes under one CARGO_HOME


def _norm(name: str) -> str:
    return name.strip().replace("-", "_").lower()


def cargo_home() -> Path:
    given = os.environ.get("CARGO_HOME")
    return Path(given) if given else Path.home() / ".cargo"


def _named(folder: Path) -> str | None:
    """The crate a folder's own ``Cargo.toml`` says it is, normalised."""
    name = siblings.table(siblings.toml(folder / "Cargo.toml"), "package", "name")
    return _norm(name) if isinstance(name, str) and _NAME.fullmatch(name) else None


def _plan(env: ins.Installed) -> dict:
    if "rust" not in env.memo:
        versions: dict[str, dict[str, str]] = {}  # crate -> {version: name as the lock spells it}
        paths: dict[str, Path] = {}
        for folder in env.manifest_dirs("Cargo.toml"):
            for row in siblings.declared(folder, own=False):
                spec = row.spec.split(" ")[-1] if row.eco == "rust" else ""
                if spec.startswith("path:"):
                    real = row.spec.split(" ", 1)[0].removeprefix("package:")
                    name = real if row.spec.startswith("package:") else row.name
                    paths.setdefault(_norm(name), folder / spec[len("path:") :])
            lock = siblings.read(folder / "Cargo.lock")
            try:
                rows = dep_cargo.cargo_lock(lock.decode("utf-8"), "Cargo.lock") if lock else []
            except (ValueError, RecursionError):
                rows = []
            for name, ver, _deps in rows:
                if _NAME.fullmatch(name):
                    versions.setdefault(_norm(name), {})[ver] = name
        env.memo["rust"] = {"versions": versions, "paths": paths}
    return env.memo["rust"]


def _indexes() -> list[Path]:
    base = cargo_home() / "registry" / "src"
    try:
        found = sorted(p for p in base.iterdir() if p.is_dir() and not p.is_symlink())
    except OSError:
        return []
    return found[:MAX_INDEXES]


def find(env: ins.Installed, declared: str, package: str, origin: Path, call) -> ins.Copy | None:
    want = _norm(declared)
    if not _NAME.fullmatch(declared.strip()):
        return None
    plan = _plan(env)
    pointed = plan["paths"].get(want)
    if pointed is not None:
        return ins.local_checkout(env, pointed, "path", f"rust:{want}")
    for child in sorted((env.home / "vendor").glob(f"{declared.strip()}*"))[:16]:
        if ins.plain(env.home, child) and _named(child) == want:
            ver = siblings.table(siblings.toml(child / "Cargo.toml"), "package", "version")
            label = f"vendored: {declared.strip()} {ins.version(ver)}"
            return ins.Copy(child, label, f"rust:vendor:{want}@{ins.version(ver)}")
    held = plan["versions"].get(want, {})
    if len(held) != 1:
        return None  # not in the lock, or there at more than one version
    [(ver, name)] = held.items()
    if ins.version(ver) == "?":
        return None
    for index in _indexes():
        folder = index / f"{name}-{ver}"
        if ins.plain(index, folder) and _named(folder) == want:
            return ins.Copy(folder, f"installed: {name} {ver}", f"rust:{name}@{ver}")
    return None
