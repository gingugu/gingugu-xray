"""Rust in the maps that are not the call graph: env, tables, tests, links, ledger."""

from __future__ import annotations

from gingugu_xray import env_scan, hook_common, lang, ledger_runs, table_scan, unused_conventions
from gingugu_xray.links import mentions_deps, model, provides
from gingugu_xray.links.model import DEP, PACKAGE


def test_env_reads_and_sets_are_found():
    text = (
        'use std::env;\nfn f() {\n    let a = env::var("DATABASE_URL");\n'
        '    let b = std::env::var_os("HOME_DIR");\n    let c = env!("CARGO_PKG_VERSION");\n'
        '    let d = option_env!("BUILD_ID");\n    let e = dotenvy::var("API_KEY");\n'
        '    std::env::set_var("MODE", "x");\n    env::var(name);\n}\n'
    )
    reads, sets = env_scan.scan_text("src/config.rs", text)
    assert env_scan.kind("src/config.rs") == "rs"
    assert reads == [
        ("DATABASE_URL", 3),
        ("HOME_DIR", 4),
        ("CARGO_PKG_VERSION", 5),
        ("BUILD_ID", 6),
        ("API_KEY", 7),
    ]
    assert sets == [("MODE", 8)]


def test_table_uses_in_query_strings_are_found_and_comments_are_not():
    text = (
        "// SELECT * FROM commented\n"
        'fn f() { sqlx::query("SELECT id FROM users WHERE x = 1"); }\n'
        'fn g() { conn.execute("INSERT INTO orders (id) VALUES (1)"); }\n'
    )
    assert table_scan.kind("src/db.rs") == "rs"
    _defines, _drops, uses = table_scan.scan_text("src/db.rs", text)
    assert {name for name, _ in uses} == {"users", "orders"}


def test_a_rust_test_file_is_one_everywhere_a_test_is_asked_about():
    for path in ("tests/it.rs", "src/parse_test.rs", "src/parse_tests.rs", "src/net/tests.rs"):
        assert lang.is_test(path), path
        assert model.is_test(path), path
    for name in ("parse_test.rs", "parse_tests.rs", "tests.rs"):
        assert hook_common._is_test_name(name), name
    assert not lang.is_test("src/parse.rs") and not hook_common._is_test_name("contest.rs")
    assert hook_common._words("src/parse_tests.rs") == ["parse"]


def test_links_know_what_a_cargo_manifest_provides_and_mentions():
    manifest = (
        '[package]\nname = "my_lib"\nversion = "0.1.0"\n\n[dependencies]\nserde = "1"\n'
        'other = { package = "real-name", version = "2" }\n'
    )
    assert model.norm_package("rust", "My_Lib") == "rs:my-lib"
    assert model.norm_package("rust", "bad name") is None
    hits = provides._hits("Cargo.toml", manifest)
    assert (PACKAGE, "rs:my-lib", 2) in hits
    found: list[tuple] = []

    class Sink:
        def add(self, kind, key, path, line, detail=""):
            found.append((kind, key, line))

    mentions_deps.scan_deps("Cargo.toml", manifest, Sink())
    assert (DEP, "rs:serde", 6) in found and (DEP, "rs:real-name", 7) in found


def test_the_ledger_knows_a_cargo_run_and_its_failing_test_files():
    assert ledger_runs.is_test_run("cargo test --workspace")
    assert ledger_runs.is_test_run("cd x && cargo +nightly nextest run")
    assert not ledger_runs.is_test_run("cargo build") and not ledger_runs.is_test_run(
        "grep cargo test"
    )
    out = (
        "running 2 tests\ntest it::works ... ok\ntest it::breaks ... FAILED\n\n"
        "thread 'it::breaks' panicked at tests/it.rs:12:5:\nassertion failed\n"
        "thread 'main' panicked at src/lib.rs:3:1:\nnot a test file\n"
        "thread 'x' panicked at /abs/tests/y.rs:1:1:\n"
    )
    assert ledger_runs.failed_tests(out) == ["tests/it.rs"]


def test_a_function_the_test_harness_or_a_linker_calls_is_not_dead():
    text = [
        "#[cfg(test)]\n", "mod tests {\n",
        "    #[test]\n", "    fn works() {}\n",
        "    /// docs\n", "    #[tokio::test]\n", "    async fn waits() {}\n",
        "    fn helper() {}\n",
        "}\n",
        "#[no_mangle]\n", "pub extern \"C\" fn exported() {}\n",
    ]  # fmt: skip
    conv = unused_conventions.by_convention
    assert conv("src/lib.rs", "tests.works", "function", 4, text, set())
    assert conv("src/lib.rs", "tests.waits", "function", 7, text, set())
    assert conv("src/lib.rs", "exported", "function", 11, text, set())
    assert not conv("src/lib.rs", "tests.helper", "function", 8, text, set())


def test_a_rust_test_file_is_one_by_cargos_layout_not_by_any_folder_name():
    from gingugu_xray.lang import is_test

    tests = ("tests/it.rs", "crates/x/tests/it.rs", "benches/b.rs", "crates/x/benches/b.rs")
    tests += ("src/tests.rs", "src/a/tests.rs", "src/a/tests/case.rs", "src/parse_test.rs")
    code = ("src/benches/mod.rs", "src/benches/sort.rs", "crates/x/src/benches.rs", "src/lib.rs")
    code += ("src/contests.rs", "src/latest/mod.rs")
    assert [p for p in tests if not is_test(p)] == []
    assert [p for p in code if is_test(p)] == []
