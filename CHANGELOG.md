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
    `unused`, `routes`, `links`, and `cargo test` runs in the test ledger.
  Limits: a call inside a macro's arguments is not seen; a generic's method and
  an inferred type stay unresolved; a router nested under a prefix (`.nest`,
  `web::scope`) is listed without it; warp filters are not read.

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
