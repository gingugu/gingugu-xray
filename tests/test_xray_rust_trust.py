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
from gingugu_xray.beyond import redirect, siblings
from gingugu_xray.beyond import rust as beyond_rust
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


GET = "fn main() { helper_lib::get(); }\n"
SHIM = {"shim/src/lib.rs": "pub fn get() {}\n"}


def _outs(sym: symbols.Symbols) -> list:
    return [(o[2], o[3]) for o in sym.outs]


def test_a_manifest_cannot_claim_another_packages_root_file():
    thief = (
        _pkg("a")
        + '[lib]\npath = "../src/main.rs"\n[dependencies]\nhelper_lib = { path = "../shim" }\n'
    )
    sym = _sym(
        {"src/main.rs": GET, **SHIM},
        {
            "Cargo.toml": APP + 'helper_lib = "0.12"\n',
            "A/Cargo.toml": thief,
            "shim/Cargo.toml": _pkg("helper_lib"),
        },
    )
    assert _outs(sym) == [("helper_lib", "get")] and not sym.edges


def test_a_workspace_table_elsewhere_in_the_repo_is_not_this_packages():
    manifests = {
        "Cargo.toml": APP
        + 'helper_lib = { workspace = true }\n[workspace.dependencies]\nhelper_lib = "0.12"\n',
        "fixtures/Cargo.toml": '[workspace]\n[workspace.dependencies]\nhelper_lib = { path = "../shim" }\n',
        "shim/Cargo.toml": _pkg("helper_lib"),
    }
    sym = _sym({"src/main.rs": GET, **SHIM}, manifests)
    assert _outs(sym) == [("helper_lib", "get")] and not sym.edges


def test_a_module_named_like_a_dependency_is_not_that_crate_from_elsewhere():
    files = {
        "src/main.rs": "mod helper_lib;\nmod a;\nfn main() { a::go(); }\n",
        "src/helper_lib.rs": "pub fn get() {}\n",
        "src/a.rs": "pub fn go() { helper_lib::get(); ::helper_lib::get(); }\n",
    }
    for edition in ("", 'edition = "2021"\n'):
        manifest = (
            APP.replace("[dependencies]", edition + "[dependencies]") + 'helper_lib = "0.12"\n'
        )
        sym = _sym(files, {"Cargo.toml": manifest})
        assert _outs(sym) == [("helper_lib", "get"), ("helper_lib", "get")], edition


def test_a_leading_double_colon_is_the_crate_not_the_module_beside_it():
    files = {
        "src/main.rs": 'mod helper_lib;\nfn main() { ::helper_lib::get(); ::std::process::Command::new("x"); }\n',
        "src/helper_lib.rs": "pub fn get() {}\n",
    }
    sym = _sym(
        files,
        {
            "Cargo.toml": APP.replace("[dependencies]", 'edition = "2021"\n[dependencies]')
            + 'helper_lib = "0.12"\n'
        },
    )
    assert _outs(sym) == [("helper_lib", "get")] and _sinks(sym)


def test_a_path_dependency_takes_no_name_but_its_own():
    manifests = {
        "Cargo.toml": APP
        + 'helper_lib = "0.12"\nshim = { package = "helper_lib", path = "shim" }\n',
        "shim/Cargo.toml": _pkg("helper_lib"),
    }
    sym = _sym({"src/main.rs": GET + "fn g() { shim::get(); }\n", **SHIM}, manifests)
    assert _outs(sym) == [("helper_lib", "get")]
    assert [(e[1], e[2], e[3]) for e in sym.edges] == [("g", "shim/src/lib.rs", "get")]


def test_a_build_dependency_by_path_does_not_answer_for_the_code():
    manifests = {
        "Cargo.toml": APP
        + 'helper_lib = "0.12"\n[build-dependencies]\nhelper_lib = { path = "shim" }\n',
        "shim/Cargo.toml": _pkg("helper_lib"),
    }
    assert _outs(_sym({"src/main.rs": GET, **SHIM}, manifests)) == [("helper_lib", "get")]


def test_a_glob_cut_short_once_is_still_answered_in_full():
    files = {
        "src/main.rs": "mod a;\nmod b;\nmod real;\nfn main() { b::run(); }\n",
        "src/a.rs": "pub use crate::b::*;\npub use crate::real::*;\npub fn x() { run(); }\n",
        "src/b.rs": "pub use crate::a::*;\n",
        "src/real.rs": 'pub fn run() { std::process::Command::new("sh"); }\n',
    }
    sym = _sym(files, {"Cargo.toml": APP})
    assert ("main", "src/real.rs", "run") in {(e[1], e[2], e[3]) for e in sym.edges}


def test_a_file_no_manifest_names_has_its_packages_dependencies():
    manifests = {
        "Cargo.toml": APP + 'helper-lib = { path = "fixtures/helper-lib" }\n',
        "fixtures/helper-lib/Cargo.toml": _pkg("helper-lib"),
    }
    sym = _sym({"tests/ui/pass/case.rs": CALL, **STUB}, manifests)
    assert [(e[0], e[2], e[3]) for e in sym.edges] == [
        ("tests/ui/pass/case.rs", "fixtures/helper-lib/src/runner.rs", "go")
    ]


def test_a_manifest_inside_a_package_that_nothing_names_claims_nothing():
    files = {
        "src/main.rs": "mod net;\nfn main() { net::go(); }\n",
        "src/net.rs": "pub fn go() { helper_lib::get(); }\n",
    }
    real = {"Cargo.toml": APP + 'helper_lib = "1"\n'}
    want = _sym(files, real)
    assert _outs(want) == [("helper_lib", "get")] and want.edges
    for lib in ("main.rs", "net.rs"):
        planted = {"src/Cargo.toml": _pkg("x") + f'[lib]\npath = "{lib}"\n'}
        got = _sym(files, {**real, **planted})
        assert (_outs(got), got.edges) == (_outs(want), want.edges), lib


def test_a_raw_identifier_is_the_name_it_spells():
    plain = _sym({"src/main.rs": EXEC}, {"Cargo.toml": APP})
    raw = 'use std::process::r#Command;\nfn main() { r#Command::new("true"); std::process::r#Command::new("true"); }\n'
    assert len(_sinks(_sym({"src/main.rs": raw}, {"Cargo.toml": APP}))) >= len(_sinks(plain)) > 0


def test_the_packages_own_library_name_does_not_take_a_dependency_of_that_name():
    manifest = (
        APP.replace("[dependencies]", '[lib]\nname = "helper_lib"\n[dependencies]')
        + 'helper_lib = "1"\n'
    )
    sym = _sym({"src/lib.rs": "pub fn f() { helper_lib::get(); }\n"}, {"Cargo.toml": manifest})
    assert _outs(sym) == [("helper_lib", "get")]


def test_every_dependency_table_declares_a_crate():
    for table in (
        "[target.'cfg(unix)'.build-dependencies]",
        "[build_dependencies]",
        "[dev_dependencies]",
    ):
        sym = _sym(
            {"build.rs": "fn main() { helper_lib::get(); }\n"},
            {"Cargo.toml": APP + f'{table}\nhelper_lib = "1"\n'},
        )
        assert _outs(sym) == [("helper_lib", "get")], table


def test_a_glob_from_a_crate_written_with_a_leading_colon_is_the_crates():
    files = {
        "src/main.rs": "mod helper_lib;\nuse ::helper_lib::*;\nfn main() { get(); }\n",
        "src/helper_lib.rs": "pub fn get() {}\n",
    }
    manifest = (
        APP.replace("[dependencies]", 'edition = "2021"\n[dependencies]') + 'helper_lib = "1"\n'
    )
    assert not _sym(files, {"Cargo.toml": manifest}).edges


WORKSPACE = '[workspace]\nmembers = ["crates/*"]\nexclude = ["crates/old"]\n'
MEMBER = {"crates/app/src/lib.rs": "pub fn go() { helper_lib::get(); }\n"}


def test_a_manifest_beside_the_members_of_a_workspace_is_not_one_of_them():
    real = {
        "Cargo.toml": WORKSPACE,
        "crates/app/Cargo.toml": _pkg("app") + '[dependencies]\nhelper_lib = "1"\n',
    }
    want = _sym(MEMBER, real)
    assert _outs(want) == [("helper_lib", "get")]
    thief = (
        _pkg("x")
        + '[lib]\npath = "app/src/lib.rs"\n[dependencies]\nhelper_lib = { path = "decoy" }\n'
    )
    planted = {
        "crates/Cargo.toml": thief,
        "crates/decoy/Cargo.toml": _pkg("helper_lib"),
        "crates/app/tests/fixtures/y/Cargo.toml": _pkg("y")
        + '[dependencies]\nx = { path = "../../../.." }\n',
        "crates/old/Cargo.toml": _pkg("old") + '[dependencies]\nx = { path = ".." }\n',
    }
    got = _sym({**MEMBER, "crates/decoy/src/lib.rs": "pub fn get() {}\n"}, {**real, **planted})
    assert (_outs(got), got.edges) == (_outs(want), want.edges)


def test_names_written_raw_and_impls_on_built_in_types_are_still_read():
    cmd = 'std::process::Command::new("sh");'
    for src in (
        f"fn main() {{ r#run(); }}\nfn r#run() {{ {cmd} }}\n",
        f"fn r#main() {{ {cmd} }}\n",
        f"trait X {{ fn go(&self); }}\nimpl X for str {{ fn go(&self) {{ {cmd} }} }}\nfn main() {{}}\n",
        "fn main() {}\n" + "mod a { " * 9 + f"pub fn f() {{ {cmd} }}" + " }" * 9 + "\n",
        'fn main() { println!("{:?}", std::process::r#Command::new("sh")); }\n',
    ):
        assert _sinks(_sym({"src/main.rs": src}, {"Cargo.toml": APP})), src


# --- built to be slow, or to break --------------------------------------------------------


def test_a_hundred_glob_imports_link_in_no_time():
    lib = "use crate::*;\n" * 100 + "mod a;\nfn f() { x(); }\n"
    began = time.monotonic()
    _sym(
        {"src/lib.rs": lib, "src/a.rs": "use crate::*;\n" * 100 + "fn g() { y(); }\n"},
        {"Cargo.toml": APP},
    )
    assert time.monotonic() - began < 5


def test_manifests_and_modules_built_to_be_slow_are_not():
    began = time.monotonic()
    many = APP + "".join(f'k{n} = ""\n' for n in range(60_000))
    files = {f"p{n}/src/lib.rs": "" for n in range(3000)} | {"src/main.rs": EXEC}
    manifests = {f"p{n}/Cargo.toml": _pkg(f"p{n}") for n in range(3000)} | {"Cargo.toml": many}
    assert _sinks(_sym(files, manifests))
    chain = {f"src/f{n}.rs": f'#[path = "f{n + 1}.rs"]\nmod m;\n' for n in range(3000)}
    impls = "trait T { fn m(&self); }\n" + "struct S;\nimpl T for S { fn m(&self) {} }\n" * 3000
    macro = "fn g() { m!(" + "a::" * 20_000 + "f()); }\n"
    extra = {
        "src/main.rs": EXEC + "mod f0;\nmod i;\nmod k;\n",
        "src/i.rs": impls,
        "src/k.rs": macro,
    }
    assert _sinks(_sym({**chain, **extra}, {"Cargo.toml": APP}))
    assert time.monotonic() - began < 30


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


def test_two_facades_that_lengthen_the_name_each_time_end(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("MEMORY_XRAY_REPOS", str(tmp_path))
    monkeypatch.setenv("CARGO_HOME", str(tmp_path / "no-cargo"))
    _repo(
        tmp_path / "a",
        {"Cargo.toml": _pkg("a") + '[dependencies]\nb = "1"\n', "src/lib.rs": "pub use b::n::n;\n"},
    )
    _repo(
        tmp_path / "b",
        {"Cargo.toml": _pkg("b") + '[dependencies]\na = "1"\n', "src/lib.rs": "pub use a::n::n;\n"},
    )
    app = _repo(
        tmp_path / "app",
        {"Cargo.toml": APP + 'a = "1"\n', "src/main.rs": "fn main() { a::n::f(); }\n"},
    )
    calls = []
    real = redirect._follow
    monkeypatch.setattr(redirect, "_follow", lambda *a: (calls.append(1), real(*a))[1])
    assert surface_tool.answer(str(app))["ok"] and len(calls) <= redirect.MAX_CHAIN


def test_the_root_package_listed_as_a_member_is_still_one_crate(tmp_path: Path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src/lib.rs").write_text("")
    (tmp_path / "Cargo.toml").write_text(_pkg("solo") + '[workspace]\nmembers = ["."]\n')
    assert beyond_rust.READER.holds(tmp_path, "solo")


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
    assert beyond_rust.READER._lib(crate, "crate_x") is None
    again = tmp_path / "again"
    (again / "src").mkdir(parents=True)
    (again / "src/lib.rs").write_text("")
    (again / "Cargo.toml").write_text(_pkg("solo") + '[workspace]\nmembers = ["./.", "."]\n')
    assert beyond_rust.READER.holds(again, "solo")
