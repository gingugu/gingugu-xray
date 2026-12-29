# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses
[Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added

- **The surface map follows a call into the dependency your repo has installed.**
  Most dependencies are never checked out beside the repo; they are installed,
  and the installed copy is what runs. `surface` now reads it, per language,
  from what the installer left on disk, and runs nothing to find it:
  - **Python**: the repo's own virtualenv (`.venv`, `venv` or `env` at its
    root). The distribution is the one whose `METADATA` names the declared
    dependency, and the import name is confirmed from `top_level.txt` or
    `RECORD`.
  - **TypeScript and JavaScript**: `node_modules` beside each of the repo's
    `package.json` files (the root, or a folder such as `ui/`).
  - **Go**: `vendor/` when `modules.txt` lists the module, else the module
    cache (`GOMODCACHE`, `GOPATH/pkg/mod`, `~/go/pkg/mod`) at the version the
    repo's `go.mod` requires; a `replace` is honoured.
  - **Terraform**: the module `terraform init` fetched, by
    `.terraform/modules/modules.json`.
  - **The installed copy comes first**, before any sibling checkout that says
    it is the same project. When the install is a pointer to a local checkout
    (an editable install, `npm link`, a Go `replace` to a path), that checkout
    is followed, because it is the code that runs. A dependency with nothing
    installed still falls back to the one-sibling rule.
  - The answer says what was read: `installed: requests 2.32.3`,
    `vendored: ...`, `editable: <folder>`, `linked: <folder>`, `replaced: <folder>`.
    `MEMORY_XRAY_BEYOND=names` hides all of it, and names no package that is
    only known through another package.
  - Installed code is read as untrusted as any checkout: no symbolic link is
    followed at any depth, files and whole trees are size-capped (a tree past
    4,000 source files or 64 MB is not read at all), and nothing in it is
    imported or run. Up to 24 of the repo's own installed dependencies and 16
    more that only another package needs are read for one map.
  - The first map of a repo builds and caches each package's graph (about 43
    seconds on gingugu, 33 packages; about 1 second afterwards). A map spends
    at most 45 seconds building; what did not fit is counted (`beyond.deferred`)
    and built by the next map.
  - Dependencies are read from manifests at the repo root and one folder down.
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
  - **Terraform**: a `module` block whose source is another checkout (a git
    source, with its `//subdir`, or a relative path) reaches what that module
    deploys there.
  - **Who is followed**: your manifest declares the dependency (`pyproject.toml`,
    `go.mod`, `package.json`; for Terraform the source is the declaration),
    exactly one sibling checkout says it is that project, and it holds the
    package. A folder that merely contains the package, or two checkouts
    claiming one project, are not followed.
  - **What was not followed is counted, at every level**: `beyond.not_followed`
    (calls into packages that were not read) and `beyond.unresolved` (calls into
    a package that was read, to a name that is not a definition there). "No
    sink listed" is never "no sink reached".
  - `MEMORY_XRAY_BEYOND=off` keeps the map inside the repo; `=names` follows
    but keeps each sibling's folder, file and line out of the answer.
  - Limits: at most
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
