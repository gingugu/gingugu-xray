"""The installed copy of a dependency: what actually runs, read where it was installed.

A dependency is rarely checked out beside the repo; it is installed. ``Installed``
finds the copy the analysed repo itself would load, per language, by reading
what the installer left on disk. No tool of the analysed repo is ever run (no
``pip``, ``npm``, ``go``, ``terraform``) and nothing is imported:

=========== ==========================================================
Python      the repo's own virtualenv (``installed_py``)
TS / JS     ``node_modules`` beside the repo's ``package.json`` files
Go          ``vendor/``, else the module cache (``installed_go``)
Terraform   ``.terraform/modules/modules.json`` (``installed_tf``)
=========== ==========================================================

**It comes before any sibling checkout.** A folder beside the repo that says it is
``requests`` must not be read in place of the ``requests`` the repo has installed.
When the installed copy is itself a pointer to a local checkout - an editable
install, ``npm link``, a Go ``replace`` to a path - that checkout is what runs,
so it is what is read (``Copy.checkout``). Only a dependency with nothing
installed falls back to the exactly-one-sibling rule (``siblings``).

Everything found is untrusted: a ``Copy`` is read with the refusals of
``plain_tree`` (no link followed at any depth, caps on files and bytes), its name
and version are validated before they are shown, and a copy that cannot be read
is a package not followed, never an error.
"""

from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass
from pathlib import Path

from . import siblings

MAX_JSON_BYTES = 4_000_000  # a modules.json or a package.json; larger is not one
MAX_INSTALLED = 24  # installed copies of the repo's own dependencies read for one map
MAX_DEEPER = 16  # installed copies read only because another package calls into them
# Seconds one map may spend building graphs of installed copies it has not seen before.
# What does not fit is not read this time (counted, and said); it is cached as it is
# built, so the next map carries on where this one stopped.
BUDGET_S = 45.0
_VERSION = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+!-]{0,39}")
_FOLDER = siblings._FOLDER


@dataclass(frozen=True)
class Copy:
    """One provider found by ``Installed``: where to read, and how to name it."""

    root: Path  # the directory read, and the root the reader's ``locate`` sees
    label: str  # how the answer names it: "installed: requests 2.32.3"
    key: str  # what it is, for the cache: language, name and version
    only: tuple[str, ...] = ()  # the top-level names under ``root`` that are this package
    checkout: bool = False  # a local git checkout the install points at: read through git
    reader: object | None = None  # used in place of the language's reader for this copy
    package: str | None = None  # handed to ``locate`` in place of the caller's package
    declared: tuple | None = None  # its own dependencies, when no manifest at ``root`` says

    @property
    def ident(self) -> tuple:
        return (self.root, self.only)


def version(text: object) -> str:
    """A version as it may be shown: plain characters, else ``?``."""
    return text if isinstance(text, str) and _VERSION.fullmatch(text) else "?"


def plain(base: Path, target: Path) -> bool:
    """Whether ``target`` is a real directory reached from ``base`` through no link:
    every component below ``base`` is checked, not only the last."""
    try:
        rel = target.relative_to(base)
    except ValueError:
        return False
    here = base
    try:
        for part in rel.parts:
            if part in ("..", "."):
                return False
            here = here / part
            if here.is_symlink():
                return False
        return target.is_dir()
    except OSError:
        return False


def read_bytes(path: Path) -> bytes | None:
    """A record file from a package: a real file (never a link) of a sane size."""
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_JSON_BYTES:
            return None
        return path.read_bytes()
    except OSError:
        return None


def load_json(path: Path) -> object:
    """A JSON file from a package as data; None for a link, a big file or bad JSON."""
    data = read_bytes(path)
    try:
        return json.loads(data.decode("utf-8")) if data is not None else None
    except (ValueError, RecursionError):
        return None


def local_checkout(env, target: Path, label: str, key: str, **more) -> Copy | None:
    """A ``Copy`` for a local directory an install points at - only when it is one
    of the sibling checkouts X-ray may read anyway (``Siblings.known``). An install
    record is a file in the repo's environment: whoever wrote it must not be able
    to point the map at a home directory or any other folder of their choosing."""
    known = env.siblings.known(target) if env.siblings is not None else None
    if known is None:
        return None
    return Copy(Path(os.path.realpath(known)), f"{label}: {known.name}", key, checkout=True, **more)


class Installed:
    """What the analysed repo at ``home`` has installed, asked one package at a time."""

    def __init__(self, home: Path) -> None:
        self.home = Path(os.path.realpath(home))
        self.memo: dict = {}  # each language keeps what it has read of the environment
        self.siblings = None  # the follower's sibling index: what a local install may point at
        self.partial = 0  # installed copies read with some files left out (links, size)
        self.spent = 0.0  # seconds this map has spent building graphs of installed copies
        self.deferred = 0  # copies not read because the budget was spent

    def manifest_dirs(self, name: str) -> list[Path]:
        """The folders of the repo that hold a manifest called ``name``, root first."""
        if ("dirs", name) not in self.memo:
            found = {Path(d.path).parent for d in siblings.declared(self.home)}
            found = [self.home / d for d in sorted(found) if (self.home / d / name).is_file()]
            root = [self.home] if (self.home / name).is_file() else []
            self.memo[("dirs", name)] = list(dict.fromkeys([*root, *found]))
        return self.memo[("dirs", name)]

    def find(self, reader, declared: str, package: str, origin: Path, call) -> Copy | None:
        """The copy of ``declared`` to read for ``package``, or None when the repo
        has none installed. ``origin`` is the root of whoever makes the call (the
        repo, or a copy already being read); ``call`` the out-call itself."""
        from . import installed_go, installed_node, installed_py, installed_rust, installed_tf

        finders = {
            "python": installed_py.find,
            "typescript": installed_node.find,
            "go": installed_go.find,
            "terraform": installed_tf.find,
            "rust": installed_rust.find,
        }
        finder = finders.get(reader.lang)
        if finder is None:
            return None
        try:
            return finder(self, declared, package, Path(origin), call)
        except (OSError, ValueError, RecursionError):
            return None


# --- what the follower (``surface_beyond._World``) asks -------------------------------


def pick(world, reader, declared: str, package: str, origin: Path | None, call):
    """Who provides ``package``: what the repo has installed for it (a ``Copy``),
    else the one sibling checkout that is that project (a path), else None."""
    origin = origin if origin is not None else world.installed.home
    copy = world.installed.find(reader, declared, package, origin, call)
    if copy is not None and copy.checkout and not (copy.reader or reader).holds(copy.root, package):
        copy = None  # the checkout an install points at does not hold that package
    return copy if copy is not None else world.siblings.provider(reader, declared, package)


def parts(found) -> tuple[Copy | None, Path | None, object]:
    """``(copy, root, identity)`` of a provider: the identity is what it is read
    and counted under (a checkout by its path, a plain copy by root and names)."""
    if not isinstance(found, Copy):
        return None, found, found
    return found, found.root, (found.root if found.checkout else found.ident)


def full(
    read: dict, copy: Copy | None, max_checkouts: int, depth: int = 1, depth_of: dict | None = None
) -> bool:
    """Whether no more of that kind may be read. Checkouts, the repo's own
    installed dependencies and the installed copies only another package needs
    are capped apart: a dependency's dependencies never use up the room the
    repo's own need."""
    plain = [got for ident, got in read.items() if isinstance(ident, tuple)]
    if copy is None or copy.checkout:
        return len(read) - len(plain) >= max_checkouts
    # By the depth each was asked at, not by what came of it: a copy that could not
    # be read still counts where it was wanted, never against the repo's own room.
    depths = depth_of or {}
    idents = [ident for ident in read if isinstance(ident, tuple)]
    direct = sum(depths.get(ident, 1) <= 1 for ident in idents)
    if depth <= 1:
        return direct >= MAX_INSTALLED
    return len(plain) - direct >= MAX_DEEPER


def graph(env: Installed, copy: Copy | None, root: Path, state_dir: Path, session_id):
    """The symbol graph of a provider: through git for a checkout, by walking for
    a plain installed tree - built only while the map's time budget lasts."""
    from .. import hook_common, plain_tree

    if copy is None or copy.checkout:
        return hook_common.symbols(root, state_dir, session_id)
    started = time.monotonic()
    try:
        allow = lambda: env.spent + (time.monotonic() - started) < BUDGET_S  # noqa: E731

        def left_out(count: int) -> None:
            env.partial += bool(count)

        return plain_tree.symbols(root, copy.key, state_dir, copy.only, allow, left_out)
    except plain_tree.Deferred:
        env.deferred += 1
        raise
    finally:
        env.spent += time.monotonic() - started
