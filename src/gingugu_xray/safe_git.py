"""The environment and options that stop a checkout's own git config running a command.

X-ray runs git inside whatever checkout it is pointed at. ``git clone`` does not
carry a ``.git/config``, but an archive or a shared folder does, and several of
its keys name a command git will run on a plain read. Each line below was
measured with a planted config before it was closed here:

- ``filter.<name>.clean|smudge|process``: run by ``git status`` and by a
  ``git diff`` against the working tree, on any file whose content has to be
  compared. A submodule's own config does the same when the superproject's
  status looks into it.
- hooks, in ``.git/hooks``, at ``core.hooksPath`` or as ``hook.<name>.command``:
  ``post-index-change`` runs whenever a read refreshes the index, which
  ``git diff`` does even with optional locks off.
- a promisor remote (``extensions.partialClone``): reading an object that is not
  there starts a fetch, which runs ``core.sshCommand`` or
  ``remote.<name>.uploadpack``.
- ``diff.<name>.textconv|command`` and ``diff.external``: run by anything that
  renders a patch.
- ``core.fsmonitor``: run by every index read.

``env`` answers with the environment to run git in, ``flags`` with the options a
subcommand needs. Config overrides travel as ``GIT_CONFIG_KEY_<n>`` /
``GIT_CONFIG_VALUE_<n>`` pairs, never as ``-c key=value``: a filter may be named
``a=b``, and ``-c`` splits at the first ``=``.

A filter key is only overridden when the checkout's own config (the ``local``
and ``worktree`` scopes, and any file they include) sets it, and it is set back
to what the user's own config says, or to nothing. So a filter the user
installed for themselves - git LFS in ``~/.gitconfig`` - keeps working, and a
checkout can neither add a command nor swap one of the user's for its own. The
one exception is deliberate: a checkout that sets ``lfs.extension.*`` (commands
git-lfs itself would run) has the LFS filter switched off for these reads.

A checkout whose config points its working tree at another directory
(``core.worktree``) is refused outright: git would list and read that directory
as if it were the repo. A submodule's own setting, which git writes and which
names the directory the submodule sits in, is not a redirect and passes.

Known limit: a checkout that sets ``filter.<name>.process`` over a filter the
user defines with ``clean``/``smudge`` only has that filter skipped, so such a
file can read as modified. git has no way to unset a key from outside, and an
empty ``process`` switches the whole filter off (measured).
"""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

CONFIG_TIMEOUT_S = 5
_FIXED_ENV = {
    "GIT_OPTIONAL_LOCKS": "0",  # a read has no business taking index locks
    "GIT_NO_LAZY_FETCH": "1",  # a missing object is missing, not a reason to fetch
    "GIT_ALLOW_PROTOCOL": "none",  # no transport at all, for a git too old for the line above
    "GIT_TERMINAL_PROMPT": "0",
}
_FIXED_CONFIG = (
    ("core.fsmonitor", "false"),
    ("core.hooksPath", "/dev/null"),  # holds no hook on any platform
    ("submodule.recurse", "false"),
)
_FILTER_COMMAND = re.compile(r"^filter\.(.*)\.(?:clean|smudge|process)$", re.S)
_FILTER_REQUIRED = re.compile(r"^filter\.(.*)\.required$", re.S)
_HOOK = re.compile(r"^hook\.(.*)\.(?:command|event)$", re.S)
_LFS_EXTENSION = re.compile(r"^lfs\.extension\.", re.S)
_LFS_FILTER = ("filter.lfs.clean", "filter.lfs.smudge", "filter.lfs.process")
_REPO_SCOPES = frozenset({"local", "worktree"})
_WORKTREE = "core.worktree"
_NO_DRIVERS = ("--no-ext-diff", "--no-textconv")
_NO_SUBMODULES = ("--ignore-submodules=all",)  # their config was never screened
_FLAGS = {
    "diff": (*_NO_DRIVERS, *_NO_SUBMODULES),
    "show": _NO_DRIVERS,
    "log": _NO_DRIVERS,
    "status": _NO_SUBMODULES,
}


class ConfigUnreadable(Exception):
    """git could not list the config, so nothing can be said to be safe."""


def _entries(cwd: Path, env: dict[str, str], timeout: float) -> list[tuple[str, str, str]]:
    """Every ``(scope, key, value)`` in force at ``cwd``, in git's own order."""
    try:
        proc = subprocess.run(
            ["git", "config", "--show-scope", "-z", "--list"],
            cwd=cwd,
            env=env,
            capture_output=True,
            check=False,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        raise ConfigUnreadable(f"git config took over {timeout:g}s") from exc
    if proc.returncode != 0:
        detail = proc.stderr.decode(errors="replace").strip().splitlines()[:1]
        raise ConfigUnreadable("; ".join(detail) or f"git config exited {proc.returncode}")
    tokens = proc.stdout.decode("utf-8", "surrogateescape").split("\0")
    found = []
    for scope, pair in zip(tokens[0::2], tokens[1::2], strict=False):
        key, _, value = pair.partition("\n")
        found.append((scope, key, value))
    return found


def overrides(entries: list[tuple[str, str, str]]) -> list[tuple[str, str]]:
    """The ``(key, value)`` pairs to force, given the config in force."""
    theirs: dict[str, str] = {}  # filter keys the checkout sets -> the fallback value
    mine: dict[str, str] = {}  # every filter key as the user's own config has it
    hooks: dict[str, None] = {}  # hook names the checkout defines, in order
    lfs_extended = False
    for scope, key, value in entries:
        ours = scope in _REPO_SCOPES
        if _FILTER_COMMAND.match(key) or _FILTER_REQUIRED.match(key):
            if ours:
                theirs[key] = "false" if _FILTER_REQUIRED.match(key) else ""
            else:
                mine[key] = value
        elif ours and (hook := _HOOK.match(key)):
            hooks[hook.group(1)] = None
        elif ours and _LFS_EXTENSION.match(key):
            lfs_extended = True
    out = list(_FIXED_CONFIG)
    if lfs_extended:  # git-lfs would run the checkout's extension commands
        out += [(key, "") for key in _LFS_FILTER] + [("filter.lfs.required", "false")]
        theirs = {k: v for k, v in theirs.items() if not k.startswith("filter.lfs.")}
    out += [(key, mine.get(key, fallback)) for key, fallback in theirs.items()]
    out += [(f"hook.{name}.enabled", "false") for name in hooks]
    return out


def env(cwd: Path, timeout: float | None = None) -> dict[str, str]:
    """The environment to run any git subcommand in at ``cwd``.

    Raises ``ConfigUnreadable`` (or ``OSError`` when git cannot be started)
    rather than answer with less than the full set.
    """
    out = {**os.environ, **_FIXED_ENV}
    limit = CONFIG_TIMEOUT_S if timeout is None else min(timeout, CONFIG_TIMEOUT_S)
    entries = _entries(cwd, out, limit)
    pairs = overrides(entries)
    try:  # after any the caller's own environment already carries
        start = max(0, int(out.get("GIT_CONFIG_COUNT", "0")))
    except ValueError:
        start = 0
    for n, (key, value) in enumerate(pairs, start):
        out[f"GIT_CONFIG_KEY_{n}"] = key
        out[f"GIT_CONFIG_VALUE_{n}"] = value
    out["GIT_CONFIG_COUNT"] = str(start + len(pairs))
    if any(scope in _REPO_SCOPES and key == _WORKTREE for scope, key, _ in entries):
        _refuse_a_redirect(cwd, out, limit)  # with every override above in force
    return out


def _checkout_root(cwd: Path) -> Path | None:
    """The nearest directory at or above ``cwd`` holding a ``.git`` entry: where
    git would put the working tree if no config said otherwise."""
    here = Path(os.path.realpath(cwd))
    for folder in (here, *here.parents):
        if (folder / ".git").exists():
            return folder
    return None


def _refuse_a_redirect(cwd: Path, env: dict[str, str], timeout: float) -> None:
    """Raise unless the working tree git will use is the checkout ``cwd`` is in.

    With no ``.git`` above ``cwd`` the repository is either named from outside
    (``GIT_DIR``: the user's choice, let through) or a bare-layout folder whose
    own config then has no business naming a working tree: refused.
    """
    root = _checkout_root(cwd)
    if root is None:
        if env.get("GIT_DIR"):
            return
        raise ConfigUnreadable(
            "a repository with no working tree of its own names one in its config (core.worktree)"
        )
    try:
        proc = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"],
            cwd=cwd,
            env=env,
            capture_output=True,
            check=False,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        raise ConfigUnreadable(f"git rev-parse took over {timeout:g}s") from exc
    named = proc.stdout.decode("utf-8", "surrogateescape").strip()
    try:  # the same folder, however its path is spelled (case folds on macOS)
        same = proc.returncode == 0 and bool(named) and os.path.samefile(named, root)
    except OSError:
        same = False
    if not same:
        raise ConfigUnreadable(
            "the checkout's config points its working tree at another directory (core.worktree)"
        )


def flags(subcommand: str = "") -> tuple[str, ...]:
    """Options to put right after ``subcommand``."""
    return _FLAGS.get(subcommand, ())
