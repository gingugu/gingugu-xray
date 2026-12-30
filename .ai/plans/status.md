# Status

<!-- What belongs here: the live state of the work. Updated on every PR, without
exception. Move items down the page as they progress: Backlog, In Flight,
Recently Completed. Note anything blocked, and on what. -->

## In Flight

- **macOS tests run locally; CI is Linux and Windows (2026-12-30, `chore/ci-macos-local`).** The `macos-latest` cell is out of `ci.yml`: GitHub is short of arm64 macOS runners (actions/runner-images#15291, open, capacity acknowledged 2026-11-20, no date given), and the cell spent most runs waiting 15 minutes for a machine it never got. The macOS suite runs on an Apple Silicon Mac before every push (`uv run --python 3.13 pytest -n auto`), written into `.ai/standards/01-code-and-testing.md` and `CLAUDE.md`. The cell returns when that issue is closed as resolved (Backlog).
- **TS/JS values that define each other (2026-12-30, #8). RELEASED in 0.2.1.** Found by running
  `surface` on gingugu with the dependency follow: `vite`'s bundled output sent `ts_symbols_orm._var` ->
  `ts_symbols_returns.of_ref` -> `_var` round until `RecursionError`, which `symbols_guard.contained` turned
  into no call graph for the package. `_var` now refuses a variable it is already typing (`_asking`).
  `vite` links: 3,288 edges, 32 sinks, where it had none. `EXTRACTOR_VERSION` 30.
  Tests: `test_xray_symbols_ts_cycles.py`.

- **Rust reader (2026-12-29, #7). RELEASED in 0.2.0.**
  A fourth code language, covered by every map Go is covered by. `EXTRACTOR_VERSION` 29.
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
    and definitions from the aliases, `redirect` names what a facade passes on and `beyond/redirect.py`
    follows on from that checkout by what it declares. `beyond/installed_rust.py` reads a crate where Cargo put
    it: the checkout a `path` dependency points at (a known sibling only), else, at the one version `Cargo.lock`
    records with a registry `source` (no lock, two versions, a `git` or `path` dependency: not followed), the
    directory `.cargo/config` (then `config.toml`) replaces `crates-io` with (the folder whose manifest is that
    crate at that version with its library; once one is in use the registry is never read), else
    `$CARGO_HOME/registry/src/<index>/<name>-<version>` (an absolute `CARGO_HOME` only).
  - Trust (`test_xray_rust_trust.py`): `rust_modules.resolve` takes a crate name for another crate of the
    repo only through `Tree.deps` (the package's own lib, a `path` dependency, the `[workspace.dependencies]`
    of the nearest workspace root by `path`; by the key under `package =`, else by the library's name; never a
    name in `STD` or one the package also takes from elsewhere); `rust_modules._standing` keeps the
    packages Cargo would build (a manifest inside another package's folder only when a standing package or
    workspace names it: a `path` dependency, or a `members` pattern matched a folder at a time, minus
    `exclude`); a root file belongs to the nearest of them above it and to no other,
    and a file no manifest names takes the nearest one's dependencies; `r#name` is `name`; manifests (2,000),
    dependency keys, module depth (64), impl rows and macro paths are bounded; the crate-root fallback for a bare path is the 2015 edition's only; a leading `::`
    is carried as `rust_walk.ABSOLUTE`; `redirect.follow` passes a name through at most `MAX_CHAIN` facades; `rust_symbols._Linker._glob` answers each (file, module, name, hop) once, within 2,000,000 lookups a
    link, and keeps 64 globs a file; `rust_walk` caps `use`-list depth; manifests nested past the parser's limit are malformed,
    not a crash; `_Checkout.reach` marks a redirect in progress so two facades end; a rename recorded by
    one checkout (`rust.real`) adds a name to look for and replaces none; workspace members and `[lib] path`
    reached through a link or a backslash are not read.
  - Measured (resolved / external / unresolved calls): ripgrep 4,384 / 2,313 / 2,606 before the macro and
    receiver work, 7,351 / 4,069 / 4,777 after; axum 1,710 / 2,654 / 3,507 before, 2,734 / 4,240 / 5,960 after
    (more calls are seen at all: every count rises). No linker failure. Every command and the read, edit and
    bash hooks ran on both.
  - Tests: `test_xray_lang_rust.py`, `test_xray_symbols_rust.py`, `_macros.py`, `_values.py`,
    `test_xray_surface_rust.py`, `_mounts.py`, `test_xray_surface_beyond_rust.py`, `_values.py`, `_reach.py`,
    `test_xray_deps_rust.py`, `test_xray_rust_maps.py`, `test_xray_surface_installed_rust.py`, `test_xray_rust_trust.py`.

## Recently Completed

- **The surface map follows calls out of the repo, in every language (2026-12-29, #6). RELEASED in 0.2.0.**
  - **Contract** (`beyond/`): a `Reader` per language (`package`, `declares`, `identity`, `same`, `holds`,
    `locate`, `shown`; optional `direct`, `group`, `also_declared`; `Declaring` answers the first two through
    `dep_scan`). Linkers hand calls out through `Collector.leave(rel, rec, spec, name)` into `Symbols.outs`
    (`(path, caller, spec, name, line)`; `name` may be a member path, `return` meaning "what the thing before it
    returns", or `?` for a target that cannot be named) and write `Symbols.aliases`: what the checkout shows of
    itself (re-exports, inherited members, `<fn>.return`, the class a field or variable holds).
  - **Who is read** (`beyond/installed.py`, then `beyond/siblings.py`): the copy the repo has installed first
    (`installed_py.py` dist-info in the root virtualenv, `installed_node.py` `node_modules`, `installed_go.py`
    `replace` / `vendor/modules.txt` / module cache, `installed_rust.py` path dependency / untracked `vendor/<crate>` /
    Cargo registry at the locked version, `installed_tf.py` `.terraform/modules/modules.json`), read as
    a plain directory (`plain_tree.py`: no link followed, 4,000 files / 64 MB / 4,000 folders or the tree is
    refused whole, cached under a fingerprint of name, version and each file's path, size and mtime); an
    editable, linked or replaced install is the checkout it points at. Otherwise the sibling rule: the caller
    declares the dependency and exactly one sibling checkout is that project and holds the package. Terraform:
    a git source is the checkout whose origin is that host, owner and name; a relative source is that folder
    beside the caller (`Reader.direct`).
  - **The follower** (`surface_beyond.py`, result and text in `beyond/report.py`): `_World` reads each provider
    once, keyed by language, declared name and package; `_Checkout` folds what a call reaches there (one reach a
    sink name, `MAX_PER_CALL` 8) into the caller as sinks of the call site, to `MAX_DEPTH` 3 with a cycle
    guard. Caps, direct and deeper apart: 8 + 8 sibling checkouts, 24 + 16 installed copies; a 45-second budget
    checked before each uncached installed build (`deferred`). Every reader call is contained: a provider that
    fails is a package not followed. `not_followed` and `unresolved` are counted at every level.
  - **Languages**: Python (`beyond/python.py`, `symbols_out.py`, `symbols_alias.py`, `symbols_call.py`), Go
    (`beyond/go.py`, `go_mod.py`, `lang/go_symbols_out.py`, `go_symbols_shown.py`, `go_imports.py`), TS/JS
    (`beyond/typescript.py`, `lang/ts_out.py`, `ts_leave.py`), Rust (`beyond/rust.py`, `redirect.py`,
    `lang/rust_symbols_out.py`), Terraform (`beyond/terraform.py`,
    `lang/terraform_surface.py`).
  - **Terraform in the surface map**: a Lambda block is a `lambda` entry starting at its Python or Node
    handler, a module block an `iac` entry reaching what its directory deploys; the Terraform parse keeps line
    numbers; `LangResult.deferred` is settled in `extract` once every language has linked.
  - **Hardening** (from two security reviews): Terraform specs are stripped of credentials and of every query
    parameter but `ref` (`terraform_surface.clean`); `names` mode prints no other package's name, version or
    path (`Beyond.far`, `ELSEWHERE`); an inline entry keeps its callback's last line (`Entry.end`) so sinks
    found for its scope later belong to it; module edges, outs and unresolved rows are bounded.
  - `MEMORY_XRAY_BEYOND`: `0`/`off`/`false` off, `names` follows and hides. `EXTRACTOR_VERSION` 28 (29 with Rust).
  - **Measured on gingugu**: 33 installed packages followed, 41 s with nothing cached and under 1 s after;
    `code_xray` reaches 62 sinks through `gingugu_xray`.
  - **Tests**: `test_xray_surface_beyond.py` (22), `_py_shapes.py`, `_go.py` (15), `_go_shapes.py`, `_ts.py`
    (18), `_ts_shapes.py`, `_ts_packages.py`, `_tf.py` (12), `_hardening.py` (4), `test_xray_surface_tf.py` (6),
    `test_xray_surface_installed.py` (31), `test_xray_plain_tree.py` (10).
- **README names gingugu by its new positioning (2026-12-28, `docs/rebrand-positioning`).** The
  Overview calls gingugu "the brain your coding agents share", adds that X-ray is the part that
  understands the code, and says the tool, command and hooks are implemented here and wired in by
  gingugu. Matches gingugu #266. Wording only.
- **Lint skips the hook kit (2026-12-28, `docs/rebrand-positioning`).** `ruff` and `black` exclude
  `.claude/`, as gingugu does: those files are written by `gingugu harness`, not part of the package.
- **A redirected working tree is refused (2026-12-29, `fix/guard-limits-and-package-reach`).** `safe_git.env` raises when the checkout's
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

- macOS back in CI: restore the commented `macos-latest` cell in `ci.yml` when actions/runner-images#15291 is closed as resolved. Check the issue at each release.
- `safe_git`: a checkout that sets `filter.<name>.process` over a user filter defined with `clean`/`smudge` only gets that filter skipped, so the file can read as modified. Not fixable through git config (no key can be unset from outside, and an empty `process` switches the whole filter off, measured 2026-12-29); it would take a filter-protocol shim that runs the user's own command.
- `beyond`, not followed and not counted (X-ray cannot know the call leaves): a call on a value whose type nothing gives. Python: an untyped parameter, an element of a collection. Go: a map or slice element, a channel receive, a type switch, a composite literal or parenthesised expression as receiver, a selector chain that mixes calls and fields past its root (`x.f().g.m()`), a package whose name has nothing to do with its import path and no alias, a dot import. TS/JS: an untyped parameter, a destructured value, a global, a callee with no name or `this` at its root. Any language: calls past `MAX_OUTS`.
- `beyond`, counted but not followed: compiled extensions (no source); a package the repo uses without declaring it; an installed tree over the `plain_tree` caps; a Python function whose returns construct different things; a virtualenv outside the repo root, a distribution with neither `top_level.txt` nor `RECORD`, an editable install with no `direct_url.json`; dependencies of dependencies under pnpm, Yarn PnP; a CommonJS entry built from a conditional `require`; Go: a value two declarations type differently, a path of names longer than 8, a field or result typed by a third module, an interface with more than 16 implementers, a name two files of one package define (build tags), a `go.mod` more than two folders below the checkout root; TS/JS: a namespace import exported again, an inline member of `export default { k: () => ... }`, an array or generic field, a workspace glob deeper than `dir/*`, an `exports` key with more than one `*`, a path longer than 8 segments; Terraform: a registry source not yet fetched by `terraform init`, a relative source two levels above the repo, a module called from inside a fetched module, `handler = var.handler` in a reusable module; non-Python, non-Node Lambda runtimes (listed as entries with no start).
- `beyond`: a dependency counts as declared when a manifest at the repo root or one folder down declares it, or a `package.json` up to three folders down (`siblings.declared`, `nested_packages`): the follower is not told which file a call sits in, so the nearest manifest is not picked.
- `beyond`: the 45-second budget is checked before each installed build, not during one, and only installed trees are budgeted (checkouts are not); nothing evicts old installed-package caches from the state directory.
- Terraform surface: a Lambda whose code location or `handler` is not written out in the file gets no entry and is not counted.
- Terraform: one-line `module` blocks are not parsed; `?ref=` is not compared with the sibling's working tree; Terragrunt `.hcl` and `.tf.json` are outside the adapter; no infrastructure sinks (IAM, public buckets) exist.
- Installed copies, not covered: a pnpm or yarn-PnP layout (packages are links or archives); a Python distribution without `top_level.txt` or `RECORD`, a `.pth`/namespace-only editable install with no `direct_url.json`, a virtualenv outside the repo root; a compiled extension (`.so`, `.node`, cgo) has no source to read; a Go `go.work`, and a module whose version is in neither the repo's nor the caller's `go.mod`; a Terraform module called from inside another fetched module (nested `modules.json` keys); CommonJS packages whose entry is a conditional `require` (React) resolve few names.
- Rust, not read: warp filters; clap commands (a derived `Subcommand` variant has no handler to start from: dispatch is a `match`); `App::configure(f)` and a router passed as an argument (no prefix carried); impl-level type parameters (`impl<T: Trait> S<T>`); a macro's turbofish calls, calls on a call's result or on a field inside a macro's arguments, and whatever a macro generates (`axum`'s `get` is made by `top_level_handler_fn!`, so it has no definition); a value typed by inference alone; diesel and sea-orm query builders on the repo's own schema types; an inline `#[cfg(test)] mod` counts as part of its source file.
- Rust, trust (each only makes a call show as not followed or unresolved, never as followed into other code): a nested `Cargo.lock` or manifest naming a crate can stop that crate being followed; a file full of glob imports can use up the link's glob budget; a leading `::` inside a braced `use ::{…}` list is not carried; `.cargo/config` above the repo, `$CARGO_HOME/config.toml` and `CARGO_SOURCE_*` are not read; `path` dependency chains deeper than 8 are not linked.
- Rust, across crates: two calls on one line that reach the same sink keep one note; a `Type::new` is taken to return `Type`.
- Follow a spawned process into the repo that provides the command: `subprocess.run(["some-tool", ...])` is an exec sink today and stops there. Wanted (Mr. Boomtastic, 2026-12-29): resolve the command to the sibling checkout that declares it (`[project.scripts]`) and carry on into its entry point, as `surface_beyond` does for packages.

- The parse cache header is keyed on the host's version (`host.version()`); it should key on this package's own version.
- `gingugu-xray --help` prints its program name as `gingugu xray`.
- No branch protection on `main` yet.
- `tests/conftest.py` isolates state only when gingugu is not installed; make it hold with gingugu in the same environment.
- README does not list the command flags (`--json`, `--limit`, `--files`, `links --warm`, `deps --package`).
- The PyPI project page shows the 0.1.0 README until the next release.
