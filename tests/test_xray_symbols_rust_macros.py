"""Calls inside a macro's arguments are calls.

tree-sitter hands a macro invocation's body over as a token tree, not an
expression tree, so ``println!("{}", f())`` held no call at all. The walker reads
the token tree for the three shapes a call can take (``name(``, ``a::b::name(``,
``value.name(``). It is a lower bound: a turbofish call, a call on a call's
result and anything a macro builds from its arguments are not recovered.
"""

# ruff: noqa: E501 - Rust sources are kept one line to a file where that reads best
from __future__ import annotations

from gingugu_xray import symbols
from gingugu_xray.lang.rust import ADAPTER

CARGO = {"Cargo.toml": '[package]\nname = "demo"\nversion = "0.1.0"\n'}
LIB = "src/lib.rs"


def _sym(source: str) -> symbols.Symbols:
    mf = {rel: text.encode() for rel, text in CARGO.items()}
    return ADAPTER.extract({LIB: source.encode()}, mf).symbols


def _called(sym: symbols.Symbols, caller: str) -> set[str]:
    return {k[3] for k in sym.edges if k[0] == LIB and k[1] == caller}


DEFS = (
    "pub struct T;\nimpl T { pub fn new() -> Self { T } pub fn m(&self) {} pub fn k(&self) {} }\n"
    "fn f() {}\nfn g() {}\nmod a { pub mod b { pub fn h() {} } }\nfn z() {}\nfn sel() {}\nfn w() {}\n"
)


def test_the_common_macros_yield_the_calls_in_their_arguments():
    sym = _sym(
        DEFS + "fn user(x: T) {\n"
        '    println!("{}", f());\n'
        "    let _v = vec![g(), a::b::h()];\n"
        "    assert_eq!(x.m(), T::new());\n"
        '    let _s = format!("{}", z());\n'
        "    tokio::select! { _ = fut => { sel() } }\n"
        '    write!(out, "{}", w()).unwrap();\n'
        "}\n"
    )
    assert _called(sym, "user") == {"f", "g", "a.b.h", "T.m", "T.new", "z", "sel", "w"}


def test_a_call_on_self_inside_a_macro_is_the_types_method():
    sym = _sym(
        DEFS
        + 'impl T { fn both(&self) { assert!(self.k() == Self::new().m()); log!("{}", self.m()); } }\n'
    )
    assert {"T.k", "T.new", "T.m"} <= _called(sym, "T.both")


def test_a_macro_inside_a_macro_is_read_and_is_not_itself_a_call():
    sym = _sym(DEFS + 'fn user() { println!("{}", format!("{}", f())); }\n')
    assert _called(sym, "user") == {"f"}
    assert sym.unresolved == 0  # `format` followed by `!` is a macro, never a call to `format`


def test_a_macro_definition_invents_no_calls():
    sym = _sym(
        DEFS
        + "macro_rules! mk { ($n:ident) => { fn $n() { f() } } }\n"
        + "fn user() { macro_rules! local { () => { g() } } }\n"
    )
    assert not sym.edges and sym.resolved == 0


def test_a_macro_at_item_level_calls_from_the_module():
    sym = _sym(DEFS + "lazy_static! { static ref X: u8 = f(); }\n")
    assert ("src/lib.rs", "<module>", "src/lib.rs", "f") in sym.edges


def test_what_is_not_a_call_is_not_recorded_as_one():
    sym = _sym(
        DEFS + "fn user(x: T) {\n"
        '    println!("{}", if (true) { 1 } else { 2 });\n'  # a keyword before a group
        "    mac!(fn inner() {});\n"  # a definition's name
        "    mac!($x (1));\n"
        "    let _t = mac!(Wrap (1, 2));\n"  # a tuple struct: a name nobody defines here
        "}\n"
    )
    assert not _called(sym, "user")
