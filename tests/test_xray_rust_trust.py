# ruff: noqa: E501 - Rust sources are kept one line to a file where that reads best
"""A Rust repo cannot bend the map by what it plants in itself.

The checkout is untrusted. A stray ``Cargo.toml`` must not answer for a crate
Cargo would never link it as, a file built to be slow must not hang the linker,
and a malformed file or manifest must cost only itself.
"""

from __future__ import annotations

import subprocess
import time
from pathlib import Path

import pytest

from gingugu_xray import surface_tool, symbols
from gingugu_xray.beyond import rust as beyond_rust
from gingugu_xray.beyond import siblings
from gingugu_xray.lang.rust import ADAPTER

APP = '[package]\nname = "app"\nversion = "0.1.0"\n[dependencies]\n'
EXEC = 'use std::process::Command;\nfn main() { Command::new("true"); }\n'


def _pkg(name: str) -> str:
    return f'[package]\nname = "{name}"\nversion = "0.1.0"\n'


def _sym(files: dict[str, str], manifests: dict[str, str]) -> symbols.Symbols:
    src = {rel: text.encode() for rel, text in files.items()}
    return ADAPTER.extract(src, {r: t.encode() for r, t in manifests.items()}).symbols


def _sinks(sym: symbols.Symbols) -> set:
    return {(path, name) for path, _scope, name, *_ in sym.sinks}


# --- a crate name answers only as Cargo would link it -----------------------------------


def test_a_package_named_std_does_not_take_the_standard_library():
    alone = _sym({"src/main.rs": EXEC}, {"Cargo.toml": APP})
    planted = _sym(
        {"src/main.rs": EXEC, "x/src/lib.rs": ""},
        {"Cargo.toml": APP, "x/Cargo.toml": _pkg("std")},
    )
    assert _sinks(alone) and _sinks(planted) == _sinks(alone)


CALL = "fn main() { helper_lib::runner::go(); }\n"
STUB = {
    "fixtures/helper-lib/src/lib.rs": "pub mod runner;\n",
    "fixtures/helper-lib/src/runner.rs": "pub fn go() {}\n",
}


def test_a_folder_with_the_right_name_is_not_a_registry_dependency():
    sym = _sym(
        {"src/main.rs": CALL, **STUB},
        {
            "Cargo.toml": APP + 'helper-lib = "1"\n',
            "fixtures/helper-lib/Cargo.toml": _pkg("helper-lib"),
        },
    )
    assert not [e for e in sym.edges if e[2].startswith("fixtures/")]
    assert [(o[2], o[3]) for o in sym.outs] == [("helper_lib.runner", "go")]


@pytest.mark.parametrize(
    "manifests",
    [
        {"Cargo.toml": APP + 'helper-lib = { path = "fixtures/helper-lib" }\n'},
        {
            "Cargo.toml": APP
            + 'helper-lib = { workspace = true }\n[workspace.dependencies]\nhelper-lib = { path = "fixtures/helper-lib" }\n'
        },
        {
            "Cargo.toml": APP
            + 'helper_lib = { package = "real-name", path = "fixtures/helper-lib" }\n'
        },
    ],
)
def test_a_path_dependency_is_the_crate_in_that_folder(manifests: dict):
    name = "real-name" if "real-name" in manifests["Cargo.toml"] else "helper-lib"
    sym = _sym(
        {"src/main.rs": CALL, **STUB}, {**manifests, "fixtures/helper-lib/Cargo.toml": _pkg(name)}
    )
    assert [(e[2], e[3]) for e in sym.edges] == [("fixtures/helper-lib/src/runner.rs", "go")]


# --- built to be slow, or to break --------------------------------------------------------


def test_a_hundred_glob_imports_link_in_no_time():
    lib = "use crate::*;\n" * 100 + "mod a;\nfn f() { x(); }\n"
    began = time.monotonic()
    _sym(
        {"src/lib.rs": lib, "src/a.rs": "use crate::*;\n" * 100 + "fn g() { y(); }\n"},
        {"Cargo.toml": APP},
    )
    assert time.monotonic() - began < 5


def test_a_use_list_nested_to_the_hilt_costs_only_its_file():
    deep = "use a::" + "{b::" * 3000 + "c" + "}" * 3000 + ";\n"
    sym = _sym({"src/main.rs": EXEC + "mod deep;\n", "src/deep.rs": deep}, {"Cargo.toml": APP})
    assert _sinks(sym)


def test_a_manifest_nested_to_the_hilt_is_only_a_malformed_manifest():
    deep = '[package]\nname = "x"\nv = ' + "[" * 5000 + "]" * 5000 + "\n"
    res = ADAPTER.extract(
        {"src/main.rs": EXEC.encode()}, {"Cargo.toml": APP.encode(), "x/Cargo.toml": deep.encode()}
    )
    assert _sinks(res.symbols)


def test_a_library_file_another_crate_claimed_breaks_nothing():
    files = {
        "a/src/lib.rs": '#[path = "../../b/src/lib.rs"]\nmod stolen;\n',
        "b/src/lib.rs": "pub fn f() {}\n",
        "src/main.rs": EXEC + "fn g() { b::f(); }\n",
    }
    manifests = {
        "Cargo.toml": APP + 'b = { path = "b" }\n',
        "a/Cargo.toml": _pkg("a"),
        "b/Cargo.toml": _pkg("b"),
    }
    assert _sinks(_sym(files, manifests))


# --- beyond the crate ---------------------------------------------------------------------


def _repo(folder: Path, files: dict[str, str]) -> Path:
    for rel, text in files.items():
        (folder / rel).parent.mkdir(parents=True, exist_ok=True)
        (folder / rel).write_text(text)
    git = ["git", "-c", "user.email=t@t", "-c", "user.name=t"]
    for args in (["init", "-q"], ["add", "-A"], ["commit", "-q", "-m", "init"]):
        subprocess.run([*git, *args], cwd=folder, check=True, capture_output=True)
    return folder


def test_two_facades_that_pass_a_name_to_each_other_end(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("MEMORY_XRAY_REPOS", str(tmp_path))
    monkeypatch.setenv("CARGO_HOME", str(tmp_path / "no-cargo"))
    _repo(
        tmp_path / "a",
        {"Cargo.toml": _pkg("a") + '[dependencies]\nb = "1"\n', "src/lib.rs": "pub use b::f;\n"},
    )
    _repo(
        tmp_path / "b",
        {"Cargo.toml": _pkg("b") + '[dependencies]\na = "1"\n', "src/lib.rs": "pub use a::f;\n"},
    )
    app = _repo(
        tmp_path / "app",
        {"Cargo.toml": APP + 'a = "1"\n', "src/main.rs": "fn main() { a::f(); }\n"},
    )
    began = time.monotonic()
    out = surface_tool.answer(str(app))
    assert out["ok"] and time.monotonic() - began < 20
    assert out["beyond"]["unresolved"] == {"a": 1}


def test_one_checkouts_rename_does_not_hide_another_crate(tmp_path: Path):
    renamer = tmp_path / "renamer"
    renamer.mkdir()
    (renamer / "Cargo.toml").write_text(
        _pkg("renamer") + '[dependencies]\nlog = { package = "other", version = "1" }\n'
    )
    log = tmp_path / "log"
    (log / "src").mkdir(parents=True)
    (log / "Cargo.toml").write_text(_pkg("log"))
    (log / "src/lib.rs").write_text("")
    reader = beyond_rust.READER
    assert reader.declares(siblings.declared(renamer, own=False), "log") == "other"
    assert reader.holds(log, "log")


def test_a_library_path_or_a_member_cannot_point_out_of_the_checkout(tmp_path: Path):
    outside = tmp_path / "outside"
    (outside / "src").mkdir(parents=True)
    (outside / "Cargo.toml").write_text(_pkg("secret"))
    (outside / "src/lib.rs").write_text("")
    root = tmp_path / "ws"
    root.mkdir()
    (root / "link").symlink_to(outside, target_is_directory=True)
    (root / "Cargo.toml").write_text('[workspace]\nmembers = ["link"' + ', "x/*"' * 500 + "]\n")
    assert beyond_rust.READER.identity(root) == []
    crate = tmp_path / "crate"
    crate.mkdir()
    (crate / "Cargo.toml").write_text(_pkg("crate-x") + '[lib]\npath = "\\\\abs\\\\file.rs"\n')
    assert beyond_rust.READER._lib(crate, "crate_x") == "src/lib.rs"
