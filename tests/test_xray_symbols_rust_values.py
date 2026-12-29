"""A method call whose receiver is not a bare name: a field, a call's result, a generic.

``self.engine.run()``, ``make().send()`` and ``fn f<T: Runner>(t: T) { t.run() }``
are ordinary Rust. Each resolves from what is declared: a struct's field types, a
function's result, a type parameter's bound.
"""

# ruff: noqa: E501 - Rust sources are kept one line to a file where that reads best
from __future__ import annotations

from gingugu_xray import symbols
from gingugu_xray.lang.rust import ADAPTER

CARGO = {"Cargo.toml": '[package]\nname = "demo"\nversion = "0.1.0"\n'}
LIB = "src/lib.rs"
TYPES = (
    "pub struct Engine;\nimpl Engine { pub fn run(&self) {} pub fn tuned(&self) -> Engine { Engine } }\n"
    "pub struct Car { pub engine: Engine, spare: Option<Box<Engine>> }\n"
    "impl Car { pub fn new() -> Self { todo!() } pub fn engine(&self) -> &Engine { &self.engine } }\n"
    "pub struct Garage { car: Car }\n"
    "fn make() -> Car { Car::new() }\nfn maybe() -> Result<Car, ()> { Ok(Car::new()) }\n"
)


def _sym(source: str) -> symbols.Symbols:
    mf = {rel: text.encode() for rel, text in CARGO.items()}
    return ADAPTER.extract({LIB: (TYPES + source).encode()}, mf).symbols


def _called(sym: symbols.Symbols, caller: str) -> set[str]:
    return {k[3] for k in sym.edges if k[1] == caller}


def test_a_method_on_a_field_resolves_through_the_structs_declaration():
    sym = _sym(
        "impl Car { fn go(&self) { self.engine.run(); self.spare.run(); } }\n"
        "fn user(c: Car, g: Garage) { c.engine.run(); g.car.engine.tuned(); }\n"
    )
    assert _called(sym, "Car.go") == {"Engine.run"}  # twice: the wrapper types come off
    assert _called(sym, "user") == {"Engine.run", "Engine.tuned"}
    assert sym.unresolved == 0


def test_a_method_on_a_calls_result_resolves_through_the_declared_result():
    sym = _sym(
        "fn user() { make().engine().run(); Car::new().engine(); maybe()?.engine().tuned().run(); }\n"
    )
    assert _called(sym, "user") == {
        "make",
        "Car.new",
        "maybe",
        "Car.engine",
        "Engine.run",
        "Engine.tuned",
    }
    assert sym.unresolved == 0


def test_a_generic_with_a_trait_bound_reaches_every_implementer():
    sym = _sym(
        "pub trait Runner { fn run(&self); }\npub struct A;\npub struct B;\n"
        "impl Runner for A { fn run(&self) {} }\nimpl Runner for B { fn run(&self) {} }\n"
        "fn bound<T: Runner + Send>(t: T) { t.run(); }\n"
        "fn whered<U>(u: &U) where U: Runner { u.run(); }\n"
        "fn boxed(b: Box<dyn Runner>, a: std::sync::Arc<dyn Runner>) { b.run(); a.run(); }\n"
    )
    for caller in ("bound", "whered", "boxed"):
        got = {k[3] for k in sym.virtual if k[1] == caller}
        assert got == {"A.run", "B.run"}, caller


def test_a_chain_that_cannot_be_typed_is_unresolved_not_dropped():
    sym = _sym("fn user(x: Unknown) { x.a.b(); nothing().c(); }\n")
    assert not _called(sym, "user") and sym.unresolved >= 2


def test_a_variant_or_tuple_struct_constructor_is_not_a_call():
    sym = _sym(
        "pub enum Mode { Search(u8), Files }\npub struct Wrap(u8);\n"
        "fn user() { let _a = Mode::Search(1); let _b = Wrap(2); let _c = Some(Other(3)); }\n"
    )
    base = _sym("")  # the shared types make calls of their own
    # `Wrap(2)` is its struct (one edge to the type); a variant and an unknown name are no calls
    assert sym.unresolved == 0 and sym.resolved == base.resolved + 1
    assert (LIB, "user", LIB, "Wrap") in sym.edges


def test_a_primitive_types_function_is_the_standard_library():
    sym = _sym(
        'fn user() { let _n = usize::from(1u8); let _c = char::from_u32(65); let _s = str::from_utf8(b"a"); }\n'
    )
    assert sym.unresolved == 0 and sym.external == _sym("").external + 3
