# Status

<!-- What belongs here: the live state of the work. Updated on every PR, without
exception. Move items down the page as they progress: Backlog, In Flight,
Recently Completed. Note anything blocked, and on what. -->

## In Flight

- **README names gingugu by its new positioning (2026-12-28, `docs/rebrand-positioning`).** The
  Overview calls gingugu "the brain your coding agents share", adds that X-ray is the part that
  understands the code, and says the tool, command and hooks are implemented here and wired in by
  gingugu. Matches gingugu #266. Wording only.
- **Lint skips the hook kit (2026-12-28, `docs/rebrand-positioning`).** `ruff` and `black` exclude
  `.claude/`, as gingugu does: those files are written by `gingugu harness`, not part of the package.

## Recently Completed

- **Rust reader (2026-12-29, `feature/rust-reader`, unreleased).** A fourth code language, covered by every map
  Go is covered by. `lang/rust.py` (adapter; `tree-sitter-rust` 0.24.x pinned by range), `rust_cargo.py`
  (package, `[lib]`, `[[bin]]`, layout roots, declared deps), `rust_modules.py` (each file's crate and module
  path; `resolve` names what a path reaches), `rust_walk.py` (`mod`, inline modules, flattened `use`),
  `rust_symbols_walk.py` + `rust_symbols.py` (defs as `Type.method` / `inner.Type.method`; path calls, `use`
  binds, globs, re-exports 4 deep, `self`, typed receivers, impl blocks anywhere in the crate, trait dispatch
  into `Symbols.virtual`; a path is external only when its head is the standard library or a declared
  dependency), `rust_surface_walk.py` (entries: `main`, verb attribute macros, axum/actix `.route`; `sql.built`),
  `rust_valid.py` (cache shape). `surface_catalog` gains Rust sinks, `SQL_METHODS["rust"]` and entry kinds.
  `dep_cargo.py` + `dep_scan`/`dep_imports`/`dep_map`/`dep_locks`/`dep_reach` (ecosystem `rust`), `env_scan`,
  `table_scan`, `unused_conventions` (harness and export attributes), `unused_tool`, test-name rules
  (`lang.is_test`, `hook_common`, `env_hook`, `links.model`), `links` provides and mentions (`rs:` keys),
  `ledger_runs` (`cargo test`, `cargo nextest run`). `EXTRACTOR_VERSION` 24. Measured: ripgrep 9,303 calls,
  4,384 resolved; axum 7,871 calls, 1,710 resolved; no linker failure. Not done: calls inside macro arguments,
  generic and inferred receivers, `.nest`/`web::scope` prefixes, warp, ORM table sinks (sqlx, diesel), struct
  fields as receivers (`self.field.method()`), Rust in `variants` beyond what is language-neutral.

- **Git calls do not run commands a checkout's config names (2026-12-29, `fix/security-hardening`).** `safe_git.py`:
  `env` builds the environment every git call runs in - `GIT_OPTIONAL_LOCKS=0`, `GIT_NO_LAZY_FETCH=1`,
  `GIT_ALLOW_PROTOCOL=none`, and config overrides as `GIT_CONFIG_KEY_n`/`VALUE_n` pairs (a filter can be named
  `a=b`, which `-c` cannot express): `core.fsmonitor=false`, `core.hooksPath=/dev/null`, `submodule.recurse=false`,
  every `filter.*.clean|smudge|process|required` key the checkout sets (local or worktree scope, includes too) set
  back to the user's own value or to nothing/`false`, `hook.<name>.enabled=false` for every hook the checkout
  defines, and the LFS filter off when the checkout sets `lfs.extension.*`. `flags` adds `--no-ext-diff
  --no-textconv` to `diff`, `show` and `log`, and `--ignore-submodules=all` to `status` and `diff`. `scan.git` and
  `unused_refs._tracked` use both; an unreadable config is an `XrayError`, never an unguarded run.
  `tests/test_xray_git_planted_config.py` plants real commands; every test shows plain git running its plant
  before asserting X-ray's call runs none (the LFS-extension case is checked on the computed overrides).
  Workflow actions pinned to commit hashes, `.github/dependabot.yml` added.
- **Knowledge base filled in (2026-12-27).** The `.ai/` files describe the package as it stands at 0.1.0.
- **README on the project template (2026-12-27, #1, #2).** `README.md` follows `docs/templates/readme-template.md`; `CLAUDE.md` says every README does.
- **0.1.0 released (2026-12-27).** X-ray stands as its own package: import name `gingugu_xray`, command `gingugu-xray`, CI on Linux, macOS and Windows, trusted-publishing release workflow.

## Backlog

- `safe_git`: a checkout that sets `core.worktree` can point X-ray's reads at another directory on the same machine (disclosure to the local user, no command runs); decide whether to refuse it.
- `safe_git`: a checkout that sets `filter.<name>.process` over a user filter defined with `clean`/`smudge` only gets that filter skipped, so the file can read as modified.

- The parse cache header is keyed on the host's version (`host.version()`); it should key on this package's own version.
- `gingugu-xray --help` prints its program name as `gingugu xray`.
- No branch protection on `main` yet.
- `tests/conftest.py` isolates state only when gingugu is not installed; make it hold with gingugu in the same environment.
- README does not list the command flags (`--json`, `--limit`, `--files`, `links --warm`, `deps --package`).
- The PyPI project page shows the 0.1.0 README until the next release.
