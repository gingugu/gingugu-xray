# ruff: noqa: E501 - Rust sources are kept one line to a file where that reads best
"""The surface map follows a Rust call out of the crate into the sibling crate it lands in.

A binary whose ``main`` calls ``helper_lib::runner::go()`` reaches whatever ``go``
reaches. A sibling is followed only when the caller's ``Cargo.toml`` declares the
crate and exactly one sibling checkout is that crate; anything else is counted.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from gingugu_xray import surface_tool

MAIN = """\
use helper_lib::runner;
use helper_lib::runner::Job;
use helper_lib::shortcut;
use std::process::Command;

fn main() {
    handle();
    make();
    exported();
    quiet();
    lost();
    undeclared::thing();
    std::fs::read_to_string("a");
}

fn handle() { runner::go(); }
fn make() { let j = Job::new(); j.start(); }
fn exported() { shortcut(); helper_lib::Moved::build(); }
fn quiet() { runner::harmless(); }
fn lost() { runner::nope(); }
"""

RUNNER = """\
use std::process::Command;

pub fn go() {
    launch();
}

fn launch() {
    Command::new("true");
}

pub fn harmless() -> u8 { 1 }

pub struct Job;

impl Job {
    pub fn new() -> Job { Job }
    pub fn start(&self) { std::fs::remove_file("x"); }
}
"""

LIB = """\
pub mod runner;
mod deep;
pub use crate::runner::go as shortcut;
pub use crate::deep::Moved;
"""

DEEP = 'pub struct Moved;\nimpl Moved { pub fn build() { std::fs::write("a", "b"); } }\n'


def _cargo(name: str, *deps: str) -> str:
    return f'[package]\nname = "{name}"\nversion = "0.1.0"\n\n[dependencies]\n' + "".join(
        d + "\n" for d in deps
    )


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
    files = {"src/main.rs": MAIN, "Cargo.toml": _cargo("app", 'helper-lib = "1"')}
    return _repo(roots / "app", files)


def _helper(app: Path, folder: str = "helper-repo", name: str = "helper-lib") -> Path:
    files = {
        "Cargo.toml": _cargo(name),
        "src/lib.rs": LIB,
        "src/runner.rs": RUNNER,
        "src/deep.rs": DEEP,
    }
    return _repo(app.parent / folder, files)


def _reaches(out: dict) -> dict[tuple[str, str], dict]:
    [entry] = [e for e in out["entries"] if e["kind"] == "main"]
    return {(r["sink"], r["symbol"]): r for r in entry["reach"]}


def test_a_call_into_a_sibling_crate_carries_that_crates_sinks(app: Path):
    _helper(app)
    out = surface_tool.answer(str(app))
    assert out["ok"] and out["beyond"]["followed"] == {"helper_lib": "helper-repo"}
    found = _reaches(out)
    run = found[("std.process.Command.new", "handle")]
    assert (
        run["category"] == "exec" and run["path"] == "src/main.rs"
    )  # where the crate leaves itself
    assert run["beyond"] == {
        "call": "helper_lib::runner::go",
        "repo": "helper-repo",
        "path": "src/runner.rs",
        "line": 8,
        "hops": 1,
        "through": ["helper-repo"],
    }
    assert "helper_lib::runner::go" in out["text"] and "helper-repo" in out["text"]


def test_a_method_on_a_struct_of_the_crate_is_followed(app: Path):
    _helper(app)
    found = _reaches(surface_tool.answer(str(app)))
    start = found[("std.fs.remove_file", "make")]["beyond"]
    assert (start["call"], start["path"]) == ("helper_lib::runner::Job::start", "src/runner.rs")


def test_a_re_export_and_an_impl_in_another_file_are_followed(app: Path):
    _helper(app)
    found = _reaches(surface_tool.answer(str(app)))
    # `pub use crate::runner::go as shortcut` and `pub use crate::deep::Moved`.
    assert (
        found[("std.process.Command.new", "exported")]["beyond"]["call"] == "helper_lib::shortcut"
    )
    moved = found[("std.fs.write", "exported")]["beyond"]
    assert (moved["call"], moved["path"]) == ("helper_lib::Moved::build", "src/deep.rs")


def test_what_was_not_followed_is_counted_and_std_never_is(app: Path):
    _helper(app)
    beyond = surface_tool.answer(str(app))["beyond"]
    assert beyond["unresolved"] == {"helper_lib": 1}  # runner::nope is no definition there
    assert beyond["not_followed"] == {}  # `undeclared` is no dependency: not an out-call at all
    assert "std" not in beyond["not_followed"] and "std" not in beyond["followed"]


def test_with_no_sibling_every_call_into_the_crate_is_counted(app: Path):
    beyond = surface_tool.answer(str(app))["beyond"]
    assert beyond["followed"] == {} and set(beyond["not_followed"]) == {"helper_lib"}
    assert beyond["not_followed"]["helper_lib"] == 7


def test_a_renamed_dependency_is_followed_under_its_real_name(app: Path):
    (app / "Cargo.toml").write_text(
        _cargo("app", 'helper_lib = { package = "real-helper", version = "1" }')
    )
    subprocess.run(["git", "add", "-A"], cwd=app, check=True, capture_output=True)
    _helper(app, name="real-helper")
    out = surface_tool.answer(str(app))
    assert out["beyond"]["followed"] == {"helper_lib": "helper-repo"}
    assert ("std.process.Command.new", "handle") in _reaches(out)


def test_two_siblings_that_are_the_crate_are_not_followed_at_all(app: Path):
    _helper(app)
    _helper(app, folder="aaa-copy")
    beyond = surface_tool.answer(str(app))["beyond"]
    assert beyond["followed"] == {} and beyond["not_followed"]["helper_lib"] == 7


def test_a_folder_that_only_holds_the_files_is_not_the_crate(app: Path):
    _repo(
        app.parent / "aaa", {"src/lib.rs": "pub mod runner;\n", "src/runner.rs": "pub fn go() {}\n"}
    )
    assert surface_tool.answer(str(app))["beyond"]["followed"] == {}


def _link(app: Path, name: str, nxt: str | None) -> Path:
    body = (
        f"pub fn fire() {{ {nxt}::fire(); }}\n"
        if nxt
        else 'pub fn fire() { std::process::Command::new("true"); }\n'
    )
    files = {"Cargo.toml": _cargo(name, *([f'{nxt} = "1"'] if nxt else [])), "src/lib.rs": body}
    return _repo(app.parent / f"{name}-repo", files)


def test_a_call_is_followed_three_crates_deep(app: Path):
    for name, nxt in (("one", "two"), ("two", "three"), ("three", None)):
        _link(app, name, nxt)
    (app / "src" / "main.rs").write_text("fn main() { one::fire(); }\n")
    (app / "Cargo.toml").write_text(_cargo("app", 'one = "1"'))
    subprocess.run(["git", "add", "-A"], cwd=app, check=True, capture_output=True)
    out = surface_tool.answer(str(app))
    assert out["beyond"]["followed"] == {
        "one": "one-repo",
        "three": "three-repo",
        "two": "two-repo",
    }
    note = _reaches(out)[("std.process.Command.new", "main")]["beyond"]
    assert note["call"] == "one::fire" and note["repo"] == "three-repo"
    assert note["through"] == ["one-repo", "two-repo", "three-repo"]
