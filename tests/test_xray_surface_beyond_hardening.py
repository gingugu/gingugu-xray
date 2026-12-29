# ruff: noqa: E501 - fixture source lines are kept whole
"""What a hostile or awkward neighbour must not be able to do to a map.

Each case comes from a review of the follow: a sibling that crashes a parse, a
sibling's dependencies using up the repo's own allowance, an inline callback
losing the sinks reached beyond the repo, and ``names`` mode printing a name
only a sibling knows.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from gingugu_xray import surface_beyond, surface_tool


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


def _py(name: str, *deps: str) -> str:
    listed = ", ".join(f'"{d}"' for d in deps)
    return f'[project]\nname = "{name}"\nversion = "0"\ndependencies = [{listed}]\n'


@pytest.fixture
def roots(tmp_path: Path, monkeypatch) -> Path:
    folder = tmp_path / "checkouts"
    monkeypatch.setenv("MEMORY_XRAY_REPOS", str(folder))
    return folder


RUN = 'import subprocess\n\n\ndef go():\n    return subprocess.run(["true"])\n'
MAIN = 'from one import core\n\n\ndef handle():\n    return core.go()\n\n\nif __name__ == "__main__":\n    handle()\n'


def _app(roots: Path) -> Path:
    return _repo(roots / "app", {"app.py": MAIN, "pyproject.toml": _py("app", "one")})


def test_a_neighbour_whose_manifest_cannot_be_parsed_breaks_nothing(roots: Path):
    _repo(
        roots / "one-repo",
        {"pyproject.toml": _py("one"), "one/__init__.py": "", "one/core.py": RUN},
    )
    deep = "x = " + "[" * 5000 + "]" * 5000 + "\n"  # a parser recursion bomb
    _repo(roots / "bomb", {"pyproject.toml": deep, "package.json": "[" * 5000})
    _repo(roots / "badgit", {"main.tf": ""})
    (roots / "badgit" / ".git" / "config").write_text('[remote "origin"]\n\turl = http://[x\n')
    out = surface_tool.answer(str(_app(roots)))
    assert out["ok"] and out["beyond"]["followed"] == {"one": "one-repo"}


def test_names_mode_prints_no_name_only_a_neighbour_knows(roots: Path, monkeypatch):
    chain = "from secretlib import inner\n\n\ndef go():\n    return inner.deep()\n"
    _repo(
        roots / "one-repo",
        {"pyproject.toml": _py("one", "secretlib"), "one/__init__.py": "", "one/core.py": chain},
    )
    monkeypatch.setenv("MEMORY_XRAY_BEYOND", "names")
    out = surface_tool.answer(str(_app(roots)))
    assert "secretlib" not in json.dumps(out) and "one-repo" not in json.dumps(out)
    assert out["beyond"]["not_followed"] == {surface_beyond.ELSEWHERE: 1}
    assert out["beyond"]["followed"] == {"one": "(hidden)"}  # this repo names `one` itself


def test_a_neighbours_own_dependencies_cannot_use_up_the_repos_allowance(roots: Path, monkeypatch):
    monkeypatch.setattr(surface_beyond, "MAX_CHECKOUTS", 2)
    imports = "".join(f"from far{i} import m as m{i}\n" for i in range(4))
    calls = "".join(f"    m{i}.f()\n" for i in range(4))
    greedy = f"{imports}\n\ndef go():\n{calls}"
    deps = [f"far{i}" for i in range(4)]
    _repo(
        roots / "one-repo",
        {"pyproject.toml": _py("one", *deps), "one/__init__.py": "", "one/core.py": greedy},
    )
    for i in range(4):
        files = {
            "pyproject.toml": _py(f"far{i}"),
            f"far{i}/__init__.py": "",
            f"far{i}/m.py": RUN.replace("go", "f"),
        }
        _repo(roots / f"far{i}-repo", files)
    two = 'from one import core\nfrom two import core as other\n\n\ndef handle():\n    core.go()\n    return other.go()\n\n\nif __name__ == "__main__":\n    handle()\n'
    _repo(
        roots / "two-repo",
        {"pyproject.toml": _py("two"), "two/__init__.py": "", "two/core.py": RUN},
    )
    app = _repo(roots / "app", {"app.py": two, "pyproject.toml": _py("app", "one", "two")})
    out = surface_tool.answer(str(app))
    # `one` pulls in four more checkouts; `two`, a direct dependency, is still read.
    assert {"one", "two"} <= set(out["beyond"]["followed"])


TS_APP = """\
import { doIt } from "acme-lib";
app.post("/inline", async () => {
  return doIt();
});
"""
TS_LIB = 'import { execSync } from "child_process";\nexport function doIt() { return execSync("true"); }\n'


def test_a_sink_reached_from_an_inline_callback_belongs_to_its_route(roots: Path):
    manifest = json.dumps({"name": "acme-lib", "version": "1.0.0", "main": "index.ts"})
    _repo(roots / "acme-lib-repo", {"package.json": manifest, "index.ts": TS_LIB})
    deps = json.dumps({"name": "app", "version": "1.0.0", "dependencies": {"acme-lib": "*"}})
    app = _repo(roots / "app", {"api.ts": TS_APP, "package.json": deps})
    out = surface_tool.answer(str(app))
    [entry] = [e for e in out["entries"] if e["route"] == "/inline"]
    [reach] = [r for r in entry["reach"] if r["sink"] == "child_process.execSync"]
    assert reach["beyond"]["call"] == "acme-lib.doIt" and reach["hops"] == 0
