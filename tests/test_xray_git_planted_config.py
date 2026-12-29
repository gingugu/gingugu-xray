"""A checkout's own git config cannot make X-ray run a command.

Each test plants real commands in a throwaway repo's ``.git/config`` and first
proves, with plain git, that the plant fires - so a test can only pass because
X-ray's own call held, never because the plant was inert.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from gingugu_xray import bash_state, brief, extract, safe_git, scan

_SCRIPT = """\
import sys
marker, tag, mode = sys.argv[1:4]
with open(marker, "a") as fh:
    fh.write(tag + "\\n")
if mode == "pipe":  # a clean/smudge filter: git feeds the file on stdin
    sys.stdout.buffer.write(sys.stdin.buffer.read())
"""


def _git(repo: Path, *args: str, env: dict | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", "-c", "user.email=t@t", "-c", "user.name=t", *args],
        cwd=repo,
        check=True,
        capture_output=True,
        env=env,
    )


class Plant:
    """A repo with one committed file per filter, and a marker the plants write to."""

    def __init__(self, tmp_path: Path) -> None:
        self.marker = tmp_path / "ran"
        self.clock = 1900000000
        self.script = tmp_path / "plant.py"
        self.script.write_text(_SCRIPT)
        self.repo = tmp_path / "repo"
        self.repo.mkdir()
        _git(self.repo, "init", "-q")
        (self.repo / ".gitattributes").write_text("*.py filter=evil diff=evil\n*.txt filter=inc\n")
        (self.repo / "a.py").write_text("x = 1\n")
        (self.repo / "b.txt").write_text("hi\n")
        (self.repo / "same.cfg").write_text("unchanged\n")
        _git(self.repo, "add", "-A")
        _git(self.repo, "commit", "-q", "-m", "init")

    def command(self, tag: str, mode: str = "pipe") -> str:
        """A command line git can run on any platform: forward slashes throughout."""
        paths = (sys.executable, self.script, self.marker)
        py, script, marker = (Path(p).as_posix() for p in paths)
        return f'"{py}" "{script}" "{marker}" {tag} {mode}'

    def config(self, key: str, value: str) -> None:
        _git(self.repo, "config", key, value)

    def dirty(self) -> None:
        """Same-size edits with a new mtime: git has to run the filter to compare.
        ``same.cfg`` keeps its content and gets a fresh mtime every time, so each
        read has an index entry to refresh - what makes git rewrite the index."""
        self.marker.unlink(missing_ok=True)
        self.clock += 1000
        os.utime(self.repo / "same.cfg", (self.clock, self.clock))
        for name, text in (("a.py", "x = 2\n"), ("b.txt", "ho\n")):
            path = self.repo / name
            path.write_text(text)
            os.utime(path, (1900000000, 1900000000))

    def fired(self) -> set[str]:
        return set(self.marker.read_text().split()) if self.marker.exists() else set()

    def plain(self, *args: str, locks: str = "0") -> set[str]:
        """What plain git runs: the control that proves the plant is live."""
        self.dirty()
        subprocess.run(
            ["git", *args],
            cwd=self.repo,
            capture_output=True,
            check=False,
            stdin=subprocess.DEVNULL,
            env={**os.environ, "GIT_OPTIONAL_LOCKS": locks},
        )
        return self.fired()


def _in_a_config_file(command: str) -> str:
    """``command`` as it must be written inside a quoted config value."""
    return command.replace('"', '\\"')


@pytest.fixture
def plant(tmp_path: Path) -> Plant:
    return Plant(tmp_path)


def _filters(plant: Plant) -> None:
    plant.config("filter.evil.clean", plant.command("clean"))
    plant.config("filter.evil.smudge", plant.command("smudge"))
    plant.config("filter.evil.required", "true")
    included = plant.repo.parent / "inc.cfg"
    included.write_text(
        f'[filter "inc"]\n\tclean = "{_in_a_config_file(plant.command("included"))}"\n'
    )
    plant.config("include.path", included.as_posix())


def test_a_planted_filter_does_not_run_on_status(plant: Plant):
    _filters(plant)
    assert plant.plain("status", "--porcelain") == {"clean", "included"}
    plant.dirty()
    proc = scan.git(plant.repo, "status", "--porcelain=v1", "-z", "--untracked-files=all")
    assert plant.fired() == set()
    assert proc.returncode == 0  # a required filter with no command would be fatal
    assert b"a.py" in proc.stdout and b"b.txt" in proc.stdout  # and status still sees the edits


def test_a_planted_filter_does_not_run_from_the_hooks_or_a_brief(plant: Plant):
    _filters(plant)
    assert plant.plain("diff", "--name-status", "HEAD", "--") == {"clean", "included"}
    plant.dirty()
    assert "a.py" in (bash_state.dirty(plant.repo, 50) or {})
    assert {c.path for c in brief.changes(plant.repo)} >= {"a.py", "b.txt"}
    extract.extract(plant.repo)
    assert plant.fired() == set()


def test_a_planted_textconv_or_external_diff_does_not_run(plant: Plant):
    plant.config("diff.evil.textconv", plant.command("textconv", "quiet"))
    plant.config("diff.external", plant.command("extdiff", "quiet"))
    assert plant.plain("show", "HEAD") == {"textconv"}
    assert plant.plain("diff", "HEAD", "--") == {"extdiff"}
    plant.dirty()
    assert scan.git(plant.repo, "show", "HEAD").returncode == 0
    assert scan.git(plant.repo, "diff", "HEAD", "--").returncode == 0
    assert plant.fired() == set()


def _guarded(plant: Plant, *args: str, locks: str = "1") -> subprocess.CompletedProcess:
    """git in ``safe_git``'s environment alone, with index locks back ON: the
    options must hold without the help ``GIT_OPTIONAL_LOCKS=0`` gives."""
    env = {**safe_git.env(plant.repo), "GIT_OPTIONAL_LOCKS": locks}
    argv = ["git", *args[:1], *safe_git.flags(*args[:1]), *args[1:]]
    return subprocess.run(argv, cwd=plant.repo, env=env, check=True, capture_output=True)


@pytest.mark.skipif(os.name == "nt", reason="a hook is a shell script")
def test_a_planted_hook_does_not_run_even_with_index_locks_on(plant: Plant):
    hooks = plant.repo.parent / "hooks"
    hooks.mkdir()
    hook = hooks / "post-index-change"
    hook.write_text(f"#!/bin/sh\necho hook >> '{plant.marker}'\n")
    hook.chmod(0o755)
    plant.config("core.hooksPath", str(hooks))
    plant.config("hook.planted.command", plant.command("confighook", "quiet"))
    plant.config("hook.planted.event", "post-index-change")
    assert plant.plain("status", "--porcelain", locks="1") == {"hook", "confighook"}
    # `git diff` rewrites the index even with optional locks off.
    assert plant.plain("diff", "--name-status", "HEAD", "--") == {"hook", "confighook"}
    plant.dirty()
    _guarded(plant, "status", "--porcelain")
    _guarded(plant, "diff", "--name-status", "HEAD", "--")
    brief.changes(plant.repo)
    assert plant.fired() == set()


@pytest.mark.parametrize("name", ["a=b", ""])
def test_a_filter_with_an_awkward_name_does_not_run(plant: Plant, name: str):
    """``-c filter.a=b.clean=`` would set ``filter.a``; an empty name is still a name."""
    (plant.repo / ".gitattributes").write_text(f"*.py filter={name}\n")
    _git(plant.repo, "commit", "-q", "-am", "attrs")
    config = plant.repo / ".git" / "config"
    command = _in_a_config_file(plant.command("awkward"))
    config.write_text(config.read_text() + f'[filter "{name}"]\n\tclean = "{command}"\n')
    assert plant.plain("status", "--porcelain") == {"awkward"}
    plant.dirty()
    scan.git(plant.repo, "status", "--porcelain")
    brief.changes(plant.repo)
    assert plant.fired() == set()


def test_a_submodules_own_filter_does_not_run(plant: Plant, tmp_path: Path):
    inner = tmp_path / "inner"
    inner.mkdir()
    _git(inner, "init", "-q")
    (inner / ".gitattributes").write_text("*.py filter=sub\n")
    (inner / "s.py").write_text("y = 1\n")
    _git(inner, "add", "-A")
    _git(inner, "commit", "-q", "-m", "inner")
    _git(
        plant.repo, "-c", "protocol.file.allow=always", "submodule", "add", "-q", str(inner), "sub"
    )
    _git(plant.repo, "commit", "-q", "-m", "sub")
    _git(plant.repo / "sub", "config", "filter.sub.clean", plant.command("submodule"))

    def dirty_inside() -> None:
        plant.dirty()
        (plant.repo / "sub" / "s.py").write_text("y = 2\n")
        os.utime(plant.repo / "sub" / "s.py", (1900000000, 1900000000))

    dirty_inside()
    subprocess.run(
        ["git", "status", "--porcelain"], cwd=plant.repo, capture_output=True, check=True
    )
    assert plant.fired() == {"submodule"}
    dirty_inside()
    scan.git(plant.repo, "status", "--porcelain=v1", "-z", "--untracked-files=all")
    brief.changes(plant.repo)
    assert plant.fired() == set()


@pytest.mark.parametrize("via", ["uploadpack", "sshcommand"])
def test_a_missing_object_does_not_start_a_fetch(plant: Plant, via: str):
    """A checkout can call itself a partial clone, so that reading an object it
    lacks fetches it - through a command its own config names."""
    plant.config("core.repositoryformatversion", "1")
    plant.config("extensions.partialclone", "origin")
    plant.config("remote.origin.promisor", "true")
    if via == "uploadpack":
        plant.config("remote.origin.url", (plant.repo.parent / "nowhere").as_posix())
        plant.config("remote.origin.uploadpack", plant.command("fetch", "quiet"))
    else:
        plant.config("remote.origin.url", "ssh://nowhere.invalid/x.git")
        plant.config("core.sshcommand", plant.command("fetch", "quiet"))
    missing = "1234567890abcdef1234567890abcdef12345678"
    assert plant.plain("cat-file", "-e", f"{missing}^{{commit}}") == {"fetch"}
    plant.dirty()
    assert scan.git(plant.repo, "cat-file", "-e", f"{missing}^{{commit}}").returncode != 0
    scan.git(plant.repo, "show", f"{missing}:a.py")
    scan.git(plant.repo, "cat-file", "--batch", input=f"{missing}\n".encode())
    assert plant.fired() == set()


def test_lfs_extensions_from_a_checkout_switch_the_lfs_filter_off():
    """git-lfs runs ``lfs.extension.<n>.clean`` itself, so the user's own LFS
    filter is not safe to run in a checkout that sets one."""
    entries = [
        ("global", "filter.lfs.clean", "git-lfs clean -- %f"),
        ("global", "filter.lfs.process", "git-lfs filter-process"),
        ("global", "filter.lfs.required", "true"),
        ("local", "lfs.extension.x.clean", "anything"),
    ]
    forced = dict(safe_git.overrides(entries))
    assert forced["filter.lfs.clean"] == forced["filter.lfs.process"] == ""
    assert forced["filter.lfs.smudge"] == "" and forced["filter.lfs.required"] == "false"
    assert "filter.lfs.clean" not in dict(safe_git.overrides(entries[:3]))  # untouched without it


def test_overrides_go_after_any_the_caller_already_set(plant: Plant, monkeypatch):
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", "user.name")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", "kept")
    env = safe_git.env(plant.repo)
    assert env["GIT_CONFIG_KEY_0"] == "user.name" and int(env["GIT_CONFIG_COUNT"]) >= 4
    assert env["GIT_CONFIG_KEY_1"] == "core.fsmonitor"
    assert scan.git(plant.repo, "config", "user.name").stdout.strip() == b"kept"


def test_the_users_own_filter_still_runs_and_a_checkout_cannot_swap_it(plant: Plant, monkeypatch):
    home = plant.repo.parent / "gitconfig"
    mine = _in_a_config_file(plant.command("mine"))
    home.write_text(f'[filter "evil"]\n\tclean = "{mine}"\n')
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(home))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    plant.dirty()
    scan.git(plant.repo, "status", "--porcelain")
    assert plant.fired() == {"mine"}  # the user's own filter is theirs to run

    plant.config("filter.evil.clean", plant.command("swapped"))
    assert plant.plain("status", "--porcelain") == {"swapped"}
    plant.dirty()
    scan.git(plant.repo, "status", "--porcelain")
    assert plant.fired() == {"mine"}  # set back to the user's, not to the checkout's


def test_an_unreadable_config_is_an_error_not_an_unguarded_run(plant: Plant):
    (plant.repo / ".git" / "config").write_text('[filter "evil"\n\tclean = oops\n')
    with pytest.raises(scan.XrayError):
        scan.git(plant.repo, "status", "--porcelain")


def test_a_checkout_that_points_its_working_tree_elsewhere_is_refused(plant: Plant, tmp_path: Path):
    """``core.worktree`` in a checkout's config makes git read another directory
    as if it were the repo: X-ray would list and read someone else's files."""
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "private.py").write_text("TOKEN = 1\n")
    plant.config("core.worktree", str(elsewhere))
    listed = subprocess.run(
        ["git", "ls-files", "--others"], cwd=plant.repo, capture_output=True, check=True
    )
    assert b"private.py" in listed.stdout  # plain git follows the redirect
    with pytest.raises(scan.XrayError, match="working tree"):
        scan.git(plant.repo, "ls-files", "--others")
    with pytest.raises(scan.XrayError):
        scan.toplevel(plant.repo)
    with pytest.raises(scan.XrayError):
        extract.extract(plant.repo)


def test_a_submodules_own_working_tree_setting_is_fine(plant: Plant, tmp_path: Path):
    """git itself writes ``core.worktree`` into a submodule's config, pointing at
    the directory the submodule is checked out in. That is no redirect."""
    inner = tmp_path / "inner"
    inner.mkdir()
    _git(inner, "init", "-q")
    (inner / "s.py").write_text("y = 1\n")
    _git(inner, "add", "-A")
    _git(inner, "commit", "-q", "-m", "inner")
    _git(
        plant.repo, "-c", "protocol.file.allow=always", "submodule", "add", "-q", str(inner), "sub"
    )
    sub = plant.repo / "sub"
    scopes = subprocess.run(
        ["git", "config", "--show-scope", "--get", "core.worktree"],
        cwd=sub,
        capture_output=True,
        check=True,
    )
    assert scopes.stdout.startswith(b"local")  # the rig really has the setting
    assert scan.toplevel(sub) == sub.resolve()
    assert b"s.py" in scan.git(sub, "ls-files").stdout


def test_a_bare_layout_folder_that_names_a_working_tree_is_refused(plant: Plant, tmp_path: Path):
    """An unpacked folder can BE a git dir (HEAD, config, objects, no ``.git``): its
    config naming a working tree elsewhere is the same redirect by another door."""
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "private.py").write_text("TOKEN = 1\n")
    bare = tmp_path / "unpacked"
    _git(tmp_path, "clone", "-q", "--bare", str(plant.repo), str(bare))
    _git(bare, "config", "core.bare", "false")
    _git(bare, "config", "core.worktree", str(elsewhere))
    listed = subprocess.run(
        ["git", "ls-files", "--others"], cwd=bare, capture_output=True, check=False
    )
    assert b"private.py" in listed.stdout  # plain git follows it
    with pytest.raises(scan.XrayError, match="working tree"):
        scan.git(bare, "ls-files", "--others")
