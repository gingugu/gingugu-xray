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

- **Rust reader (2026-12-29, `feature/rust-reader`, unreleased; stacked on `fix/guard-limits-and-package-reach`).**
  A fourth code language, covered by every map Go is covered by. `EXTRACTOR_VERSION` 27.
  - Reading: `lang/rust.py` (adapter; `tree-sitter-rust` 0.24.x pinned by range; `is_test` by Cargo's layout:
    `tests/` and `benches/` above `src` only), `rust_cargo.py` (package, `[lib]`, `[[bin]]`, layout roots,
    declared deps), `rust_modules.py` (each file's crate and module path; `resolve`), `rust_walk.py` (`mod`,
    inline modules, flattened `use` with its visibility, `extern crate`).
  - Call graph: `rust_symbols_walk.py` + `rust_symbols.py` (defs as `Type.method` / `inner.Type.method`; path
    calls, `use` binds, globs, re-exports 4 deep, `self`, typed receivers, impl blocks anywhere in the crate,
    trait dispatch into `Symbols.virtual`), `rust_macro_walk.py` (calls inside a macro's arguments, read from the
    token tree: `name(`, `a::b::name(`, `value.name(`; a `macro_rules!` body is no code), `rust_shapes_walk.py` +
    `rust_symbols_recv.py` (a method on a field or on a call's result, typed from struct field declarations and
    declared results; a `T: Trait` parameter reaches every implementer). A variant or tuple-struct constructor
    is not a call; a primitive type's function is the standard library.
  - Surface: `rust_surface_walk.py` (entries: `main`, verb attribute macros, axum/actix `.route`; `sql.built`),
    `rust_mount_walk.py` (axum `.nest`/`.merge`, actix `web::scope` and `.service`: prefixes within an
    expression and across functions and files through mount records), `surface_orm_rs.py` (sqlx, diesel,
    rusqlite, tokio-postgres as `db` sinks with a mode; `sqlx::query!` is the call `sqlx.query`).
  - Other maps: `dep_cargo.py` + `dep_scan`/`dep_imports`/`dep_map`/`dep_locks`/`dep_reach` (ecosystem `rust`),
    `env_scan`, `table_scan`, `unused_conventions`, `unused_tool`, test-name rules, `links` provides and
    mentions (`rs:` keys), `ledger_runs` (`cargo test`, `cargo nextest run`).
  - Beyond the crate: the linker hands every call that leaves the crate (a path headed by a crate name, never
    the prelude or the standard library) to `Collector.leave` as crate-and-module path plus item
    (`rust_symbols_out.handoff`): `go`, `Client.send`, `make.return.send`, `Holder.inner.send`,
    `make.return.engine.run`; one too long to name goes as `?` and is counted. It writes `Symbols.aliases`:
    what a `pub use` shows (a `pub use m::*` each definition of `m`; a private or `pub(crate)` `use` nothing),
    a method whose impl is in another file or comes from a trait, a field's type, what a function returns,
    the file each module lives in (`a.b.mod`), and what it only passes on from another crate
    (`extern.other.f`, for `pub use other::f` and `pub extern crate other as o`). `beyond/rust.py`: identity is
    the package name of the root `Cargo.toml` and of each workspace member (`-` as `_`; a name two members
    share is nobody's), a renamed dependency is matched under its real name, `locate` reads the module files
    and definitions from the aliases, `redirect` names what a facade passes on and `surface_beyond._redirected`
    follows on from that checkout by what it declares.
  - Measured (resolved / external / unresolved calls): ripgrep 4,384 / 2,313 / 2,606 before the macro and
    receiver work, 7,349 / 4,068 / 4,776 after; axum 1,710 / 2,654 / 3,507 before, 2,731 / 4,255 / 5,947 after
    (more calls are seen at all: every count rises). No linker failure. Every command and the read, edit and
    bash hooks ran on both.
  - Tests: `test_xray_lang_rust.py`, `test_xray_symbols_rust.py`, `_macros.py`, `_values.py`,
    `test_xray_surface_rust.py`, `_mounts.py`, `test_xray_surface_beyond_rust.py`, `_values.py`, `_reach.py`,
    `test_xray_deps_rust.py`, `test_xray_rust_maps.py`.

- **The surface map follows calls out of the repo, in every language (2026-12-29, `fix/guard-limits-and-package-reach`, unreleased).**
  One contract, `beyond/`: a `Reader` per language (`package`, `declares`, `identity`, `same`, `holds`, `locate`,
  `shown`; `Declaring` answers the first two through `dep_scan`), `beyond/siblings.py` (the provider rule: the
  caller declares the dependency, exactly one sibling checkout says it is that project and holds the package,
  plain folder name, at most 400 looked at), and `surface_beyond.py`, which knows no language: `_World` reads
  each checkout once (`MAX_CHECKOUTS` 8), `_Checkout` folds what a call reaches there (one reach a sink name,
  `MAX_PER_CALL` 8) into the caller as sinks of the call site, recursively to `MAX_DEPTH` 3 with a cycle guard,
  and counts what it could not follow at every level (`not_followed`, `unresolved`). Each linker hands calls out
  through `Collector.leave(rel, rec, spec, name)` into `Symbols.outs` (`(path, caller, spec, name, line)`) and
  writes `Symbols.aliases` (re-exports, inherited methods, `<fn>.return` -> the class it returns) so the
  providing checkout can resolve its own public names from the cached graph. `EXTRACTOR_VERSION` 25.
  - Python (`beyond/python.py`, `symbols_out.py`, `symbols_alias.py`): dotted names, re-exports, inherited
    methods and constructors, methods on a value from the package (constructed, annotated, made by a typed
    factory, chained).
  - Go (`beyond/go.py`, `lang/go_symbols_out.py`): `pkg.Do()`, methods on values of another module's type,
    `New.return.Do`.
  - TS/JS (`beyond/typescript.py`, `lang/ts_leave.py`): every import form, subpaths, barrels, `main` in build
    output mapped back to `src/`, class methods, inherited methods, `make.return.send`.
  - Terraform (`beyond/terraform.py`, `lang/terraform_surface.py`): Terraform joins the surface map (a Lambda
    block is a `lambda` entry starting at its Python or Node handler, a module block an `iac` entry reaching
    what its directory deploys; the Terraform parse keeps line numbers; `LangResult.deferred` is settled in
    `extract` once every language has linked), and a module source that leaves the repo is an out-call followed
    into the one sibling that is that repo (git origin or folder; `identity` may give several names).
  - `surface_tool.answer` merges it all, unreached sinks keep their note, one line of text.
    `MEMORY_XRAY_BEYOND`: `0`/`off`/`false` off, `names` follows but hides each sibling's folder, file and line.
  - Measured on gingugu: `code_xray` went from 2 sinks to 62 (`subprocess.run` through `gingugu_xray`); 299
    calls into 20 packages are named as not read, Python and TypeScript both. Tests: `test_xray_surface_beyond.py`
    (22), `_go.py` (15), `_ts.py` (18), `_tf.py` (10), `test_xray_surface_tf.py` (6).
- **A redirected working tree is refused (2026-12-29, same branch).** `safe_git.env` raises when the checkout's
  own config sets `core.worktree` and the working tree git then names is not the folder holding the `.git`
  above the call, or there is no `.git` above it and `GIT_DIR` is not set (a bare-layout folder); a submodule's
  own setting passes. The check runs with every override already in force.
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

- `safe_git`: a checkout that sets `filter.<name>.process` over a user filter defined with `clean`/`smudge` only gets that filter skipped, so the file can read as modified. Not fixable through git config (no key can be unset from outside, and an empty `process` switches the whole filter off, measured 2026-12-29); it would take a filter-protocol shim that runs the user's own command.
- `beyond`, not followed and not counted: Go `pkg.Var.M()`, a field or interface of another module's type, a chain more than one method past its root, an unaliased import whose package name differs from its last path segment; TS/JS chains (`a.b.c()`), `export * as ns`, import-then-re-export without a source, `exports.x =`, anonymous default exports, wildcard `exports` keys, packages inside a monorepo sibling; calls past `MAX_OUTS`.
- `beyond`, counted but not followed: a function with no declared return type (Python, TS, Go) hides the methods called on its result; an installed package with no sibling checkout; Go `replace`, `go.work`, `vendor/`, a `go.mod` below the checkout root; Terraform registry sources, a relative source two levels above the repo, `handler = var.handler` in a reusable module; non-Python, non-Node Lambda runtimes (listed as entries with no start).
- Terraform: one-line `module` blocks are not parsed; `?ref=` is not compared with the sibling's working tree; Terragrunt `.hcl` and `.tf.json` are outside the adapter; no infrastructure sinks (IAM, public buckets) exist.
- Rust, not read: warp filters; clap commands (a derived `Subcommand` variant has no handler to start from: dispatch is a `match`); `App::configure(f)` and a router passed as an argument (no prefix carried); impl-level type parameters (`impl<T: Trait> S<T>`); a macro's turbofish calls, calls on a call's result or on a field inside a macro's arguments, and whatever a macro generates (`axum`'s `get` is made by `top_level_handler_fn!`, so it has no definition); a value typed by inference alone; diesel and sea-orm query builders on the repo's own schema types; an inline `#[cfg(test)] mod` counts as part of its source file.
- Rust, across crates: two calls on one line that reach the same sink keep one note; a `Type::new` is taken to return `Type`.
- Follow a spawned process into the repo that provides the command: `subprocess.run(["some-tool", ...])` is an exec sink today and stops there. Wanted (Mr. Boomtastic, 2026-12-29): resolve the command to the sibling checkout that declares it (`[project.scripts]`) and carry on into its entry point, as `surface_beyond` does for packages.

- The parse cache header is keyed on the host's version (`host.version()`); it should key on this package's own version.
- `gingugu-xray --help` prints its program name as `gingugu xray`.
- No branch protection on `main` yet.
- `tests/conftest.py` isolates state only when gingugu is not installed; make it hold with gingugu in the same environment.
- README does not list the command flags (`--json`, `--limit`, `--files`, `links --warm`, `deps --package`).
- The PyPI project page shows the 0.1.0 README until the next release.
