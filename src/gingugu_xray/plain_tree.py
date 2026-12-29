"""The symbol graph of a directory that is not a git checkout: an installed package.

``scan`` lists a checkout through git. An installed copy (a distribution in a
virtualenv, a folder under ``node_modules``, a module in Go's cache, a module
``terraform init`` fetched) has no git, so this walks it, with the refusals the
scan makes and a few more, because nobody ever looked at these files:

- a symbolic link is never followed and never read, at any depth: a directory
  that is a link is not entered, a file that is one is skipped and named;
- a file over ``extract.MAX_FILE_BYTES`` is skipped and named;
- a name the brain would refuse (``validate.is_valid_path``), or one that is not
  plain UTF-8, is skipped and named;
- hidden folders, ``node_modules`` and ``__pycache__`` below the root are not
  entered (a nested ``node_modules`` is other packages, each found by its own name);
- a tree past ``MAX_FILES`` source files, ``MAX_TREE_BYTES`` or ``MAX_DIRS``
  folders is refused whole (``Unreadable``): a graph of part of a package would
  say "reaches nothing" about the part it never read.

Nothing in the tree is imported or run. The graph is built by the same adapters
through ``extract.extract_sources`` with a parse cache of its own, and cached in
the state directory under a fingerprint of the listing (each file's path, size
and modification time, plus the caller's key: name and version), so a package
that has not changed costs one directory walk.
"""

from __future__ import annotations

import hashlib
import os
from collections.abc import Callable
from pathlib import Path

from . import extract, hook_common, lang, validate
from . import symbols as _sym
from .scan import is_manifest

MAX_FILES = 4000  # django ships ~2,900 .py files, three ~1,300: nearly every package fits
MAX_TREE_BYTES = 64_000_000
MAX_DIRS = 4000
MAX_LEVELS = 24
_NEVER = frozenset({"node_modules", "__pycache__"})
Row = tuple[str, int, int]  # (path under the root, size, mtime in ns)


class Unreadable(Exception):
    """The tree cannot be read whole, so it is not read at all."""


class Deferred(Unreadable):
    """The tree is not cached and the caller has no time left to build it now."""


def _wanted(name: str, extensions: tuple[str, ...], manifests: tuple[str, ...]) -> bool:
    return name.endswith(extensions) or is_manifest(name, manifests)


def listing(root: Path, only: tuple[str, ...] = ()) -> tuple[list[Row], list[tuple[str, str]]]:
    """``(files, skipped)`` under ``root``: every source and manifest file, with what
    was declined and why. ``only`` keeps to those top-level names (a distribution's
    own packages among everything in ``site-packages``). Raises ``Unreadable``."""
    extensions, manifests = lang.extensions(), lang.manifests()
    rows: list[Row] = []
    skipped: list[tuple[str, str]] = []
    total = dirs = 0
    todo: list[tuple[str, int]] = [("", 0)]
    while todo:
        rel, depth = todo.pop()
        dirs += 1
        if dirs > MAX_DIRS:
            raise Unreadable(f"more than {MAX_DIRS} folders")
        try:
            entries = sorted(os.scandir(root / rel if rel else root), key=lambda e: e.name)
        except OSError as exc:
            raise Unreadable(f"cannot list a folder ({type(exc).__name__})") from exc
        for entry in entries:
            path = f"{rel}/{entry.name}" if rel else entry.name
            if not rel and only and entry.name not in only:
                continue
            try:
                if entry.is_symlink():
                    if _wanted(entry.name, extensions, manifests):
                        skipped.append((path, "symlink"))
                    continue
                if entry.is_dir(follow_symlinks=False):
                    if entry.name.startswith(".") or entry.name in _NEVER or depth >= MAX_LEVELS:
                        continue
                    todo.append((path, depth + 1))
                    continue
                if not entry.is_file(follow_symlinks=False):
                    continue
                if not _wanted(entry.name, extensions, manifests):
                    continue
                st = entry.stat(follow_symlinks=False)
            except OSError:
                skipped.append((path.replace("\\", "\ufffd"), "unreadable"))
                continue
            if "\\" in path or not _utf8(path) or not validate.is_valid_path(path):
                skipped.append((path.replace("\\", "\ufffd"), "unreadable"))
                continue
            if st.st_size > extract.MAX_FILE_BYTES:
                skipped.append((path, "too_large"))
                continue
            total += st.st_size
            rows.append((path, st.st_size, st.st_mtime_ns))
            if len(rows) > MAX_FILES or total > MAX_TREE_BYTES:
                raise Unreadable(f"more than {MAX_FILES} files or {MAX_TREE_BYTES} bytes")
    return sorted(rows), sorted(set(skipped))


def _utf8(path: str) -> bool:
    try:
        path.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def _read(root: Path, rel: str, size: int) -> bytes | None:
    """The file's bytes, only while it is still the plain file that was listed."""
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    try:
        fd = os.open(root / rel, flags)
    except OSError:
        return None
    try:
        with os.fdopen(fd, "rb") as handle:
            data = handle.read(extract.MAX_FILE_BYTES + 1)
    except OSError:
        return None
    return data if len(data) <= extract.MAX_FILE_BYTES else None


def _touch(path: Path) -> None:
    try:
        os.utime(path)
    except OSError:
        pass


def fingerprint(key: str, rows: list[Row], skipped: list[tuple[str, str]]) -> str:
    h = hashlib.sha256(f"xray-v{extract.EXTRACTOR_VERSION}\nplain\0{key}\n".encode())
    for path, size, mtime in rows:
        h.update(f"{path}\0{size}\0{mtime}\n".encode())
    for path, reason in skipped:
        h.update(f"skip\0{path}\0{reason}\n".encode("utf-8", "replace"))
    return h.hexdigest()


def symbols(
    root: Path,
    key: str,
    state_dir: Path,
    only: tuple[str, ...] = (),
    allow: Callable[[], bool] = lambda: True,
    left_out: Callable[[int], None] = lambda _count: None,
) -> _sym.Symbols:
    """The symbol graph of the plain directory ``root``, cached by its listing.
    ``key`` names what the tree is (a package and its version). A graph not in the
    cache is built only if ``allow()`` says so (else ``Deferred``). Raises ``Unreadable``."""
    rows, skipped = listing(root, only)
    left_out(len(skipped))
    fp = fingerprint(key, rows, skipped)
    digest = hashlib.sha256(f"{root}\0{','.join(only)}".encode()).hexdigest()[:16]
    cache = state_dir / f"xray-installed-{digest}.json"
    data = hook_common._read_json(cache)
    if isinstance(data, dict) and data.get("fingerprint") == fp:
        got = _sym.from_json({k: v for k, v in data.items() if k != "fingerprint"})
        if got is not None:
            _touch(cache)  # in use: the weekly sweep of the state directory leaves it
            return got
    if not allow():
        raise Deferred("not built yet")
    extensions = lang.extensions()
    sources: dict[str, bytes] = {}
    manifests: dict[str, bytes] = {}
    for n, (path, size, _mtime) in enumerate(rows):
        if n % 200 == 199 and not allow():
            raise Deferred("the build budget ran out while reading")
        body = _read(root, path, size)
        if body is None:
            skipped.append((path, "unreadable"))
        elif path.endswith(extensions):
            sources[path] = body
        else:
            manifests[path] = body
    built = extract.extract_sources(
        key, sources, manifests, skipped, state_dir / f"xray-installed-parse-{digest}.json"
    )
    hook_common._write_json(cache, {"fingerprint": fp, **_sym.to_json(built.symbols)})
    return built.symbols
