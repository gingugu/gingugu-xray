"""Every Go shape of a call that lands in another module is followed or counted.

``test_xray_surface_beyond_go.py`` covers the plain call and a method on a typed
value. Here: a package variable, a field, an interface, a chain of calls, a long
selector path, a value two declarations type differently, an import whose
package name is not its last path segment, a type conversion (no call at all),
and the ways a caller says where a module really lives (``replace``, ``go.work``,
a module below the checkout's root).
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from gingugu_xray import hook_common, host, surface_tool
from tests.test_xray_surface_beyond_go import LIB, UTIL, _mod, _reaches, _repo

SHAPES = """\
package util

import "os/exec"

type Doer interface {
	Do() error
}

type Shell struct{}

func (s *Shell) Do() error { return exec.Command("sh").Run() }

type Quiet struct{}

func (q *Quiet) Do() error { return nil }

type Box struct {
	Inner *Runner
	Next  *Box
}

func (b *Box) Runner() *Runner { return b.Inner }

var Default = &Runner{}

var Shared Box

func NewBox() *Box { return &Box{} }

type Kind int
"""

APP = """\
package main

import (
	"github.com/acme/go-tool"
	"github.com/acme/lib/util"
	"github.com/ghost/nothing"
	"gopkg.in/yaml.v3"
)

func variable() {
	util.Default.Start()
}

func field(b *util.Box) {
	b.Inner.Start()
}

func iface(d util.Doer) {
	d.Do()
}

func chain() {
	util.NewBox().Runner().Start()
}

func deep(b *util.Box) {
	b.Next.Inner.Start()
}

func deepVariable() {
	util.Shared.Inner.Start()
}

func unsure(flag bool) {
	if flag {
		x := &util.Runner{}
		_ = x
	} else {
		x := &nothing.Thing{}
		_ = x
	}
	x.Start()
}

func renamed() {
	yaml.Marshal(nil)
	tool.Run()
}

func conversion() {
	_ = util.Kind(3)
}

func main() {
	variable()
	field(nil)
	iface(nil)
	chain()
	deep(nil)
	deepVariable()
	unsure(true)
	renamed()
	conversion()
}
"""
REQUIRES = (LIB, "github.com/ghost/nothing", "gopkg.in/yaml.v3", "github.com/acme/go-tool")


@pytest.fixture
def app(tmp_path: Path, monkeypatch) -> Path:
    roots = tmp_path / "checkouts"
    monkeypatch.setenv("MEMORY_XRAY_REPOS", str(roots))
    files = {"main.go": APP, "go.mod": _mod("example.com/app", *REQUIRES)}
    return _repo(roots / "app", files)


def _lib(app: Path, folder: str = "lib-repo", module: str = LIB, under: str = "") -> Path:
    files = {
        f"{under}go.mod": _mod(module),
        f"{under}util/util.go": UTIL,
        f"{under}util/shapes.go": SHAPES,
    }
    return _repo(app.parent / folder, files)


def _commit(app: Path) -> None:
    subprocess.run(["git", "add", "-A"], cwd=app, check=True, capture_output=True)


START = ("os/exec.CommandContext", "util/util.go", 18)  # Runner.Start's sink


@pytest.mark.parametrize(
    ("caller", "call"),
    [
        ("variable", "Default.Start"),  # a package variable of the other module
        ("field", "Box.Inner.Start"),  # a field of the other module's type
        ("chain", "NewBox.return.Runner.return.Start"),  # two calls past the root
        ("deep", "Box.Next.Inner.Start"),  # three names past a variable
        ("deepVariable", "Shared.Inner.Start"),  # a field of a package variable
    ],
)
def test_a_path_through_the_other_modules_values_is_followed(app: Path, caller: str, call: str):
    _lib(app)
    note = _reaches(surface_tool.answer(str(app)))[(START[0], caller)]["beyond"]
    assert note["call"] == f"{LIB}/util.{call}"
    assert (note["path"], note["line"]) == START[1:]


def test_a_call_on_the_other_modules_interface_reaches_every_implementer(app: Path):
    _lib(app)
    note = _reaches(surface_tool.answer(str(app)))[("os/exec.Command", "iface")]["beyond"]
    assert note["call"] == f"{LIB}/util.Doer.Do"
    assert (note["path"], note["line"]) == ("util/shapes.go", 11)  # Shell.Do; Quiet.Do is silent


def test_what_cannot_be_named_is_counted_under_the_module_it_lands_in(app: Path):
    _lib(app)
    beyond = surface_tool.answer(str(app))["beyond"]
    assert beyond["followed"] == {LIB: "lib-repo"}
    # ``x`` is a util.Runner or a nothing.Thing: one call, counted in both.
    assert beyond["unresolved"] == {f"{LIB}/util": 1}
    assert beyond["not_followed"] == {
        "github.com/ghost/nothing": 1,
        "gopkg.in/yaml.v3": 1,  # used as ``yaml``
        "github.com/acme/go-tool": 1,  # used as ``tool``
    }


def test_no_call_that_leaves_the_repo_is_dropped(app: Path):
    """The hand-over itself: every call in the fixture that lands in another module
    is in ``Symbols.outs``. The conversion ``util.Kind(3)`` is there too - only the
    module that declares ``Kind`` can say it is a type - and is dropped by the reader."""
    _lib(app)
    surface_tool.answer(str(app))
    sym = hook_common.symbols(app, host.state_dir())
    util = f"{LIB}/util"
    assert sorted((o[1], o[2], o[3]) for o in sym.outs) == sorted(
        [
            ("variable", util, "Default.Start"),
            ("field", util, "Box.Inner.Start"),
            ("iface", util, "Doer.Do"),
            ("chain", util, "NewBox"),  # each call of the chain is a call
            ("chain", util, "NewBox.return.Runner"),
            ("chain", util, "NewBox.return.Runner.return.Start"),
            ("deep", util, "Box.Next.Inner.Start"),
            ("deepVariable", util, "Shared.Inner.Start"),
            ("unsure", util, "?"),
            ("unsure", "github.com/ghost/nothing", "?"),
            ("renamed", "gopkg.in/yaml.v3", "Marshal"),
            ("renamed", "github.com/acme/go-tool", "Run"),
            ("conversion", util, "Kind"),
        ]
    )


# --- where the caller says the module lives --------------------------------------


def _followed(app: Path) -> dict:
    out = surface_tool.answer(str(app))
    assert (START[0], "variable") in _reaches(out)
    return out["beyond"]["followed"]


def test_a_replace_to_a_folder_names_the_checkout_whatever_it_calls_itself(app: Path):
    _lib(app, folder="moved-lib", module="example.com/some/fork")
    assert surface_tool.answer(str(app))["beyond"]["followed"] == {}  # by name: nobody
    (app / "go.mod").write_text(
        _mod("example.com/app", *REQUIRES) + f"\nreplace {LIB} => ../moved-lib\n"
    )
    _commit(app)
    assert _followed(app) == {LIB: "moved-lib"}


def test_a_replace_to_another_module_declares_that_module(app: Path):
    _lib(app, folder="fork-repo", module="github.com/fork/lib")
    block = f"\nreplace (\n\t{LIB} v1.0.0 => github.com/fork/lib v1.2.0\n)\n"
    (app / "go.mod").write_text(_mod("example.com/app", *REQUIRES) + block)
    _commit(app)
    assert _followed(app) == {LIB: "fork-repo"}


def test_a_workspace_use_directory_provides_its_module(app: Path):
    _lib(app, folder="work-lib")
    (app / "go.mod").write_text(_mod("example.com/app"))  # not even required
    (app / "go.work").write_text("go 1.22\n\nuse (\n\t.\n\t../work-lib\n)\n")
    _commit(app)
    assert _followed(app) == {LIB: "work-lib"}


def test_a_module_below_the_checkouts_root_is_found(app: Path):
    _lib(app, folder="mono-repo", under="services/lib/")
    out = surface_tool.answer(str(app))
    note = _reaches(out)[(START[0], "variable")]["beyond"]
    assert (note["repo"], note["path"]) == ("mono-repo", "services/lib/util/util.go")
    assert out["beyond"]["followed"] == {LIB: "mono-repo"}


# --- what a file calls a package whose name is not its last path segment ---------


def _names(binds: list, used: list[str], taken: set[str] = frozenset()) -> dict[str, str]:
    from gingugu_xray.lang import go_imports

    raw = {"binds": binds, "calls": [["f", "a", name, "Do", 1] for name in used]}
    return go_imports.names(raw, {}, set(taken))


@pytest.mark.parametrize(
    ("path", "name"),
    [
        ("gopkg.in/yaml.v3", "yaml"),
        ("github.com/mattn/go-sqlite3", "sqlite3"),
        ("github.com/nats-io/nats.go", "nats"),
        ("github.com/acme/thing-go", "thing"),
        ("github.com/go-redis/redis/v8", "redis"),  # the default already: past /v8
    ],
)
def test_a_common_package_name_is_bound_when_the_file_uses_it(path: str, name: str):
    assert _names([["", path]], [name])[name] == path


def test_a_guessed_name_never_hides_what_is_already_there():
    yaml = ["", "gopkg.in/yaml.v3"]
    assert "yaml" not in _names([yaml], [])  # not used as a qualifier: not bound
    assert "yaml" not in _names([yaml], ["yaml"], taken={"yaml"})  # a package variable
    assert _names([yaml, ["", "example.com/yaml"]], ["yaml"])["yaml"] == "example.com/yaml"
    two = _names([yaml, ["", "gopkg.in/yaml.v2"]], ["yaml"])
    assert "yaml" not in two  # two imports offer it: which one is not knowable
    assert _names([["y", "gopkg.in/yaml.v3"]], ["yaml"]) == {"y": "gopkg.in/yaml.v3"}  # aliased
