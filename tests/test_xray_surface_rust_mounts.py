"""A Rust route answers under the prefixes its router is nested in.

``Router::new().nest("/api", api())`` puts every route ``api`` builds under
``/api``; ``web::scope("/api")`` does the same for what is registered on it. In
one expression, across functions and across files.
"""

# ruff: noqa: E501 - Rust sources are kept one line to a file where that reads best
from __future__ import annotations

from gingugu_xray.lang.rust import ADAPTER
from gingugu_xray.symbols import Symbols

CARGO = {
    "Cargo.toml": b'[package]\nname = "demo"\nversion = "0.1.0"\n\n[dependencies]\naxum = "0.7"\nactix-web = "4"\n'
}


def _routes(files: dict[str, str]) -> set[str]:
    sym: Symbols = ADAPTER.extract({k: v.encode() for k, v in files.items()}, CARGO).symbols
    return {f"{e.method} {e.route}" for e in sym.entries if e.kind == "http"}


def test_axum_nest_prefixes_the_routes_a_function_builds():
    got = _routes(
        {
            "src/main.rs": (
                "use axum::{routing::get, Router};\nmod v1;\n"
                "async fn me() {}\nasync fn root() {}\n"
                'fn api() -> Router { Router::new().route("/me", get(me)).nest("/v1", v1::routes()) }\n'
                'fn app() -> Router { Router::new().route("/", get(root)).nest("/api", api()).merge(extra()) }\n'
                'fn extra() -> Router { Router::new().route("/health", get(root)) }\n'
            ),
            "src/v1.rs": (
                "use axum::{routing::post, Router};\nasync fn add() {}\n"
                'pub fn routes() -> Router { Router::new().route("/items", post(add)) }\n'
            ),
        }
    )
    assert got == {"GET /", "GET /api/me", "POST /api/v1/items", "GET /health"}


def test_axum_nest_of_an_inline_router_and_of_a_named_one():
    got = _routes(
        {
            "src/main.rs": (
                "use axum::{routing::get, Router};\nasync fn a() {}\nasync fn b() {}\n"
                "fn app() -> Router {\n"
                '    let admin = Router::new().route("/users", get(b));\n'
                '    Router::new().nest("/in", Router::new().route("/a", get(a))).nest("/admin", admin)\n'
                "}\n"
            )
        }
    )
    assert got == {"GET /in/a", "GET /admin/users"}


def test_actix_scope_prefixes_routes_and_services():
    got = _routes(
        {
            "src/main.rs": (
                "use actix_web::{get, web, App};\n"
                '#[get("/me")]\nasync fn me() {}\n#[get("/deep")]\nasync fn deep() {}\nasync fn list() {}\n'
                "fn cfg() {\n"
                "    App::new().service(\n"
                '        web::scope("/api")\n'
                '            .route("/list", web::get().to(list))\n'
                "            .service(me)\n"
                '            .service(web::scope("/v2").service(deep)),\n'
                "    );\n"
                "}\n"
            )
        }
    )
    assert got == {"GET /api/list", "GET /api/me", "GET /api/v2/deep"}
