"""Rust database clients as ``db`` sinks: sqlx, diesel, rusqlite, tokio-postgres.

Names are the path with dots (``sqlx::query`` is ``sqlx.query``); a method is on
the client type the linker can name (``pool: sqlx::PgPool``). The value is the
mode, as for the other languages (``surface_orm``): "query" runs SQL whose effect
the name does not say, "write" changes rows, "read" only reads them.

An ``sqlx::query!`` macro is the call ``sqlx.query`` (``rust_macro_walk`` records the
macro's own name for this short list). A query builder whose receiver is the
user's own schema type (``users::table.load(conn)``, a sea-orm ``Entity::find()``)
is not catalogued: its type is the repo's, not the library's.
"""

from __future__ import annotations

MACROS = frozenset(
    "query query_as query_scalar query_file query_file_as query_file_scalar "
    "query_unchecked query_as_unchecked".split()
)


def _family(classes: str, methods: dict[str, str]) -> dict[str, str]:
    return {f"{c}.{m}": mode for c in classes.split() for m, mode in methods.items()}


_RUN = dict.fromkeys(
    "execute execute_many fetch fetch_one fetch_all fetch_optional prepare".split(), "query"
)
_PG = dict.fromkeys(
    "execute query query_one query_opt query_raw batch_execute simple_query prepare".split(),
    "query",
)
_LITE = dict.fromkeys(
    "execute execute_batch query_row prepare prepare_cached pragma_update".split(), "query"
)

RS: dict[str, str] = {
    **{f"sqlx.{name}": "query" for name in MACROS},
    **{f"sqlx.{name}": "query" for name in ("query_with", "query_as_with", "raw_sql")},
    **_family(
        "sqlx.Pool sqlx.PgPool sqlx.MySqlPool sqlx.SqlitePool sqlx.Transaction "
        "sqlx.PgConnection sqlx.MySqlConnection sqlx.SqliteConnection",
        _RUN,
    ),
    **dict.fromkeys(
        ("diesel.insert_into", "diesel.update", "diesel.delete", "diesel.replace_into"), "write"
    ),
    "diesel.sql_query": "query",
    "diesel.select": "read",
    **_family("rusqlite.Connection rusqlite.Transaction", _LITE),
    **_family("tokio_postgres.Client tokio_postgres.Transaction postgres.Client", _PG),
}
