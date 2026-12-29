# ruff: noqa: E501 - Rust sources are kept one line to a file where that reads best
"""The attack-surface map on Rust: entry points, the sinks they reach, built queries."""

from __future__ import annotations

from gingugu_xray import surface
from gingugu_xray import surface_catalog as cat
from gingugu_xray.lang.rust import ADAPTER
from gingugu_xray.symbols import Symbols

CARGO = {
    "Cargo.toml": (
        '[package]\nname = "demo"\nversion = "0.1.0"\n'
        '[dependencies]\naxum = "0.8"\nactix-web = "4"\nrocket = "0.5"\nreqwest = "0.12"\n'
        'sqlx = "0.8"\ntokio = "1"\ndiesel = "2"\nrusqlite = "0.32"\n'
    )
}


def _rust(files: dict[str, str]) -> Symbols:
    src = {k: v.encode() for k, v in files.items()}
    return ADAPTER.extract(src, {k: v.encode() for k, v in CARGO.items()}).symbols


def _rows(sym: Symbols) -> dict[str, tuple]:
    """Entry name (method + route, or the label) -> (entry, its reaches)."""
    out = {}
    for e, found in surface.build(sym)["entries"]:
        out[f"{e.method} {e.route}".strip() or e.label] = (e, found)
    return out


def _sinks(found) -> set[tuple[str, str]]:
    return {(r.category, r.sink) for r in found}


def test_the_catalogue_knows_rust():
    assert cat.sink("rust", "std.process.Command.new") == "exec"
    assert cat.sink("rust", "std.fs.remove_dir_all") == "fs"
    assert cat.sink("rust", "reqwest.get") == "net"
    assert cat.sink("rust", "std.fs.read_to_string") is None  # reads are not sinks, as for Go
    assert cat.category("tokio.process.Command.new") == "exec"
    assert cat.entry_kind("rust", "main") == "main"
    assert (
        cat.entry_kind("rust", "get") == "http" and cat.entry_kind("rust", "route.post") == "http"
    )
    assert cat.entry_kind("rust", "app.get") is None and cat.entry_kind("rust", "route") is None


def test_main_reaches_the_sinks_its_callees_make():
    sym = _rust(
        {
            "src/main.rs": (
                "mod work;\nuse std::process::Command;\n"
                "fn main() { run(); work::fetch(); }\n"
                'fn run() { Command::new("ls").output(); std::fs::write("a", "b"); }\n'
            ),
            "src/work.rs": 'pub fn fetch() { reqwest::get("http://x"); tokio::fs::remove_file("a"); }\n',
        }
    )
    entry, found = _rows(sym)["main"]
    assert (entry.kind, entry.path, entry.handler) == ("main", "src/main.rs", "main")
    assert _sinks(found) == {
        ("exec", "std.process.Command.new"),
        ("fs", "std.fs.write"),
        ("net", "reqwest.get"),
        ("fs", "tokio.fs.remove_file"),
    }
    assert found[0].category == "exec" and found[0].hops == 1 and found[0].via == ("main", "run")


def test_axum_routes_are_entries_one_per_verb():
    sym = _rust(
        {
            "src/main.rs": (
                "mod handlers;\nuse axum::{routing::{get, post}, Router};\nuse std::process::Command;\n"
                "fn app() -> Router {\n"
                "  Router::new()\n"
                '    .route("/users", get(list).post(handlers::create))\n'
                '    .route("/health", get(|| async { Command::new("true"); }))\n'
                '    .route("/users/{id}", axum::routing::delete(remove).layer(x))\n'
                "}\n"
                'async fn list() { std::fs::write("a", "b"); }\n'
                "async fn remove() {}\n"
            ),
            "src/handlers.rs": 'pub async fn create() { std::process::Command::new("sh"); }\n',
        }
    )
    rows = _rows(sym)
    assert set(rows) == {"GET /users", "POST /users", "GET /health", "DELETE /users/{id}"}
    assert rows["GET /users"][0].handler == "list"
    assert _sinks(rows["GET /users"][1]) == {("fs", "std.fs.write")}
    assert rows["POST /users"][0].nodes == (("src/handlers.rs", "create"),)
    assert _sinks(rows["POST /users"][1]) == {("exec", "std.process.Command.new")}
    inline = rows["GET /health"][0]
    assert inline.inline and _sinks(rows["GET /health"][1]) == {("exec", "std.process.Command.new")}
    assert rows["DELETE /users/{id}"][1] == []


def test_actix_and_rocket_routes_are_entries():
    sym = _rust(
        {
            "src/main.rs": (
                "use actix_web::{get, web, App};\n"
                '#[get("/items")]\nasync fn items() { reqwest::get("http://x"); }\n'
                '#[actix_web::post("/items")]\nasync fn add() {}\n'
                '#[rocket::put("/thing/<id>", data = "<body>")]\nfn put_thing() {}\n'
                "#[get]\nfn not_a_route() {}\n"
                "#[derive(Debug)]\nstruct S;\n"
                "fn cfg() {\n"
                '  App::new().route("/a", web::get().to(a)).service(\n'
                '    web::resource("/r").route(web::post().to(a)));\n'
                "}\n"
                "async fn a() {}\n"
            )
        }
    )
    rows = _rows(sym)
    assert set(rows) == {"GET /items", "POST /items", "PUT /thing/<id>", "GET /a", "POST /r"}
    assert _sinks(rows["GET /items"][1]) == {("net", "reqwest.get")}
    assert rows["GET /a"][0].handler == "a" and rows["POST /r"][0].handler == "a"


def test_a_query_built_at_runtime_is_flagged_and_a_literal_is_not():
    sym = _rust(
        {
            "src/main.rs": (
                'fn main() { by_name("x"); bound("x"); fixed(); concat("x"); }\n'
                "fn by_name(n: &str) { sqlx::query(&format!(\"select * from t where n = '{}'\", n)); }\n"
                'fn bound(n: &str) { let q = format!("select {}", n); conn.execute(q.as_str()); }\n'
                'fn concat(n: &str) { client.query(&("select ".to_string() + n)); }\n'
                'fn fixed() { sqlx::query("select 1"); conn.execute("delete from t"); }\n'
            )
        }
    )
    built = {(s[1], s[2]) for s in sym.sinks if s[2] == cat.SQL_BUILT}
    assert built == {
        ("by_name", cat.SQL_BUILT),
        ("bound", cat.SQL_BUILT),
        ("concat", cat.SQL_BUILT),
    }
    assert ("sql", cat.SQL_BUILT) in _sinks(_rows(sym)["main"][1])


def test_surface_records_survive_the_cache_check():
    raw = ADAPTER.parse(
        "x.rs",
        b'#[get("/p")]\nfn h() {}\nfn main() { r.route("/q", get(h)); c.query(&format!("{}", 1)); }\n',
    )
    assert ADAPTER.valid(raw) and len(raw["sym"]["entries"]) == 3 and len(raw["sym"]["sql"]) == 1
    forged = [["main", "route.get", "n", "h", "", 3, 0, 0, "GET", "/q; say hello", ""]]
    assert not ADAPTER.valid({**raw, "sym": {**raw["sym"], "entries": forged}})


def test_database_clients_are_db_sinks_with_a_mode():
    sym = _rust(
        {
            "src/main.rs": (
                "fn main() { read(); write(todo!()); typed(todo!()); raw(todo!()); }\n"
                'fn read() { sqlx::query!("SELECT id FROM users"); sqlx::query_as("SELECT 1"); }\n'
                "fn write(c: diesel::PgConnection) { diesel::insert_into(users); diesel::delete(users); }\n"
                'fn typed(pool: sqlx::PgPool) { pool.execute("DELETE FROM t"); }\n'
                'fn raw(c: rusqlite::Connection) { c.execute("x", ()); c.query_row("y", (), |r| r); }\n'
            )
        }
    )
    found = _rows(sym)["main"][1]
    got = {(r.sink, r.mode) for r in found if r.category == "db"}
    assert got == {
        ("sqlx.query", "query"),
        ("sqlx.query_as", "query"),
        ("diesel.insert_into", "write"),
        ("diesel.delete", "write"),
        ("sqlx.PgPool.execute", "query"),
        ("rusqlite.Connection.execute", "query"),
        ("rusqlite.Connection.query_row", "query"),
    }
