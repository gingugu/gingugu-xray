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

- **The surface map follows calls into installed dependencies (2026-12-29, `feature/beyond-installed`, unreleased).**
  `beyond/installed.py` (`Installed.find`, `Copy`, and the follower's `pick`/`parts`/`full`/`graph`) finds what
  the analysed repo has installed, before any sibling checkout: `installed_py.py` (the repo's own virtualenv, by
  `dist-info/METADATA` name, import names from `top_level.txt` or `RECORD`, `Requires-Dist` as its own
  dependencies, an editable install followed into the local checkout `direct_url.json` names),
  `installed_node.py` (`node_modules` beside each `package.json`, nested copy first, a linked folder followed into
  the local checkout), `installed_go.py` (`replace`, then `vendor/modules.txt`, then the module cache with Go's
  case-encoding; the copy is read by a reader that knows its module path), `installed_tf.py`
  (`.terraform/modules/modules.json`, the `Dir` kept inside `.terraform`). `plain_tree.py` builds the symbol graph
  of a directory that is no checkout: no link followed at any depth, `MAX_FILES` 4,000, `MAX_TREE_BYTES` 64 MB,
  `MAX_DIRS` 4,000, cached in the state directory by a fingerprint of the listing (path, size, mtime) and the
  package's name and version; `extract.extract_sources` is the shared build. Caps: `MAX_INSTALLED` 24 direct,
  `MAX_DEEPER` 16, `BUDGET_S` 45 seconds of building a map (`beyond.deferred` counts what was put off).
  `siblings.declared` also reads manifests one folder down (`ui/package.json`). In `names` mode a package known
  only through another package is not named. Measured on gingugu: cold 9.2s -> 42.9s (33 packages read), warm
  0.7s -> 1.0s. Tests: `tests/test_xray_surface_installed.py` (31), `tests/test_xray_plain_tree.py` (10).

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
- `beyond`, not followed and not counted: Go calls on a value no declaration types (a map or slice element, a channel receive, a type switch), on a composite literal or a parenthesised expression, a selector chain that mixes calls and fields past its root (`x.f().g.m()`), a package whose name has nothing to do with its import path and no alias, and a dot import; TS/JS a call on a value the linker cannot place at all (an untyped parameter, a destructured value, a global) and a callee with no name or `this` at its root; Python a call on a value whose type nothing in the file gives (an untyped parameter, an element of a collection); calls past `MAX_OUTS`.
- `beyond`, counted but not followed: an installed package with no sibling checkout; a Python function whose returns construct different things; Go: a value two declarations type differently, a path of names longer than 8, a field or result typed by a third module, an interface with more than 16 implementers, a name two files of one package define (build tags), `vendor/` and the module cache, a `go.mod` more than two folders below the checkout root, and a type conversion `pkg.T(x)` into a module no sibling provides; TS/JS: a namespace import exported again (`import * as t from "./t"; export { t }`), an inline member of `export default { k: () => ... }`, an array or generic field (`items: Inner[]`), a workspace glob deeper than `dir/*`, an `exports` key with more than one `*`, a path longer than 8 segments; Terraform registry sources, a relative source two levels above the repo, `handler = var.handler` in a reusable module; non-Python, non-Node Lambda runtimes (listed as entries with no start).
- `beyond`: a JS/TS dependency counts as declared when any `package.json` within three folders of the repo root declares it (`siblings.nested_packages`): the follower is not told which file a call sits in, so the nearest manifest is not picked.
- Terraform: one-line `module` blocks are not parsed; `?ref=` is not compared with the sibling's working tree; Terragrunt `.hcl` and `.tf.json` are outside the adapter; no infrastructure sinks (IAM, public buckets) exist.
- Installed copies, not covered: a pnpm or yarn-PnP layout (packages are links or archives); a Python distribution without `top_level.txt` or `RECORD`, a `.pth`/namespace-only editable install with no `direct_url.json`, a virtualenv outside the repo root; a compiled extension (`.so`, `.node`, cgo) has no source to read; a Go `go.work`, and a module whose version is in neither the repo's nor the caller's `go.mod`; a Terraform module called from inside another fetched module (nested `modules.json` keys); CommonJS packages whose entry is a conditional `require` (React) resolve few names.
- Rust: reader in progress on `feature/rust-reader`, stacked on this branch, with its own `beyond` reader.
- Follow a spawned process into the repo that provides the command: `subprocess.run(["some-tool", ...])` is an exec sink today and stops there. Wanted (Mr. Boomtastic, 2026-12-29): resolve the command to the sibling checkout that declares it (`[project.scripts]`) and carry on into its entry point, as `surface_beyond` does for packages.

- The parse cache header is keyed on the host's version (`host.version()`); it should key on this package's own version.
- `gingugu-xray --help` prints its program name as `gingugu xray`.
- No branch protection on `main` yet.
- `tests/conftest.py` isolates state only when gingugu is not installed; make it hold with gingugu in the same environment.
- README does not list the command flags (`--json`, `--limit`, `--files`, `links --warm`, `deps --package`).
- The PyPI project page shows the 0.1.0 README until the next release.
