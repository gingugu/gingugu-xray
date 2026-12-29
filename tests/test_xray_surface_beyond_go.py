"""The surface map follows a Go call out of the repo into the module it lands in.

Same rule as for Python (``test_xray_surface_beyond.py``), in Go's terms: the app's
``go.mod`` requires the module, exactly one sibling checkout's ``go.mod`` names it,
and the package directory is there. A call it could not follow is counted.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from gingugu_xray import surface_tool

LIB = "github.com/acme/lib"

APP = """\
package main

import (
	"fmt"
	"os"

	"github.com/acme/lib/util"
	"github.com/acme/lib/util/deep"
	"github.com/ghost/nothing"
)

var shared util.Runner

func handle() {
	fmt.Println(os.Getenv("X"))
	nothing.Do()
	util.Go()
}

func typed(r *util.Runner) {
	r.Start()
}

func local() {
	var r util.Runner
	r.Start()
}

func global() {
	shared.Start()
}

type holder struct {
	run *util.Runner
}

func (h *holder) field() {
	h.run.Start()
}

func build() *util.Runner { return nil }

func chained() {
	build().Start()
}

func made() {
	r := build()
	r.Start()
}

func quiet() {
	util.Harmless()
	deep.Buried()
	util.Missing()
}

func main() {
	handle()
	typed(nil)
	local()
	global()
	h := &holder{}
	h.field()
	chained()
	made()
	quiet()
}
"""

UTIL = """\
package util

import "os/exec"

func Go() error {
	return launch()
}

func launch() error {
	return exec.Command("true").Run()
}

func Harmless() int { return 1 }

type Runner struct{}

func (r *Runner) Start() error {
	return exec.CommandContext(nil, "true").Run()
}
"""

DEEP = 'package deep\n\nimport "os"\n\nfunc Buried() error {\n\treturn os.Remove("x")\n}\n'


def _mod(module: str, *requires: str) -> str:
    lines = "".join(f"require {r} v1.0.0\n" for r in requires)
    return f"module {module}\n\ngo 1.22\n\n{lines}"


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
    files = {"main.go": APP, "go.mod": _mod("example.com/app", LIB, "github.com/ghost/nothing")}
    return _repo(roots / "app", files)


def _lib(app: Path, folder: str = "lib-repo", **more: str) -> Path:
    files = {
        "go.mod": _mod(LIB),
        "util/util.go": UTIL,
        "util/util_test.go": "package util\n\nfunc Go() error { return nil }\n",
        "util/deep/deep.go": DEEP,
        **more,
    }
    return _repo(app.parent / folder, files)


def _reaches(out: dict) -> dict[tuple[str, str], dict]:
    [entry] = [e for e in out["entries"] if e["kind"] == "main"]
    return {(r["sink"], r["symbol"]): r for r in entry["reach"]}


def test_a_call_into_a_sibling_module_carries_that_modules_sinks(app: Path):
    _lib(app)
    out = surface_tool.answer(str(app))
    assert out["ok"] and out["beyond"]["followed"] == {
        f"{LIB}/util": "lib-repo",
        f"{LIB}/util/deep": "lib-repo",
    }
    run = _reaches(out)[("os/exec.Command", "handle")]
    assert run["category"] == "exec" and run["path"] == "main.go"  # where the repo leaves itself
    assert run["beyond"] == {
        "call": f"{LIB}/util.Go",
        "repo": "lib-repo",
        "path": "util/util.go",
        "line": 10,
        "hops": 1,
        "through": ["lib-repo"],
    }
    assert f"{LIB}/util.Go" in out["text"] and "lib-repo" in out["text"]


@pytest.mark.parametrize("caller", ["typed", "local", "global", "holder.field", "chained", "made"])
def test_a_method_on_a_value_of_the_modules_type_is_followed(app: Path, caller: str):
    _lib(app)
    note = _reaches(surface_tool.answer(str(app)))[("os/exec.CommandContext", caller)]["beyond"]
    assert note["call"] == f"{LIB}/util.Runner.Start"
    assert (note["repo"], note["path"], note["line"]) == ("lib-repo", "util/util.go", 18)


def test_what_was_not_followed_is_counted_and_the_standard_library_is_not(app: Path):
    _lib(app)
    out = surface_tool.answer(str(app))
    found, beyond = _reaches(out), out["beyond"]
    assert ("os.Remove", "quiet") in found  # a nested package of the same module
    assert beyond["not_followed"] == {"github.com/ghost/nothing": 1}  # required, nobody is it
    assert beyond["unresolved"] == {f"{LIB}/util": 1}  # util.Missing is no definition there
    assert not {"fmt", "os", "os/exec"} & set(beyond["not_followed"])


def test_a_module_the_app_does_not_require_is_not_followed(app: Path):
    _lib(app)
    (app / "go.mod").write_text(_mod("example.com/app"))
    subprocess.run(["git", "add", "-A"], cwd=app, check=True, capture_output=True)
    out = surface_tool.answer(str(app))
    assert out["beyond"]["followed"] == {}
    assert out["beyond"]["not_followed"][f"{LIB}/util"] == 9  # Go, Start x6, Harmless, Missing
    assert not [key for key in _reaches(out) if key[0].startswith("os/exec")]


def test_two_checkouts_claiming_the_module_are_not_followed_at_all(app: Path):
    _lib(app)
    _lib(app, folder="aaa-lib-copy")
    out = surface_tool.answer(str(app))
    assert out["beyond"]["followed"] == {} and f"{LIB}/util" in out["beyond"]["not_followed"]


def test_a_folder_that_only_contains_the_package_is_not_its_provider(app: Path):
    _repo(app.parent / "aaa", {"util/util.go": UTIL, "go.mod": _mod("github.com/other/thing")})
    assert surface_tool.answer(str(app))["beyond"]["followed"] == {}


def test_a_nested_module_is_not_the_parents_package(app: Path):
    """``util/deep`` with its own go.mod is another module: the parent does not hold it."""
    _lib(app, **{"util/deep/go.mod": _mod(f"{LIB}/util/deep")})
    out = surface_tool.answer(str(app))
    assert f"{LIB}/util/deep" not in out["beyond"]["followed"]
    assert ("os.Remove", "quiet") not in _reaches(out)


# --- more than one module deep ------------------------------------------------

CHAIN = 'package core\n\nimport "{nxt}/core"\n\nfunc Fire() error {{\n\treturn core.Fire()\n}}\n'
LEAF = (
    'package core\n\nimport "os/exec"\n\nfunc Fire() error {\n\treturn exec.Command("x").Run()\n}\n'
)


def _link(app: Path, name: str, nxt: str | None) -> Path:
    module = f"example.com/{name}"
    body = CHAIN.format(nxt=f"example.com/{nxt}") if nxt else LEAF
    files = {"go.mod": _mod(module, *([f"example.com/{nxt}"] if nxt else [])), "core/core.go": body}
    return _repo(app.parent / f"{name}-repo", files)


def test_a_call_is_followed_through_the_modules_that_module_calls(app: Path):
    _link(app, "one", "two")
    _link(app, "two", "three")
    _link(app, "three", None)
    (app / "main.go").write_text(
        'package main\n\nimport "example.com/one/core"\n\nfunc main() {\n\tcore.Fire()\n}\n'
    )
    (app / "go.mod").write_text(_mod("example.com/app", "example.com/one"))
    subprocess.run(["git", "add", "-A"], cwd=app, check=True, capture_output=True)
    out = surface_tool.answer(str(app))
    note = _reaches(out)[("os/exec.Command", "main")]["beyond"]
    assert note["call"] == "example.com/one/core.Fire"
    assert (note["repo"], note["path"], note["line"]) == ("three-repo", "core/core.go", 6)
    assert note["through"] == ["one-repo", "two-repo", "three-repo"]


# --- two languages in one checkout ---------------------------------------------

PY = """\
from helper_pkg import runner


def handle():
    return runner.go()


if __name__ == "__main__":
    handle()
"""
RUNNER = "import subprocess\n\n\ndef go():\n    return subprocess.run(['true'])\n"


def test_a_checkout_with_two_languages_follows_both(app: Path):
    _lib(app)
    (app / "tool.py").write_text(PY)
    (app / "pyproject.toml").write_text(
        '[project]\nname = "app"\nversion = "0"\ndependencies = ["helper-pkg"]\n'
    )
    subprocess.run(["git", "add", "-A"], cwd=app, check=True, capture_output=True)
    helper = {
        "pyproject.toml": '[project]\nname = "helper-pkg"\nversion = "0"\ndependencies = []\n',
        "src/helper_pkg/__init__.py": "",
        "src/helper_pkg/runner.py": RUNNER,
    }
    _repo(app.parent / "helper-repo", helper)
    out = surface_tool.answer(str(app))
    assert out["beyond"]["followed"] == {
        f"{LIB}/util": "lib-repo",
        f"{LIB}/util/deep": "lib-repo",
        "helper_pkg": "helper-repo",
    }
    reached = {(r["sink"], r["symbol"]) for e in out["entries"] for r in e["reach"]}
    assert {("subprocess.run", "handle"), ("os/exec.Command", "handle")} <= reached


FACTORY_APP = """\
package main

import "github.com/acme/lib/util"

func made() {
	c := util.New()
	c.Send()
}

func main() {
	made()
}
"""
FACTORY = """\
package util

func New() *Client { return &Client{} }
"""
CLIENT = """\
package util

import "os/exec"

type Client struct{}

func (c *Client) Send() error {
	return exec.Command("true").Run()
}
"""


def test_a_method_on_what_the_other_modules_constructor_returns_is_followed(app: Path):
    """``c := util.New(); c.Send()``: the result type is declared in the other
    module, whose own graph says what ``New`` returns - in another file, too."""
    _lib(app, **{"util/factory.go": FACTORY, "util/client.go": CLIENT})
    (app / "main.go").write_text(FACTORY_APP)
    subprocess.run(["git", "add", "-A"], cwd=app, check=True, capture_output=True)
    out = surface_tool.answer(str(app))
    sent = _reaches(out)[("os/exec.Command", "made")]["beyond"]
    assert sent["call"] == f"{LIB}/util.New.return.Send"
    assert (sent["path"], sent["line"]) == ("util/client.go", 8)
    assert out["beyond"]["unresolved"] == {}
