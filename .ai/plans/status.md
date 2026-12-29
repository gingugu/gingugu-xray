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
  **Cross-repo follow (same branch, merged onto `fix/guard-limits-and-package-reach` @ 3a64691;
  `EXTRACTOR_VERSION` 25).** The Rust linker hands every call that leaves the crate and is no catalogue sink to
  `Collector.leave` with the crate and module path (`acme_lib.util`) and the item (`go`, `Client.new`,
  `Client.send`) apart (`rust_symbols_out.handoff`), and fills `Symbols.aliases`: what a `use` brings into a
  module (re-exports), a method whose impl block sits in another file, a trait's default method on an
  implementing type. `beyond/rust.py` (`READER`): identity is the root `Cargo.toml`'s `[package].name` (`-` as
  `_`), a renamed dependency is matched under its real name, `holds` is the library root, `locate` walks the
  module path by Cargo's layout then the definition through the aliases. Not handed over: a method on a value
  made by a function of the other crate (its type is not named), calls inside macro arguments. Not followed:
  a workspace root with no `[package]`, a `#[path]` module. Tests: `tests/test_xray_surface_beyond_rust.py` (9).

- **The surface map follows calls into other packages (2026-12-29, `fix/guard-limits-and-package-reach`, unreleased).**
  The Python linker keeps calls into another package that are not catalogue sinks (`Symbols.outs`: path, caller,
  dotted target, line; not the standard library, not a builtin, not a `__` name; at most `MAX_OUTS` 20,000 a
  language; `EXTRACTOR_VERSION` 23). `surface_siblings` decides the provider: the calling checkout declares the
  dependency in its `pyproject.toml`, exactly one sibling (a checkout directly inside a `repo_id.roots` folder or
  one of its group folders, plain folder name, at most 400 read) names that project in its own and holds the
  package. `surface_beyond.read` builds each checkout once (`_World`, at most `MAX_CHECKOUTS` 8), resolves
  `pkg.mod.fn` to a definition (a class to its own `__init__`), and folds what it reaches (one reach a sink name,
  at most `MAX_PER_CALL` 8) into the caller as sinks of the call site, recursively to `MAX_DEPTH` 3 with a cycle
  guard. Each sink carries a `beyond` note: call, the checkout and file and line the sink is in, hops, and the
  checkouts gone through. A sink the repo calls itself on that line is never relabelled. Calls not followed are
  counted at every level: `beyond.not_followed` (package not read) and `beyond.unresolved` (read, name not a
  definition). `surface_tool.answer` merges it all, unreached sinks keep their note, one line of text.
  `MEMORY_XRAY_BEYOND` (`0`, `off`, `false`) switches it off. The hooks' surface notes are unchanged. Measured on
  gingugu: `code_xray` went from 2 sinks to 62, with `subprocess.run` reached through `gingugu_xray`; 161 calls
  into 14 packages are named as not read, including ones `gingugu_xray` itself makes. Tests:
  `tests/test_xray_surface_beyond.py` (19).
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
- `surface_beyond`: Python only; a name a package re-exports from another module, and a class that only inherits its `__init__`, are counted unresolved; an installed package with no sibling checkout is not read; a project whose import name differs from its distribution name, or with no `pyproject.toml`, is never a provider; calls past `MAX_OUTS` are neither followed nor counted.
- Follow a spawned process into the repo that provides the command: `subprocess.run(["some-tool", ...])` is an exec sink today and stops there. Wanted (Mr. Boomtastic, 2026-12-29): resolve the command to the sibling checkout that declares it (`[project.scripts]`) and carry on into its entry point, as `surface_beyond` does for packages.

- The parse cache header is keyed on the host's version (`host.version()`); it should key on this package's own version.
- `gingugu-xray --help` prints its program name as `gingugu xray`.
- No branch protection on `main` yet.
- `tests/conftest.py` isolates state only when gingugu is not installed; make it hold with gingugu in the same environment.
- README does not list the command flags (`--json`, `--limit`, `--files`, `links --warm`, `deps --package`).
- The PyPI project page shows the 0.1.0 README until the next release.
