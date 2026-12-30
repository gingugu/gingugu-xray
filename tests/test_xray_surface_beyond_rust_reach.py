# ruff: noqa: E501 - Rust sources are kept one line to a file where that reads best
"""What another crate can and cannot reach in a Rust checkout, and which checkout it is.

Only a ``pub use`` is a re-export: a private ``use`` brings a name into the module
for the module alone. A checkout that is a Cargo workspace provides each member
crate, and a module placed by ``#[path]`` is where the attribute says.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from gingugu_xray import surface_tool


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
def roots(tmp_path: Path, monkeypatch) -> Path:
    folder = tmp_path / "checkouts"
    monkeypatch.setenv("MEMORY_XRAY_REPOS", str(folder))
    return folder


def _app(roots: Path, body: str, *deps: str) -> dict:
    lines = body.replace("; ", ";\n")  # one call a line: a sink is keyed by its line
    main = f"fn main() {{\n{lines}\n}}\n"
    files = {"src/main.rs": main, "Cargo.toml": _cargo("app", *(deps or ('helper-lib = "1"',)))}
    return surface_tool.answer(str(_repo(roots / "app", files)))


def _sinks(out: dict) -> set[str]:
    [entry] = [e for e in out["entries"] if e["kind"] == "main"]
    return {r["beyond"]["call"] for r in entry["reach"] if r.get("beyond")}


DEEP = 'pub fn open() { std::fs::write("a", "b"); }\npub fn shut() { std::fs::remove_file("a"); }\n'


def test_only_a_pub_use_is_a_re_export(roots: Path):
    lib = "mod deep;\npub use crate::deep::open;\nuse crate::deep::shut;\npub(crate) use crate::deep::shut as inner;\npub fn local() { shut(); inner(); }\n"
    _repo(
        roots / "helper-lib",
        {"Cargo.toml": _cargo("helper-lib"), "src/lib.rs": lib, "src/deep.rs": DEEP},
    )
    out = _app(
        roots, "helper_lib::open(); helper_lib::shut(); helper_lib::inner(); helper_lib::local();"
    )
    assert _sinks(out) == {
        "helper_lib::open",
        "helper_lib::local",
    }  # local() uses its private names itself
    assert out["beyond"]["unresolved"] == {
        "helper_lib": 2
    }  # shut and inner are not this crate's to give


def test_a_pub_glob_re_exports_what_the_module_defines(roots: Path):
    lib = "mod deep;\npub use crate::deep::*;\n"
    _repo(
        roots / "helper-lib",
        {"Cargo.toml": _cargo("helper-lib"), "src/lib.rs": lib, "src/deep.rs": DEEP},
    )
    assert _sinks(_app(roots, "helper_lib::open(); helper_lib::shut();")) == {
        "helper_lib::open",
        "helper_lib::shut",
    }


def test_a_workspace_checkout_provides_its_member_crates(roots: Path):
    files = {
        "Cargo.toml": '[workspace]\nmembers = ["crates/*", "tools/extra"]\n',
        "crates/helper-lib/Cargo.toml": _cargo("helper-lib"),
        "crates/helper-lib/src/lib.rs": DEEP,
        "crates/other/Cargo.toml": _cargo("other"),
        "crates/other/src/lib.rs": "pub fn nothing() {}\n",
        "tools/extra/Cargo.toml": _cargo("extra-kit"),
        "tools/extra/src/lib.rs": 'pub fn kit() { std::fs::write("k", "v"); }\n',
    }
    _repo(roots / "mono", files)
    out = _app(
        roots, "helper_lib::open(); extra_kit::kit();", 'helper-lib = "1"', 'extra-kit = "1"'
    )
    assert _sinks(out) == {"helper_lib::open", "extra_kit::kit"}
    assert out["beyond"]["followed"] == {"extra_kit": "mono", "helper_lib": "mono"}
    note = next(
        r["beyond"]
        for e in out["entries"]
        for r in e["reach"]
        if r.get("beyond", {}).get("call") == "helper_lib::open"
    )
    assert note["path"] == "crates/helper-lib/src/lib.rs"


def test_two_members_with_one_name_are_not_followed(roots: Path):
    files = {
        "Cargo.toml": '[workspace]\nmembers = ["a", "b"]\n',
        "a/Cargo.toml": _cargo("helper-lib"),
        "a/src/lib.rs": DEEP,
        "b/Cargo.toml": _cargo("helper_lib"),
        "b/src/lib.rs": DEEP,
    }
    _repo(roots / "mono", files)
    out = _app(roots, "helper_lib::open();")
    assert out["beyond"]["followed"] == {} and out["beyond"]["not_followed"] == {"helper_lib": 1}


def test_a_module_placed_by_a_path_attribute_is_followed(roots: Path):
    lib = '#[path = "impl/far.rs"]\npub mod near;\n'
    files = {"Cargo.toml": _cargo("helper-lib"), "src/lib.rs": lib, "src/impl/far.rs": DEEP}
    _repo(roots / "helper-lib", files)
    assert _sinks(_app(roots, "helper_lib::near::open();")) == {"helper_lib::near::open"}


def test_a_pub_extern_crate_re_exports_the_whole_crate(roots: Path):
    """``pub extern crate inner_lib as inner;`` is how a facade crate shows its parts."""
    _repo(roots / "inner-lib", {"Cargo.toml": _cargo("inner-lib"), "src/lib.rs": DEEP})
    facade = {
        "Cargo.toml": _cargo("helper-lib", 'inner-lib = "1"'),
        "src/lib.rs": "pub extern crate inner_lib as inner;\n",
    }
    _repo(roots / "helper-lib", facade)
    out = _app(roots, "helper_lib::inner::open();")
    assert out["beyond"]["followed"] == {"helper_lib": "helper-lib", "inner_lib": "inner-lib"}
    note = next(r["beyond"] for e in out["entries"] for r in e["reach"] if r.get("beyond"))
    assert note["through"] == ["helper-lib", "inner-lib"] and note["path"] == "src/lib.rs"


def test_the_prelude_and_the_standard_library_are_never_counted_as_packages(roots: Path):
    body = 'let _v: Vec<u8> = Vec::new(); let _s = String::from("a"); let _b = Box::new(1); let _n = usize::from(1u8); std::mem::drop(_b);'
    out = _app(roots, body)
    assert out["beyond"]["not_followed"] == {} and out["beyond"]["unresolved"] == {}
