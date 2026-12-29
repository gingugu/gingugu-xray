# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses
[Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added

- **Rust.** X-ray reads Rust: `.rs` files through tree-sitter, placed in their
  crate's module tree from `Cargo.toml`. Every map that covers Go covers Rust:
  - the import graph (`mod`, `use`, other crates of the repo by import name);
  - the call graph (paths, `use` aliases, globs and re-exports, `self`, typed
    receivers, a trait call linked to every implementer);
  - `surface`: command execution, dynamic loading, deserialisation, file writes
    and outbound network as sinks; `fn main`, actix-web and rocket route
    attributes, and axum and actix `.route` method routers as entry points; a
    query handed a `format!` string as `sql.built`;
  - `deps` (`Cargo.toml`, `Cargo.lock`), `env` (`env::var`, `env!`), `tables`,
    `unused`, `routes`, `links`, and `cargo test` runs in the test ledger;
  - the cross-repo follow: a call into a sibling crate your `Cargo.toml` declares
    (also under a `package = ` rename) is followed into that checkout, through
    `pub use` re-exports, methods on its structs and impl blocks in other files.
  Limits: a call inside a macro's arguments is not seen; a generic's method and
  an inferred type stay unresolved; a router nested under a prefix (`.nest`,
  `web::scope`) is listed without it; warp filters are not read; a sibling that
  is a workspace with no `[package]` at its root is not followed.
- **The surface map follows a call out of the repo.** A handler that hands its
  work to another package used to look like a handler that reaches nothing.
  `surface` now follows a call into another Python package into the sibling
  checkout that provides it, and on into the packages that one calls, up to
  three packages deep. A sink reached there is listed against the call site in
  your repo and marked `beyond`, with the package function called, the checkout
  the sink is in, its file and line, and the checkouts the path went through.
  - A sibling is followed only when your `pyproject.toml` declares the
    dependency, the sibling's `pyproject.toml` names that project, it holds the
    package, and it is the only sibling that does. A folder that merely
    contains the package, or two checkouts claiming one project, are not
    followed.
  - What was not followed is counted at every level: `beyond.not_followed`
    (calls into packages that were not read) and `beyond.unresolved` (calls
    into a package that was read, to a name that is not a definition there,
    such as a re-export). "No sink listed" is never "no sink reached".
  - Limits: Python and Rust; an installed package with no sibling checkout is not
    read; at most 8 checkouts a map and 8 distinct sinks a call.
  - `MEMORY_XRAY_BEYOND=off` keeps the map inside the repo.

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
