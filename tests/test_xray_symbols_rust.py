"""The Rust call graph: who calls what, through paths, uses, types and traits.

Each test names one thing static reading can prove. What it cannot prove is
counted unresolved or external, never guessed.
"""

# ruff: noqa: E501 - Rust sources are kept one line to a file where that reads best
from __future__ import annotations

from gingugu_xray import symbols
from gingugu_xray.lang.rust import ADAPTER

CARGO = {"Cargo.toml": '[package]\nname = "demo"\nversion = "0.1.0"\n'}


def _sym(files: dict[str, str], manifests: dict[str, str] | None = None) -> symbols.Symbols:
    src = {rel: text.encode() for rel, text in files.items()}
    mf = {rel: text.encode() for rel, text in (CARGO if manifests is None else manifests).items()}
    return ADAPTER.extract(src, mf).symbols


def _edges(sym: symbols.Symbols) -> set[tuple[str, str, str, str]]:
    return set(sym.edges)


def test_definitions_are_named_by_type_and_inline_module():
    sym = _sym(
        {
            "src/lib.rs": (
                "pub struct Server;\npub trait Run { fn run(&self); fn stop(&self) {} }\n"
                "impl Run for Server { fn run(&self) {} }\n"
                "impl Server { pub fn new() -> Self { Server } }\n"
                "fn helper() {}\nmod inner { pub fn deep() {} pub enum E { A } }\n"
            )
        }
    )
    defs = sym.defs["src/lib.rs"]
    assert {q: k for q, (k, _, _) in defs.items()} == {
        "Server": "class",
        "Run": "class",
        "Run.stop": "method",  # a default method; `run` has no body, so it is no def
        "Server.run": "method",
        "Server.new": "method",
        "helper": "function",
        "inner.deep": "function",
        "inner.E": "class",
    }


def test_a_bare_call_and_a_path_call_resolve_in_the_module_tree():
    sym = _sym(
        {
            "src/lib.rs": "pub mod util;\nfn a() { b(); util::helper(); crate::util::deep::go(); }\nfn b() {}\n",
            "src/util.rs": "pub mod deep;\npub fn helper() { deep::go(); self::deep::go(); }\n",
            "src/util/deep.rs": "pub fn go() { super::helper(); }\n",
        }
    )
    assert _edges(sym) == {
        ("src/lib.rs", "a", "src/lib.rs", "b"),
        ("src/lib.rs", "a", "src/util.rs", "helper"),
        ("src/lib.rs", "a", "src/util/deep.rs", "go"),
        ("src/util.rs", "helper", "src/util/deep.rs", "go"),
        ("src/util/deep.rs", "go", "src/util.rs", "helper"),
    }
    assert sym.unresolved == 0


def test_a_use_an_alias_a_glob_and_a_re_export_all_resolve():
    sym = _sym(
        {
            "src/lib.rs": (
                "pub mod a;\npub mod api;\nuse crate::a::one;\nuse crate::a::two as second;\n"
                "use crate::a::*;\nuse crate::api::exported;\n"
                "fn f() { one(); second(); three(); exported(); }\n"
            ),
            "src/a.rs": "pub fn one() {}\npub fn two() {}\npub fn three() {}\npub fn hidden() {}\n",
            "src/api.rs": "pub use crate::a::hidden as exported;\n",
        }
    )
    callees = {(e[2], e[3]) for e in _edges(sym) if e[1] == "f"}
    assert callees == {
        ("src/a.rs", "one"),
        ("src/a.rs", "two"),
        ("src/a.rs", "three"),
        ("src/a.rs", "hidden"),
    }


def test_methods_resolve_through_self_and_through_a_values_type():
    sym = _sym(
        {
            "src/lib.rs": (
                "pub mod net;\nuse crate::net::Client;\npub struct Server { c: Client }\n"
                "impl Server {\n"
                "  pub fn new() -> Self { Server { c: Client::connect() } }\n"
                "  fn go(&self, peer: &Client) { self.stop(); peer.send(); }\n"
                "  fn stop(&self) {}\n"
                "}\n"
                "fn run() {\n"
                "  let s = Server::new(); s.go();\n"
                "  let c: Client = Client::connect(); c.send();\n"
                "  let boxed: Box<Client> = make(); boxed.send();\n"
                "  let lit = Client { n: 1 }; lit.send();\n"
                "  let made = make(); made.send();\n"
                "}\n"
                "fn make() -> Option<Client> { None }\n"
            ),
            "src/net.rs": (
                "pub struct Client { n: u8 }\n"
                "impl Client { pub fn connect() -> Client { Client { n: 0 } } pub fn send(&self) {} }\n"
            ),
        }
    )
    edges = _edges(sym)
    assert ("src/lib.rs", "Server.go", "src/lib.rs", "Server.stop") in edges
    assert ("src/lib.rs", "Server.go", "src/net.rs", "Client.send") in edges
    assert ("src/lib.rs", "run", "src/lib.rs", "Server.go") in edges
    assert sym.edges[("src/lib.rs", "run", "src/net.rs", "Client.send")] == 4
    assert ("src/lib.rs", "Server.new", "src/net.rs", "Client.connect") in edges


def test_an_impl_block_in_another_file_of_the_crate_is_found():
    sym = _sym(
        {
            "src/lib.rs": "pub mod model;\npub mod ops;\nuse crate::model::Thing;\nfn f(t: Thing) { t.act(); Thing::build(); }\n",
            "src/model.rs": "pub struct Thing;\n",
            "src/ops.rs": "use crate::model::Thing;\nimpl Thing { pub fn act(&self) {} pub fn build() {} }\n",
        }
    )
    assert {(e[2], e[3]) for e in _edges(sym)} == {
        ("src/ops.rs", "Thing.act"),
        ("src/ops.rs", "Thing.build"),
    }


def test_a_call_on_a_trait_links_to_every_implementer():
    sym = _sym(
        {
            "src/lib.rs": (
                "pub trait Runner { fn run(&self); fn twice(&self) { self.run(); } }\n"
                "pub struct A;\npub struct B;\n"
                "impl Runner for A { fn run(&self) {} }\n"
                "impl Runner for B { fn run(&self) {} }\n"
                "fn drive(r: &dyn Runner, s: impl Runner) { r.run(); s.run(); }\n"
            )
        }
    )
    virtual = set(sym.virtual)
    for target in ("A.run", "B.run"):
        assert ("src/lib.rs", "drive", "src/lib.rs", target) in virtual
        assert ("src/lib.rs", "Runner.twice", "src/lib.rs", target) in virtual  # self in a default


def test_calls_that_leave_the_crate_are_external_and_the_rest_unresolved():
    sym = _sym(
        {
            "src/lib.rs": (
                "use std::process::Command;\nuse serde_json::Value;\n"
                "fn f(x: Unknown, cb: fn()) {\n"
                '  let c = Command::new("ls"); c.output();\n'
                '  serde_json::to_string(&1); Some(1); String::from("a");\n'
                "  x.mystery(); cb(); nowhere(); T::make(); undeclared::thing();\n"
                "}\n"
            )
        },
        {"Cargo.toml": CARGO["Cargo.toml"] + '[dependencies]\nserde_json = "1"\n'},
    )
    assert sym.resolved == 0
    assert sym.external == 5  # Command::new, c.output, to_string, Some, String::from
    # x.mystery, cb (a value), nowhere, and two paths whose head is neither the
    # standard library nor a declared dependency (a generic, a crate nobody declared).
    assert sym.unresolved == 5


def test_another_crate_of_the_repo_resolves_by_its_import_name():
    manifests = {
        "core/Cargo.toml": '[package]\nname = "my-core"\nversion = "0.1.0"\n',
        "cli/Cargo.toml": '[package]\nname = "cli"\nversion = "0.1.0"\n[dependencies]\nmy-core = { path = "../core" }\n',
    }
    sym = _sym(
        {
            "core/src/lib.rs": "pub mod engine;\n",
            "core/src/engine.rs": "pub struct Engine;\nimpl Engine { pub fn start() -> Engine { Engine } pub fn stop(&self) {} }\n",
            "cli/src/main.rs": "use my_core::engine::Engine;\nfn main() { let e = Engine::start(); e.stop(); my_core::engine::Engine::start(); }\n",
        },
        manifests,
    )
    assert {(e[2], e[3]) for e in _edges(sym)} == {
        ("core/src/engine.rs", "Engine.start"),
        ("core/src/engine.rs", "Engine.stop"),
    }


def test_a_cached_parse_passes_its_own_shape_check_and_a_bent_one_does_not():
    raw = ADAPTER.parse(
        "x.rs", b"struct S; impl S { fn m(&self) { self.m(); let a: S = S; a.m(); } }"
    )
    assert ADAPTER.valid(raw)
    bent = {**raw, "sym": {**raw["sym"], "calls": [["S.m", "a", "x\ny", "m", 1]]}}
    assert not ADAPTER.valid(bent)
    assert not ADAPTER.valid({**raw, "sym": {**raw["sym"], "defs": [["S", "weird", 1, 1]]}})
