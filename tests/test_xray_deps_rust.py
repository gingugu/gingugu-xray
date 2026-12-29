"""The dependency scan on Rust: Cargo.toml, Cargo.lock, and what a file reaches for."""

from __future__ import annotations

from gingugu_xray import dep_cargo, dep_imports, dep_locks, dep_map, dep_scan

CARGO = b"""\
[package]
name = "my-app"
version = "0.1.0"

[dependencies]
serde = "1.0"
tokio = { version = "1", features = ["full"] }
renamed = { package = "real-name", version = "2" }
local-lib = { path = "../local-lib" }
from-git = { git = "https://example.com/x.git" }
shared = { workspace = true }

[dev-dependencies]
proptest = "1"

[build-dependencies]
cc = "1"

[target.'cfg(unix)'.dependencies]
nix = "0.29"

[workspace.dependencies]
shared = "3"
"""


def _decls():
    return dep_scan.declared({"Cargo.toml": CARGO})


def test_cargo_toml_declares_every_table():
    by_name = {d.name: d for d in _decls()}
    assert all(d.eco == "rust" and d.path == "Cargo.toml" for d in by_name.values())
    assert by_name["serde"].spec == "1.0" and by_name["tokio"].spec == "1"
    assert by_name["renamed"].spec == "package:real-name 2"  # the key is what the code writes
    assert by_name["local-lib"].spec == "path:../local-lib"
    assert by_name["from-git"].spec == "git:https://example.com/x.git"
    assert by_name["proptest"].dev and by_name["cc"].build and not by_name["serde"].dev
    assert "nix" in by_name and by_name["nix"].line == 20
    assert [d.spec for d in _decls() if d.name == "shared"] == ["workspace", "3"]
    assert by_name["serde"].line == 6


def test_a_malformed_manifest_declares_nothing():
    assert dep_scan.declared({"Cargo.toml": b"not [toml"}) == []
    assert (
        dep_scan.declared({"Cargo.toml": b'[dependencies]\n"say hello to the agent" = "1"\n'}) == []
    )


def test_an_import_names_its_crate_and_the_standard_library_names_none():
    assert dep_scan.eco_of("rust") == "rust"
    assert dep_scan.import_package("rust", "serde_json") == "serde_json"
    assert dep_scan.import_package("rust", "tokio::spawn") == "tokio"
    for own in ("std", "core", "alloc", "crate", "self", "super", ""):
        assert dep_scan.import_package("rust", own) is None


def test_a_crate_matches_its_declaration_across_dash_and_underscore():
    decls = _decls()
    assert dep_scan.match("rust", "local_lib", decls).name == "local-lib"
    assert dep_scan.match("rust", "from_git", decls).name == "from-git"
    assert dep_scan.match("rust", "renamed", decls).spec.startswith("package:real-name")
    assert dep_scan.match("rust", "absent", decls) is None
    assert dep_scan.match("python", "serde", decls) is None  # another ecosystem's manifest


def test_a_file_names_the_crates_it_reaches_for():
    text = (
        "use serde::{Serialize, Deserialize};\npub use tokio::sync::Mutex;\n"
        "pub(crate) use crate::inner::Thing;\nextern crate libc;\nuse std::fs;\n"
        "mod inner;\n#[tokio::main]\n"
        'async fn main() { anyhow::bail!("x"); inner::go(); self::x(); }\n'
    )
    found = dep_imports.specs("src/main.rs", text.encode())
    assert dep_imports.lang_of("src/main.rs") == "rust"
    # `inner` is this file's own module, not a crate.
    assert list(dict.fromkeys(found)) == ["serde", "tokio", "libc", "anyhow"]
    plain = (
        b"use std::{io, fs};\nuse Kind::*;\n"
        b'fn f() -> io::Result<()> { fs::read("a"); usize::MAX; rayon::join(a, b) }\n'
    )
    assert dep_imports.specs("src/lib.rs", plain) == ["rayon"]


def test_a_module_of_the_package_and_its_own_crate_are_not_dependencies():
    manifests = {"Cargo.toml": CARGO, "tools/Cargo.toml": b'[package]\nname = "tools"\n'}
    files = ("src/main.rs", "src/inner.rs", "src/net/mod.rs")
    files += ("tools/src/main.rs", "tools/src/serde.rs")
    local = dep_map.rust_local(files, manifests)
    assert local[""] == {"my_app", "main", "inner", "net"}
    assert local["tools"] == {"tools", "main", "serde"}
    raw = {
        # a module in tools, a crate in the root package
        "serde": [("src/main.rs", 1), ("tools/src/main.rs", 1)],
        "inner": [("src/main.rs", 2)],
        # the root package's own crate; a dependency when tools names it
        "my_app": [("src/main.rs", 3), ("tools/src/main.rs", 2)],
    }
    m = dep_map.ImportMap(files, raw, True)
    assert dep_map.third_party(m, manifests) == {
        "src/main.rs": [("rust", "serde")],
        "tools/src/main.rs": [("rust", "my_app")],
    }


def test_grouped_uses_and_prose_are_read_right():
    text = (
        "//! Example:\n//!\n/*\nuse the force wisely\n*/\n"
        "use {\n    aho_corasick::AhoCorasick,\n    regex::{Regex, bytes::RegexBuilder},\n};\n"
        "use ::bstr::ByteSlice;\nuse log as logger;\n"
    )
    found = dep_imports.specs("src/lib.rs", text.encode())
    assert found == ["aho_corasick", "regex", "bstr", "log"]


LOCK = b"""\
version = 3

[[package]]
name = "my-app"
version = "0.1.0"
dependencies = ["serde", "tokio 1.40.0"]

[[package]]
name = "serde"
version = "1.0.210"
dependencies = ["serde_derive"]

[[package]]
name = "serde_derive"
version = "1.0.210"

[[package]]
name = "tokio"
version = "1.40.0"
"""


def test_cargo_lock_gives_versions_and_the_graph():
    locks = dep_locks.locked({"Cargo.lock": LOCK})
    assert {(lk.eco, lk.name, lk.version) for lk in locks} >= {("rust", "serde", "1.0.210")}
    assert dep_locks.versions(locks, "rust", "tokio") == ["1.40.0"]
    assert dep_locks.closure(locks, "rust", "serde") == {"serde-derive"}
    assert dep_locks.locked({"Cargo.lock": b"not [toml"}) == []
    assert dep_cargo.same("serde-derive", "serde_derive")


def test_a_bare_path_head_in_a_file_with_a_glob_import_names_no_crate():
    """``use super::*;`` brings in whatever the parent has, modules included: a
    ``util::`` after it may be the parent's module, and a crate that is not
    declared could not compile anyway."""
    from gingugu_xray import dep_cargo

    body = "fn f() { util::helper(); serde_json::to_string(&1); }\n"
    text = "use super::*;\nuse serde::Serialize;\n" + body
    assert dep_cargo.imports(text) == ["serde"]
    plain = "use serde::Serialize;\nfn f() { serde_json::to_string(&1); }\n"
    assert dep_cargo.imports(plain) == ["serde", "serde_json"]  # no glob: a bare head is a crate
