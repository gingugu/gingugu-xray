# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses
[Semantic Versioning](https://semver.org/).

## [Unreleased]

## [0.2.1] - 2026-12-30

### Fixed

- **A JavaScript package whose values define each other keeps its call graph.**
  Bundled code reuses names (`a = b.m(); b = a.n()`), and one such pair made
  the TypeScript/JavaScript linker give up on the whole tree, so every sink in
  it went unseen (`vite`, read as an installed dependency, was one). The value
  is now left untyped and the rest links. The cached graph rebuilds once.

## [0.2.0] - 2026-12-29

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
    facade crate's `pub use other::f`. A crate that is not checked out is read
    where Cargo put it: the registry copy at the one version `Cargo.lock`
    records, a vendored crate at that version (when `.cargo/config.toml`
    replaces a source with the vendor directory), or the checkout a `path`
    dependency points at. A `git` dependency is not read from the registry.
  Limits: warp filters and clap commands are not read; a value typed by
  inference alone, an impl-level generic and whatever a macro generates stay
  unresolved; inside a macro's arguments only plain calls are recovered.
- **The surface map follows a call out of the repo, in every language X-ray
  reads.** A handler that hands its work to a dependency used to look like a
  handler that reaches nothing. `surface` now follows the call into the
  dependency and on into what that calls, up to three packages deep. A sink
  reached there is listed against the call site in your repo and marked
  `beyond`, with the call, where the sink is (package, file, line) and what the
  path went through.
  - **Where it reads.** The copy your repo has installed comes first, because
    that is what runs: the virtualenv at the repo root (`.venv`, `venv`, `env`),
    `node_modules`, Go `replace`, `vendor/` and the module cache, Cargo's
    registry (at the version `Cargo.lock` records) or a vendored crate, and
    `.terraform/modules`. Source only: nothing is imported or run. An editable
    install, an `npm link`, a Go `replace` to a folder or a Cargo `path`
    dependency resolves to the checkout it points at. When the installed copy cannot be found or read,
    the fallback is a sibling checkout: your manifest declares the dependency,
    and exactly one sibling says it is that project and holds the package. A
    folder that merely contains the package, or two checkouts claiming one
    project, are not followed.
  - **Python**: `pkg.mod.fn()`, names a package re-exports from `__init__.py`,
    inherited methods and constructors, and objects that came from the
    package: constructed or annotated, held in a field (`self.client.send()`,
    `c.inner.run()`), returned by a function or method (`c = make(); c.send()`,
    `k = c.child(); k.run()`, chains), a module-level instance, and `self.m()`
    inherited from a package's base class. A function with no annotation that
    constructs one class in every `return` is typed by it.
  - **Go**: `pkg.Do()`, methods on a value of another module's type wherever it
    is held (parameter, local, package variable, struct field, a declared
    result), the other module's own package variables and fields
    (`pkg.Var.M()`, `x.a.b.M()`), chains through declared results, promoted
    methods, and a method on another module's interface, which goes to every
    type there that implements it. `replace` and `go.work` are honoured.
  - **TypeScript and JavaScript**: named, default, namespace and `require`
    imports, scoped packages and subpaths, barrel files (`export { x } from`,
    `export *`, `export * as`), CommonJS exports, a `main` that points at build
    output with the source under `src/`, `new Client()` then a method, fields
    of package objects, chains of results, inherited methods, `this.m()` in a
    class that extends a package's class, and packages inside a monorepo.
  - **Rust**: `crate::path::f()`, `pub use` re-exports, methods on a struct of
    the crate, on its fields and on what its functions return, workspace
    member crates, and a facade crate's re-exports followed on.
  - **Terraform**: a `module` block whose source leaves the repo. A git source
    means the checkout whose git origin is that host, owner and name; a
    relative source means that folder beside the repo; a registry source is
    followed when `terraform init` has fetched it.
  - **Nothing known to leave the repo is dropped.** `beyond.not_followed`
    counts calls into packages that were not read, `beyond.unresolved` calls
    into a package that was read to a name that is no definition there, at
    every level. A call on a value whose type nothing gives (an untyped
    parameter) is the one thing not counted: X-ray cannot know it leaves.
  - **Switches.** `MEMORY_XRAY_BEYOND=off` keeps the map inside the repo.
    `=names` follows as usual but prints no other package's name, version,
    folder, file or line: only that a sink is reached beyond the repo.
  - **Limits.** Three packages deep. For one map: 24 installed copies of the
    repo's own dependencies and 16 more that only another package needs, 8
    sibling checkouts for the repo's dependencies and 8 deeper, 8 distinct
    sinks a followed call. An installed tree over 4,000 source files or 64 MB
    is not read (a part of it would claim "reaches nothing" about code never
    seen). Before starting each uncached installed package the map checks a
    45-second budget; what does not fit is counted as `deferred` and built by
    the next map. Compiled extensions have no source to read. Dependencies are
    read from manifests at the repo root and one folder down, and from
    `package.json` up to three folders down.
- **Terraform is in the surface map.** A Lambda function Terraform deploys is
  an entry point at its block, starting at the Python or Node handler it names,
  when its code location is written out in the file; a `module` block reaches
  what the directory it sources deploys. A handler listed this way is not also
  listed by its `(event, context)` signature.

### Security

- **A Rust repo cannot bend the map by what it plants in itself.** A crate
  name is another crate of the repo only as Cargo would link it: the package's
  own library, or the folder a `path` dependency points at (directly or through
  the `[workspace.dependencies]` of its own workspace). A stray `Cargo.toml`
  named `std`, or named after a registry dependency, answers for nothing; a
  manifest inside a package's folder counts only when a package that is built
  names it (a `path` dependency, a workspace member), and none claims a file
  outside its own folder; a raw identifier (`r#Command`, `fn r#run`) is the name it spells, and an
  `impl` on `str`, a slice or a tuple is read like any other; a module named like a
  dependency is that crate's only where Rust's own rules say so, and `::name`
  is always the crate. The registry copy is read only
  for a crate `Cargo.lock` records as coming from a registry, never for one the
  manifest takes from `git` or a `path`; the vendor directory is read only when
  `.cargo/config` replaces crates.io with it, found by each folder's manifest at
  the locked version, and once crates.io is replaced by anything the registry
  is not read at all; a relative `CARGO_HOME` is ignored. Glob
  imports that import each other, a `use` list nested thousands deep and two
  facade crates that re-export each other all end, and cost only themselves.
- **A Terraform module source is never shown or stored with credentials.** The
  user part of a URL and every query parameter but a plain `ref` are dropped
  before a source is cached or printed.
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
