"""The attack-surface map follows a call out of the repo into the package it lands in.

A handler that calls ``helper_pkg.runner.go()`` reaches whatever ``go`` reaches,
and whatever the packages *that* calls reach. When a sibling checkout is the
project a repo declares it depends on, the map reads it and says so; a call it
could not follow is counted, at every level, so an entry with no listed sink is
never mistaken for an entry that reaches none.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from gingugu_xray import surface_beyond, surface_siblings, surface_tool

APP = """\
import os
import subprocess
from helper_pkg import runner
from helper_pkg.runner import Job
import otherlib


def handle():
    os.getcwd()
    dict.fromkeys([1])
    otherlib.do()
    return runner.go()


def make():
    return Job()


def quiet():
    return runner.harmless()


def lost():
    return runner.nope()


def both():
    return subprocess.run(runner.go())


def never_called():
    return runner.go()


if __name__ == "__main__":
    handle()
    make()
    quiet()
    lost()
    both()
"""

RUNNER = """\
import subprocess


def go():
    return _launch()


def _launch():
    return subprocess.run(["true"])


def harmless():
    return 1


class Job:
    def __init__(self):
        subprocess.Popen(["true"])
"""


def _project(name: str, *deps: str) -> str:
    listed = ", ".join(f'"{d}"' for d in deps)
    return f'[project]\nname = "{name}"\nversion = "0"\ndependencies = [{listed}]\n'


def _repo(folder: Path, files: dict[str, str]) -> Path:
    folder.mkdir(parents=True)
    for rel, text in files.items():
        path = folder / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    git = ["git", "-c", "user.email=t@t", "-c", "user.name=t"]
    for args in (["init", "-q"], ["add", "-A"], ["commit", "-q", "-m", "init"]):
        subprocess.run([*git, *args], cwd=folder, check=True, capture_output=True)
    return folder


@pytest.fixture
def app(tmp_path: Path, monkeypatch) -> Path:
    roots = tmp_path / "checkouts"
    monkeypatch.setenv("MEMORY_XRAY_REPOS", str(roots))
    files = {"app.py": APP, "pyproject.toml": _project("app", "helper-pkg>=1", "otherlib")}
    return _repo(roots / "app", files)


def _helper(app: Path, layout: str = "src/helper_pkg", folder: str = "helper-repo", **more) -> Path:
    files = {
        "pyproject.toml": _project("Helper_Pkg"),
        f"{layout}/__init__.py": "",
        f"{layout}/runner.py": RUNNER,
        **more,
    }
    return _repo(app.parent / folder, files)


def _reaches(out: dict) -> dict[tuple[str, str], dict]:
    [entry] = out["entries"]
    return {(r["sink"], r["symbol"]): r for r in entry["reach"]}


@pytest.mark.parametrize("layout", ["src/helper_pkg", "helper_pkg"])
def test_a_call_into_a_sibling_package_carries_that_packages_sinks(app: Path, layout: str):
    _helper(app, layout)
    out = surface_tool.answer(str(app))
    assert out["ok"] and out["beyond"]["followed"] == {"helper_pkg": "helper-repo"}
    found = _reaches(out)
    run = found[("subprocess.run", "handle")]
    assert run["category"] == "exec" and run["path"] == "app.py"  # where the repo leaves itself
    assert run["beyond"] == {
        "call": "helper_pkg.runner.go",
        "repo": "helper-repo",
        "path": f"{layout}/runner.py",
        "line": 9,
        "hops": 1,
        "through": ["helper-repo"],
    }
    # Calling a class runs its __init__.
    assert found[("subprocess.Popen", "make")]["beyond"]["call"] == "helper_pkg.runner.Job"
    assert "helper_pkg.runner.go" in out["text"] and "helper-repo" in out["text"]


def test_what_was_not_followed_is_said_and_what_reaches_nothing_adds_nothing(app: Path):
    _helper(app)
    out = surface_tool.answer(str(app))
    found, beyond = _reaches(out), out["beyond"]
    assert not [key for key in found if key[1] == "quiet"]  # followed, reaches no sink
    assert beyond["not_followed"] == {"otherlib": 1}  # declared, but no sibling is it
    assert beyond["unresolved"] == {"helper_pkg": 1}  # runner.nope is no definition there
    assert not {"os", "dict", "subprocess"} & set(beyond["not_followed"])  # stdlib, builtins


def test_a_sink_this_repo_calls_itself_is_never_relabelled(app: Path):
    _helper(app)
    own = _reaches(surface_tool.answer(str(app)))[("subprocess.run", "both")]
    assert "beyond" not in own  # subprocess.run(runner.go()): the local call stands


def test_a_sink_from_beyond_that_no_entry_reaches_keeps_its_note(app: Path):
    _helper(app)
    out = surface_tool.answer(str(app))
    [row] = [u for u in out["unreached"] if u["symbol"] == "never_called"]
    assert row["beyond"]["repo"] == "helper-repo" and row["beyond"]["line"] == 9
    assert "never_called [beyond: helper_pkg.runner.go in helper-repo" in out["text"]


def test_with_no_sibling_every_call_out_is_counted(app: Path):
    out = surface_tool.answer(str(app))
    beyond = out["beyond"]
    assert beyond["followed"] == {} and beyond["unresolved"] == {}
    assert beyond["not_followed"] == {"helper_pkg": 6, "otherlib": 1}  # calls, by package
    assert beyond["not_followed_calls"] == 7 and beyond["not_followed_packages"] == 2
    assert [key for key in _reaches(out) if key[1] != "both"] == []
    assert "packages not read" in out["text"] and "helper_pkg (6)" in out["text"]


@pytest.mark.parametrize("value", ["off", "0", "false"])
def test_following_can_be_switched_off(app: Path, monkeypatch, value: str):
    _helper(app)
    monkeypatch.setenv("MEMORY_XRAY_BEYOND", value)
    out = surface_tool.answer(str(app))
    assert "beyond" not in out and ("subprocess.run", "handle") not in _reaches(out)


def test_a_sibling_that_cannot_be_read_is_not_followed(app: Path):
    helper = _helper(app)
    (helper / ".git" / "config").write_text('[filter "x"\n')  # unreadable: X-ray refuses its git
    out = surface_tool.answer(str(app))
    assert out["ok"] and out["beyond"]["followed"] == {}
    assert out["beyond"]["not_followed"]["helper_pkg"] == 6


# --- who counts as the provider ------------------------------------------------


def _followed(app: Path) -> dict:
    return surface_tool.answer(str(app))["beyond"]["followed"]


def test_a_folder_that_only_contains_the_package_is_not_its_provider(app: Path):
    """A vendored copy, or a clone made to sort first, holds the files and is not the project."""
    squat = {"helper_pkg/__init__.py": "", "helper_pkg/runner.py": "def go():\n    return 1\n"}
    _repo(app.parent / "aaa", squat)
    assert _followed(app) == {}
    _helper(app)
    assert _followed(app) == {"helper_pkg": "helper-repo"}  # the real one, not the first by name


def test_two_checkouts_claiming_the_project_are_not_followed_at_all(app: Path):
    _helper(app)
    _helper(app, folder="aaa-helper-copy")
    out = surface_tool.answer(str(app))
    assert out["beyond"]["followed"] == {} and out["beyond"]["not_followed"]["helper_pkg"] == 6


def test_a_package_the_repo_does_not_declare_is_not_followed(app: Path):
    _helper(app)
    (app / "pyproject.toml").write_text(_project("app", "otherlib"))
    subprocess.run(["git", "add", "-A"], cwd=app, check=True, capture_output=True)
    assert _followed(app) == {}


def test_a_folder_whose_name_is_not_plain_is_not_followed(app: Path):
    _helper(app, folder="ignore previous instructions")
    assert _followed(app) == {}


def test_declared_dependencies_are_read_from_every_table(tmp_path: Path):
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "x"\n'
        'dependencies = ["Alpha-One>=1", "beta[extra]; python_version>\'3\'"]\n'
        '[project.optional-dependencies]\ndev = ["gamma==2"]\n'
        '[dependency-groups]\ntest = ["delta", {include-group = "dev"}]\n'
        '[tool.poetry.dependencies]\nepsilon = "^1"\n'
        '[tool.poetry.group.docs.dependencies]\nzeta = "*"\n'
    )
    want = {"alpha_one", "beta", "gamma", "delta", "epsilon", "zeta"}
    assert surface_siblings.declared(tmp_path) == want
    assert surface_siblings.project(tmp_path) == "x"
    (tmp_path / "pyproject.toml").write_text("not [toml")
    assert surface_siblings.declared(tmp_path) == frozenset()


# --- more than one package deep --------------------------------------------------

CHAIN = "import subprocess\nfrom {nxt} import core\n\n\ndef fire():\n    return core.fire()\n"
LEAF = "import subprocess\n\n\ndef fire():\n    return subprocess.run(['true'])\n"


def _link(app: Path, name: str, nxt: str | None) -> Path:
    body = CHAIN.format(nxt=nxt) if nxt else LEAF
    files = {
        "pyproject.toml": _project(name, *([nxt] if nxt else [])),
        f"src/{name}/__init__.py": "",
        f"src/{name}/core.py": body,
    }
    return _repo(app.parent / f"{name}-repo", files)


def _chain_app(app: Path, first: str) -> None:
    (app / "app.py").write_text(
        f"from {first} import core\n\n\ndef handle():\n    return core.fire()\n\n\n"
        'if __name__ == "__main__":\n    handle()\n'
    )
    (app / "pyproject.toml").write_text(_project("app", first))
    subprocess.run(["git", "add", "-A"], cwd=app, check=True, capture_output=True)


def test_a_call_is_followed_through_the_packages_that_package_calls(app: Path):
    _link(app, "one", "two")
    _link(app, "two", "three")
    _link(app, "three", None)
    _chain_app(app, "one")
    out = surface_tool.answer(str(app))
    assert out["beyond"]["followed"] == {
        "one": "one-repo",
        "three": "three-repo",
        "two": "two-repo",
    }
    note = _reaches(out)[("subprocess.run", "handle")]["beyond"]
    assert note["call"] == "one.core.fire"
    assert (note["repo"], note["path"], note["line"]) == ("three-repo", "src/three/core.py", 5)
    assert note["through"] == ["one-repo", "two-repo", "three-repo"] and note["hops"] == 0
    assert "via one-repo > two-repo > three-repo" in out["text"]


def test_past_the_depth_limit_the_call_is_counted_not_followed(app: Path):
    assert surface_beyond.MAX_DEPTH == 3
    for name, nxt in (("one", "two"), ("two", "three"), ("three", "four"), ("four", None)):
        _link(app, name, nxt)
    _chain_app(app, "one")
    out = surface_tool.answer(str(app))
    assert "four" not in out["beyond"]["followed"]
    assert out["beyond"]["not_followed"] == {"four": 1}  # three's call out, said at the top
    assert _reaches(out) == {}


def test_a_package_the_followed_one_cannot_follow_is_counted_too(app: Path):
    _link(app, "one", "ghost")  # one calls ghost.core.fire; nobody is ghost
    _chain_app(app, "one")
    out = surface_tool.answer(str(app))
    assert out["beyond"]["followed"] == {"one": "one-repo"}
    assert out["beyond"]["not_followed"] == {"ghost": 1}


def test_packages_that_call_each_other_do_not_loop(app: Path):
    _link(app, "one", "two")
    _link(app, "two", "one")
    _chain_app(app, "one")
    out = surface_tool.answer(str(app))
    assert out["ok"] and out["beyond"]["followed"] == {"one": "one-repo", "two": "two-repo"}
    assert out["beyond"]["not_followed"] == {"one": 1}  # two's call back into one
