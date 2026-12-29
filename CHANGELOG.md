# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses
[Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added

- **Rust.** X-ray reads Rust: `.rs` files through tree-sitter, placed in their
  crate's module tree from `Cargo.toml`. Every map that covers Go covers Rust:
  - the import graph (`mod`, `use`, `extern crate`, other crates of the repo);
  - the call graph: paths, `use` aliases, globs and re-exports, `self`, typed
    receivers, a method on a field or on a call's result, a trait call (also
    through a `T: Trait` parameter) linked to every implementer, and the calls
    inside a macro's arguments (`println!`, `assert_eq!`, `vec!`, `format!`,
    `select!`);
  - `surface`: command execution, dynamic loading, deserialisation, file writes,
    outbound network and database clients (sqlx, diesel, rusqlite,
    tokio-postgres) as sinks; `fn main`, actix-web and rocket route attributes,
    and axum and actix `.route` method routers as entry points, under the
    prefixes they are nested in (`.nest`, `.merge`, `web::scope`); a query
    handed a `format!` string as `sql.built`;
  - `deps` (`Cargo.toml`, `Cargo.lock`), `env` (`env::var`, `env!`), `tables`,
    `unused`, `routes`, `links`, and `cargo test` runs in the test ledger;
  - the cross-repo follow: a call into a sibling crate your `Cargo.toml` declares
    (also under a `package = ` rename, also a member of a workspace checkout) is
    followed into that checkout, through `pub use` re-exports, methods on its
    structs, their fields and what its functions return, and on through a
    facade crate's `pub use other::f`.
  Limits: warp filters and clap commands are not read; a value typed by
  inference alone, an impl-level generic and whatever a macro generates stay
  unresolved; inside a macro's arguments only plain calls are recovered.
- **The surface map follows a call out of the repo, in every language X-ray
  reads.** A handler that hands its work to another package used to look like
  a handler that reaches nothing. `surface` now follows the call into the
  sibling checkout that provides the package, and on into the packages that
  one calls, up to three deep. A sink reached there is listed against the call
  site in your repo and marked `beyond`, with the call, the checkout the sink
  is in, its file and line, and the checkouts the path went through.
  - **Python**: `pkg.mod.fn()`, names a package re-exports from `__init__.py`,
    inherited methods and constructors, and methods on an object that came
    from the package (`c = Client(); c.send()`, a typed parameter,
    `c = make(); c.send()`, `make().send()`).
  - **Go**: `pkg.Do()`, methods on a value of another module's type (a
    parameter, local, package variable, struct field, or a function's declared
    result), and methods on what another module's constructor returns.
  - **TypeScript and JavaScript**: named, default, namespace and `require`
    imports, scoped packages and subpaths, barrel files (`export { x } from`,
    `export *`), a `main` that points at build output with the source under
    `src/`, `new Client()` then a method, inherited methods, and methods on
    what a package function returns.
  - **Rust**: `crate::path::f()`, `pub use` re-exports, methods on a struct of
    the crate, on its fields and on what its functions return, workspace
    member crates, and a facade crate's re-exports followed on.
  - **Terraform**: a `module` block whose source is another checkout (a git
    source, with its `//subdir`, or a relative path) reaches what that module
    deploys there.
  - **Who is followed**: your manifest declares the dependency (`pyproject.toml`,
    `go.mod`, `package.json`, `Cargo.toml`; for Terraform the source is the
    declaration),
    exactly one sibling checkout says it is that project, and it holds the
    package. A folder that merely contains the package, or two checkouts
    claiming one project, are not followed.
  - **What was not followed is counted, at every level**: `beyond.not_followed`
    (calls into packages that were not read) and `beyond.unresolved` (calls into
    a package that was read, to a name that is not a definition there). "No
    sink listed" is never "no sink reached".
  - `MEMORY_XRAY_BEYOND=off` keeps the map inside the repo; `=names` follows
    but keeps each sibling's folder, file and line out of the answer.
  - Limits: an installed package with no sibling checkout is not read; at most
    8 checkouts a map and 8 distinct sinks a call; a function with no declared
    return type hides the methods called on its result (counted unresolved).
- **Terraform is in the surface map.** A Lambda function Terraform deploys is
  an entry point at its block, starting at the Python or Node handler it names;
  a `module` block reaches what the directory it sources deploys. A handler
  listed this way is not also listed by its `(event, context)` signature.

### Security

- **X-ray's git calls do not run commands a checkout's own git config names.**
  Measured with planted configs and now closed: clean, smudge and process
  filters (including one in a submodule, and ones with awkward names), hooks in
  `.git/hooks`, at `core.hooksPath` or defined as `hook.<name>.command`, the
  fetch a checkout posing as a partial clone starts for a missing object
  (`core.sshCommand`, `remote.<name>.uploadpack`), and external diff and
  textconv drivers. `core.fsmonitor` stays forced off. A filter you installed
  yourself, such as git LFS in `~/.gitconfig`, keeps running; one set only in
  the checkout's own config (`git lfs install --local`) does not, so such a
  file can show as modified in a brief. This matters for a checkout that
  arrived with its `.git` directory, such as an archive or a shared folder;
  `git clone` does not carry that config.
- A checkout whose config points its working tree at another directory
  (`core.worktree`) is refused: git would list and read that directory as if it
  were the repo. That includes a folder that is itself a git directory (no
  `.git` inside it). A submodule's own setting, which git writes, still works.
- CI and release actions are pinned to commit hashes, with Dependabot proposing
  updates.

### Changed

- The README describes gingugu as the brain your coding agents share, and X-ray
  as the part of it that understands the code. Wording only.

## [0.1.0] - 2026-12-27

### Added

- Codebase X-ray as its own package. The code and its history come from
  [gingugu](https://github.com/gingugu/gingugu), where it shipped as
  `gingugu.xray` through gingugu 0.69.0; earlier changes are in gingugu's
  changelog.
- `gingugu-xray` command: `brief`, `history`, `blindspots`, `docs`, `env`,
  `tables`, `deps`, `routes`, `surface`, `unused`, `links`, `variants`, `drift`,
  `score`.
- Runs without gingugu installed: its own state directory (`GINGUGU_XRAY_STATE`,
  else the platform data directory), no scar tissue, no snapshot grants.
