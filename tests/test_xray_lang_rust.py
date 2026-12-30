"""The Rust adapter: tree-sitter parse, ``Cargo.toml`` placement, module edges.

A Rust file sits at one module path in one crate. ``mod x;`` points at the file it
declares and a ``use`` points at the file of the module it reaches, in this crate
or another crate of the repo. The adapter gets bytes only and never runs ``cargo``.
"""

# ruff: noqa: E501 - Rust sources are kept one line to a file where that reads best
from __future__ import annotations

import pytest

from gingugu_xray import lang
from gingugu_xray.lang.rust import ADAPTER
from tests.xray_lang_fixtures import edge, edges, node, run_adapter

CARGO = {"Cargo.toml": '[package]\nname = "demo-app"\nversion = "0.1.0"\n'}


def run(sources: dict[str, str], manifests: dict[str, str] | None = None):
    return run_adapter(ADAPTER, sources, CARGO if manifests is None else manifests)


def test_claims_rs_files_and_cargo_toml():
    assert ADAPTER.extensions == (".rs",) and ADAPTER.manifests == ("Cargo.toml",)
    assert lang.for_path("src/lib.rs") is ADAPTER
    assert ADAPTER in lang.ADAPTERS


# --- mod declarations ---------------------------------------------------------------


def test_a_mod_points_at_the_file_it_declares_in_either_layout():
    res = run(
        {
            "src/lib.rs": "pub mod util;\nmod net;\n",
            "src/util.rs": "",
            "src/net/mod.rs": "mod client;\n",
            "src/net/client.rs": "",
        }
    )
    for src, dst in (
        ("src/lib.rs", "src/util.rs"),
        ("src/lib.rs", "src/net/mod.rs"),
        ("src/net/mod.rs", "src/net/client.rs"),
    ):
        e = edge(res, src, dst)
        assert (e.kind, e.certain) == ("module", True)
    assert node(res, "src/util.rs").lang == "rust"


def test_a_plain_file_keeps_its_children_in_a_folder_named_after_it():
    res = run({"src/lib.rs": "mod a;\n", "src/a.rs": "mod b;\n", "src/a/b.rs": ""})
    assert edge(res, "src/a.rs", "src/a/b.rs").certain


def test_a_path_attribute_wins_and_cannot_leave_the_repo():
    res = run(
        {
            "src/lib.rs": '#[path = "gen/made.rs"]\nmod made;\n#[path = "../../x.rs"]\nmod out;\n',
            "src/gen/made.rs": "",
        }
    )
    assert edge(res, "src/lib.rs", "src/gen/made.rs").certain
    assert res.unresolved == 1  # the one that points outside names nothing


def test_an_inline_module_nests_the_files_declared_inside_it():
    res = run({"src/lib.rs": "mod outer { mod inner; }\n", "src/outer/inner.rs": ""})
    assert edge(res, "src/lib.rs", "src/outer/inner.rs").certain


def test_a_mod_with_no_file_is_counted_unresolved():
    res = run({"src/lib.rs": "mod gone;\n"})
    assert res.unresolved == 1 and edges(res) == set()


# --- use ----------------------------------------------------------------------------

TREE = {
    "src/lib.rs": "pub mod util;\npub mod net;\n",
    "src/util.rs": "pub mod deep;\npub fn helper() {}\n",
    "src/util/deep.rs": "",
    "src/net/mod.rs": "pub mod client;\n",
    "src/net/client.rs": "pub struct Client;\n",
}


@pytest.mark.parametrize(
    ("where", "text", "target"),
    [
        ("src/net/client.rs", "use crate::util::helper;\n", "src/util.rs"),
        ("src/util/deep.rs", "use super::helper;\n", "src/util.rs"),
        ("src/util/deep.rs", "use super::super::net::client::Client;\n", "src/net/client.rs"),
        ("src/util.rs", "pub mod deep;\nuse self::deep::thing;\n", "src/util/deep.rs"),
        ("src/net/mod.rs", "pub mod client;\nuse client::Client as C;\n", "src/net/client.rs"),
        ("src/util/deep.rs", "use crate::net::client::*;\n", "src/net/client.rs"),
        ("src/util/deep.rs", "use crate::{net::client::Client, util};\n", "src/net/client.rs"),
        ("src/util/deep.rs", "fn f() { use crate::net::client::Client; }\n", "src/net/client.rs"),
    ],
)
def test_a_use_points_at_the_file_of_the_module_it_reaches(where, text, target):
    res = run({**TREE, where: text})
    assert edge(res, where, target).kind == "module"


def test_a_use_of_the_standard_library_or_a_dependency_is_external():
    res = run({"src/lib.rs": "use std::fs;\nuse serde::{Serialize, Deserialize};\n"})
    assert (res.external, res.unresolved, edges(res)) == (3, 0, set())


def test_a_program_and_a_test_reach_the_library_by_its_import_name():
    res = run(
        {
            **TREE,
            "src/main.rs": "use demo_app::util::helper;\nfn main() {}\n",
            "tests/it.rs": "use demo_app::net::client::Client;\n",
        }
    )
    assert edge(res, "src/main.rs", "src/util.rs").certain
    assert edge(res, "tests/it.rs", "src/net/client.rs").certain


def test_workspace_members_reach_each_other_by_crate_name():
    manifests = {
        "Cargo.toml": '[workspace]\nmembers = ["core", "cli"]\n[workspace.dependencies]\nmy-core = { path = "core" }\n',
        "core/Cargo.toml": '[package]\nname = "my-core"\nversion = "0.1.0"\n',
        "cli/Cargo.toml": '[package]\nname = "cli"\nversion = "0.1.0"\n[dependencies]\nmy-core = { workspace = true }\n',
    }
    res = run(
        {
            "core/src/lib.rs": "pub mod engine;\n",
            "core/src/engine.rs": "pub fn start() {}\n",
            "cli/src/main.rs": "use my_core::engine::start;\nfn main() {}\n",
        },
        manifests,
    )
    assert edge(res, "cli/src/main.rs", "core/src/engine.rs").certain
    assert res.skipped == []  # a workspace-only manifest is not a fault


# --- tests, entries, manifests --------------------------------------------------------


def test_tests_and_entry_points_are_marked():
    res = run(
        {
            "src/lib.rs": "mod tests;\n",
            "src/tests.rs": "",
            "src/main.rs": "fn main() {}\n",
            "src/bin/tool.rs": "fn main() {}\n",
            "tests/it.rs": "",
            "benches/speed.rs": "",
            "src/parse_test.rs": "",
        }
    )
    for path in ("src/tests.rs", "tests/it.rs", "benches/speed.rs", "src/parse_test.rs"):
        assert node(res, path).is_test and lang.is_test(path)
    for path in ("src/lib.rs", "src/main.rs", "src/bin/tool.rs"):
        assert node(res, path).is_entry and not node(res, path).is_test


def test_a_file_with_main_and_no_manifest_is_still_an_entry():
    res = run({"tool.rs": "mod helper;\nfn main() {}\n", "helper.rs": ""}, {})
    assert node(res, "tool.rs").is_entry and edge(res, "tool.rs", "helper.rs").certain


def test_a_malformed_manifest_is_reported_not_fatal():
    res = run({"src/lib.rs": "mod a;\n", "src/a.rs": ""}, {"Cargo.toml": "not [toml"})
    assert res.skipped == [("Cargo.toml", "malformed")]
    assert edge(res, "src/lib.rs", "src/a.rs").certain  # the layout alone still resolves


def test_lib_and_bin_paths_from_the_manifest_are_honoured():
    manifest = (
        '[package]\nname = "x"\nversion = "0.1.0"\n[lib]\nname = "renamed"\npath = "lib/root.rs"\n'
        '[[bin]]\nname = "t"\npath = "tools/t.rs"\n'
    )
    res = run(
        {
            "lib/root.rs": "pub mod a;\n",
            "lib/a.rs": "",
            "tools/t.rs": "use renamed::a::thing;\nfn main() {}\n",
        },
        {"Cargo.toml": manifest},
    )
    assert node(res, "lib/root.rs").is_entry and node(res, "tools/t.rs").is_entry
    assert edge(res, "tools/t.rs", "lib/a.rs").certain


# --- untrusted input ------------------------------------------------------------------


def test_broken_and_hostile_sources_never_raise():
    deep = "mod a { " * 60 + "}" * 60
    wide = "use crate::{" + ", ".join(f"m{i}" for i in range(20000)) + "};\n"
    res = run_adapter(
        ADAPTER,
        {"src/lib.rs": "mod ;;; use ::<>;\nfn (", "src/deep.rs": deep, "src/wide.rs": wide},
        CARGO,
    )
    assert "src/lib.rs" in res.parse_errors
    raw = ADAPTER.parse("x.rs", b"\xff\xfe use \x00::a;\nmod \xc3\x28;")
    assert ADAPTER.valid(raw)


@pytest.mark.parametrize(
    "bad",
    [
        None,
        {},
        {"mods": [], "inlines": [], "uses": [], "main": False, "dropped": 0},
        {
            "mods": [[[], "a\nb", ""]],
            "inlines": [],
            "uses": [],
            "main": False,
            "dropped": 0,
            "err": 0,
        },
        {
            "mods": [],
            "inlines": [],
            "uses": [[[], ["../x"], "", False]],
            "main": False,
            "dropped": 0,
            "err": False,
        },
        {
            "mods": [],
            "inlines": [[["a b"], "c"]],
            "uses": [],
            "main": False,
            "dropped": 0,
            "err": False,
        },
    ],
)
def test_a_cached_parse_of_another_shape_is_refused(bad):
    assert not ADAPTER.valid(bad)


def test_a_parse_round_trips_the_cache_check():
    raw = ADAPTER.parse("x.rs", b"mod a;\nuse crate::a::{b, c as d};\nfn main() {}\n")
    assert ADAPTER.valid(raw) and raw["main"] is True
