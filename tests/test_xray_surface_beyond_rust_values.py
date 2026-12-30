# ruff: noqa: E501 - Rust sources are kept one line to a file where that reads best
"""Following a Rust value out of the crate: what a function returned, a field, a chain.

``let c = lib::make(); c.send()`` names no type the caller can see: the crate that
defines ``make`` knows what it returns. So the call goes over as "``send`` on
what ``make`` returns" and the providing checkout's own graph finishes it. A call
whose shape cannot be named at all still goes over, as one that is counted.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from gingugu_xray import surface_tool

MAIN = """\
use helper_lib::client::{make, Client, Holder};

fn main() { from_fn(); assoc(); field(todo!()); chain(); deep(); in_macro(); opaque(); }
fn from_fn() { let c = make(); c.send(); }
fn assoc() { let c = Client::build(); c.send(); }
fn field(h: Holder) { h.inner.send(); }
fn chain() { make().send(); }
fn deep() { make().engine.run(); }
fn in_macro() { println!("{:?}", helper_lib::client::loud()); }
fn opaque() { let c = make(); c.send().whatever().more(); }
"""
CLIENT = """\
use std::process::Command;

pub struct Engine;
impl Engine { pub fn run(&self) { Command::new("true"); } }
pub struct Client { pub engine: Engine }
pub struct Holder { pub inner: Client }
impl Client {
    pub fn build() -> Client { todo!() }
    pub fn send(&self) { std::fs::remove_file("x"); }
}
pub fn make() -> Client { todo!() }
pub fn loud() { std::fs::write("a", "b"); }
"""


def _cargo(name: str, *deps: str) -> str:
    listed = "".join(d + "\n" for d in deps)
    return f'[package]\nname = "{name}"\nversion = "0.1.0"\n\n[dependencies]\n{listed}'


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
def out(tmp_path: Path, monkeypatch) -> dict:
    roots = tmp_path / "checkouts"
    monkeypatch.setenv("MEMORY_XRAY_REPOS", str(roots))
    lib = {
        "Cargo.toml": _cargo("helper-lib"),
        "src/lib.rs": "pub mod client;\n",
        "src/client.rs": CLIENT,
    }
    _repo(roots / "helper-lib", lib)
    app = {"src/main.rs": MAIN, "Cargo.toml": _cargo("app", 'helper-lib = "1"')}
    return surface_tool.answer(str(_repo(roots / "app", app)))


def _reach(out: dict) -> dict[str, dict]:
    [entry] = [e for e in out["entries"] if e["kind"] == "main"]
    return {r["symbol"]: r for r in entry["reach"] if r.get("beyond")}


def test_a_method_on_what_a_function_of_the_crate_returned(out: dict):
    got = _reach(out)
    assert got["from_fn"]["beyond"]["call"] == "helper_lib::client::make::return::send"
    assert got["assoc"]["beyond"]["call"] == "helper_lib::client::Client::build::return::send"
    assert got["chain"]["beyond"]["call"] == "helper_lib::client::make::return::send"
    for caller in ("from_fn", "assoc", "chain"):
        assert got[caller]["sink"].startswith("std.fs") and got[caller]["beyond"]["line"] == 9


def test_a_method_on_a_field_of_a_type_from_the_crate(out: dict):
    got = _reach(out)
    assert got["field"]["beyond"]["call"] == "helper_lib::client::Holder::inner::send"
    assert got["deep"]["beyond"]["call"] == "helper_lib::client::make::return::engine::run"
    assert got["deep"]["category"] == "exec"


def test_a_call_inside_a_macro_is_followed_too(out: dict):
    assert _reach(out)["in_macro"]["beyond"]["call"] == "helper_lib::client::loud"


def test_a_shape_nobody_can_name_is_counted_and_nothing_is_dropped(out: dict):
    beyond = out["beyond"]
    assert beyond["followed"] == {"helper_lib": "helper-lib"}
    assert beyond["not_followed"] == {}
    # `c.send().whatever().more()`: send returns nothing the crate declares
    assert beyond["unresolved"] == {"helper_lib": 2}
