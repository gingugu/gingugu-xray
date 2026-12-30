# Project Memory

<!-- What belongs here: a map of the codebase for a fresh session. Module structure,
public interfaces, the data model, and the current release state. Keep it factual
and current; update it whenever any of those change. -->

## Module Map

Package `gingugu_xray` (`src/gingugu_xray/`, 255 modules, each under 300 lines). Tests in `tests/` (183 test modules, about 2,595 tests) need no gingugu.

| Area | Modules | What it holds |
|---|---|---|
| The door | `host.py`, `util.py` | `host.py` is the only module that imports gingugu: state dir, version, project namespace, scar hits, namespace grants. `util.py` holds `utcnow_iso` and `safe_session`, byte-identical to gingugu's |
| Command | `cli.py` | The `gingugu-xray` command (`run`) and `gingugu xray` (`main`): `brief`, `history`, `blindspots`, `docs`, `env`, `tables`, `deps`, `routes`, `surface`, `unused`, `links`, `variants`, `drift`, `score` |
| Reading a checkout | `scan.py`, `safe_git.py`, `extract.py`, `model.py`, `resolve.py`, `resolve_walk.py`, `parse_cache.py`, `local.py` | Read sources and manifests from disk (untrusted), build the import graph, cache parses by content. `safe_git` builds the environment and options every git call runs with, so the filters, hooks, fetch helpers and diff drivers a checkout's own config names are not run. `extract.EXTRACTOR_VERSION` invalidates older graphs |
| Languages | `lang/` | One adapter per family: `python.py` (`ast`), `typescript.py` and `ts_*` (tree-sitter), `golang.py` and `go_*` (tree-sitter), `rust.py` and `rust_*` (tree-sitter; `rust_cargo.py` reads `Cargo.toml`, `rust_modules.py` places each file in its crate's module tree), `terraform*.py` (own scanner) |
| Graph math | `rank.py`, `hotspots.py`, `history.py` | Directed rank, blast, churn, co-change, blind spots |
| Symbols | `symbols*.py` | Definitions, calls and call resolution (the symbol graph), value use, dispatch |
| Surface | `surface*.py`, `route_*.py`, `sqlconst_walk.py` | Entry points, sinks, routes and the paths between them. `surface_beyond.py` follows a call out of the repo into the dependency (the copy the repo has installed, else the one sibling checkout that is that project), up to 3 deep, and counts what it could not follow at every level; `beyond/` holds one reader per language (Python, Go, Rust, TS/JS, Terraform), the installed-copy finders (`installed*.py`: virtualenv, `node_modules`, Go cache and `vendor/`, Cargo's registry and its vendor directory, `.terraform/modules`), which come first, and the sibling rule (`siblings.py`); `plain_tree.py` builds the graph of a directory that is no checkout; linkers hand calls over through `Collector.leave` (`Symbols.outs`) and write `Symbols.aliases` |
| Fact maps | `env_*.py`, `table_*.py`, `dep_*.py`, `docs_*.py`, `file_facts.py` | Env vars, DB tables, third-party packages, doc citations |
| Cross-repo | `links/`, `variants*.py`, `repo_id.py` | What sibling checkouts depend on, near-copies and their drift |
| Change over time | `drift*.py`, `brief.py` | Structure across a revision range, the brief for a change |
| Tools | `*_tool.py` | One answer per command or `code_xray` action |
| Hooks | `read_hook.py`, `edit_hook.py`, `edit_note.py`, `bash_hook.py`, `*_hook.py`, `hook_common.py`, `tool_xray.py`, `shown.py` | Notes for an editor session: map on read, warning before a blind edit, note after an edit, writes made by a shell command |
| Brain side | `store.py`, `scars.py`, `board_brief.py`, `board_nudge.py` | Snapshots stored on a gingugu brain, scar tissue from memories, briefs on board posts. Only meaningful with gingugu |
| Shared checks | `validate.py`, `scar_query.py`, `summary.py` | `validate` shape-checks payloads and records (used by `extract` and the symbol linkers as well as `store`); `scar_query` holds the scar search and the token rule `docs_text` reuses; `summary` cuts an answer to its totals |
| Unused and edits | `unused_refs.py`, `unused_conventions.py`, `unused_ts_bases.py`, `edit_symbols.py`, `literals.py`, `bash_state.py`, `manifest_roots.py` | Reference scan and label rules behind `unused`; what an edit landed in and which literals it removed; a checkout's dirty set around a shell command; where manifests put source roots |
| Self-scoring | `ledger.py`, `ledger_runs.py` | Test predictions scored against the tests that failed |

## Public Interfaces

- **Command:** `gingugu-xray <command>` (entry point `gingugu_xray.cli:run`). Exit 0 ok, 1 on a git or X-ray failure, 2 on bad usage.
- **Host contract:** `host.__all__` is `state_dir`, `version`, `namespace`, `scar_hits`, `can_read`, `require_write`. gingugu answers each one in its `gingugu/xray_host.py`. A new question is added on both sides in the same release pair.
- **Imported by gingugu:** `cli.main`, the hook modules, the `*_tool` modules (including `links.tool`), `brief`, `extract`, `store`, `local`, `summary`, `scar_query`, `shown`, `board_brief`, `ledger`. gingugu pins `gingugu-xray>=0.1,<0.2`, so a breaking change to any of these is a minor bump here and a pin change there.
- **Switches:** `GINGUGU_XRAY_STATE` (standalone state root, absolute), `MEMORY_XRAY_REPOS` (folders searched for sibling checkouts), and the on/off switches `MEMORY_XRAY_MAP`, `_HISTORY`, `_SURFACE`, `_TRIPWIRE`, `_ROUTES`, `_TABLES`, `_ENV`, `_DEPS`, `_DOCS`, `_LINKS`, `_SCARS`, `_BOARD`, `_BEYOND` (which also takes `names`: follow, but print no other package's name or path).

## Data Model

- **Nothing is stored in the repo being read.**
- **State directory** (owner-only): with gingugu, `hook-sessions` beside the memory database; standalone, an `xray-state` folder under `GINGUGU_XRAY_STATE` or the platform data directory. It holds the parse cache, the per-repo graph cache, the graph and parse caches of installed packages (`xray-installed-*.json`), the history cache, per-file fact caches, the links cache and per-session "already shown" records. Entries are swept after 7 days. The ledger, `xray-ledger.jsonl`, sits beside the state directory (in its parent), not inside it, and rotates to `.1` past 5 MB. Under gingugu the state directory is shared with gingugu's other hooks.
- **Every cache is untrusted input** when read back and is shape-checked before use.
- **Snapshots** (files, edges, rank) live in gingugu's memory database, in tables gingugu owns (`xray_snapshots`, `xray_files`, `xray_edges`, its `migrations/xray.py`). `store.py` reads and writes them through the namespace grants `host` supplies, keeping 5 snapshots per namespace. There is no snapshot store without gingugu.

## Release State

- Current version: **0.2.1** (PyPI, 2026-12-30). Patch: a TS/JS tree whose values define each other keeps its call graph (`vite` as an installed dependency had none).
- 0.2.0 (2026-12-29): X-ray reads Rust; `surface` follows calls out of the repo into installed dependencies and sibling checkouts in every language; Terraform joins the surface map; git calls run no command a checkout's config names.
- 0.1.0 (2026-12-27): First release as its own package: X-ray moved out of gingugu with its history (gingugu 0.70.0 is the first gingugu that depends on it).
- Released by pushing a `v*` tag: `.github/workflows/release.yml` tests, checks the tag against the package version, builds and publishes through PyPI trusted publishing, then cuts the GitHub release from `CHANGELOG.md`.
