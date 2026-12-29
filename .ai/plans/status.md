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

- **The surface map follows calls out of the repo, in every language (2026-12-29, `fix/guard-limits-and-package-reach`, unreleased).**
  - **Contract** (`beyond/`): a `Reader` per language (`package`, `declares`, `identity`, `same`, `holds`,
    `locate`, `shown`; optional `direct`, `group`, `also_declared`; `Declaring` answers the first two through
    `dep_scan`). Linkers hand calls out through `Collector.leave(rel, rec, spec, name)` into `Symbols.outs`
    (`(path, caller, spec, name, line)`; `name` may be a member path, `return` meaning "what the thing before it
    returns", or `?` for a target that cannot be named) and write `Symbols.aliases`: what the checkout shows of
    itself (re-exports, inherited members, `<fn>.return`, the class a field or variable holds).
  - **Who is read** (`beyond/installed.py`, then `beyond/siblings.py`): the copy the repo has installed first
    (`installed_py.py` dist-info in the root virtualenv, `installed_node.py` `node_modules`, `installed_go.py`
    `replace` / `vendor/modules.txt` / module cache, `installed_tf.py` `.terraform/modules/modules.json`), read as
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
    (`beyond/typescript.py`, `lang/ts_out.py`, `ts_leave.py`), Terraform (`beyond/terraform.py`,
    `lang/terraform_surface.py`).
  - **Terraform in the surface map**: a Lambda block is a `lambda` entry starting at its Python or Node
    handler, a module block an `iac` entry reaching what its directory deploys; the Terraform parse keeps line
    numbers; `LangResult.deferred` is settled in `extract` once every language has linked.
  - **Hardening** (from two security reviews): Terraform specs are stripped of credentials and of every query
    parameter but `ref` (`terraform_surface.clean`); `names` mode prints no other package's name, version or
    path (`Beyond.far`, `ELSEWHERE`); an inline entry keeps its callback's last line (`Entry.end`) so sinks
    found for its scope later belong to it; module edges, outs and unresolved rows are bounded.
  - `MEMORY_XRAY_BEYOND`: `0`/`off`/`false` off, `names` follows and hides. `EXTRACTOR_VERSION` 27.
  - **Measured on gingugu**: 33 installed packages followed, 41 s with nothing cached and under 1 s after;
    `code_xray` reaches 62 sinks through `gingugu_xray`.
  - **Tests**: `test_xray_surface_beyond.py` (22), `_py_shapes.py`, `_go.py` (15), `_go_shapes.py`, `_ts.py`
    (18), `_ts_shapes.py`, `_ts_packages.py`, `_tf.py` (12), `_hardening.py` (4), `test_xray_surface_tf.py` (6),
    `test_xray_surface_installed.py` (31), `test_xray_plain_tree.py` (10).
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
- `beyond`, not followed and not counted (X-ray cannot know the call leaves): a call on a value whose type nothing gives. Python: an untyped parameter, an element of a collection. Go: a map or slice element, a channel receive, a type switch, a composite literal or parenthesised expression as receiver, a selector chain that mixes calls and fields past its root (`x.f().g.m()`), a package whose name has nothing to do with its import path and no alias, a dot import. TS/JS: an untyped parameter, a destructured value, a global, a callee with no name or `this` at its root. Any language: calls past `MAX_OUTS`.
- `beyond`, counted but not followed: compiled extensions (no source); a package the repo uses without declaring it; an installed tree over the `plain_tree` caps; a Python function whose returns construct different things; a virtualenv outside the repo root, a distribution with neither `top_level.txt` nor `RECORD`, an editable install with no `direct_url.json`; dependencies of dependencies under pnpm, Yarn PnP; a CommonJS entry built from a conditional `require`; Go: a value two declarations type differently, a path of names longer than 8, a field or result typed by a third module, an interface with more than 16 implementers, a name two files of one package define (build tags), a `go.mod` more than two folders below the checkout root; TS/JS: a namespace import exported again, an inline member of `export default { k: () => ... }`, an array or generic field, a workspace glob deeper than `dir/*`, an `exports` key with more than one `*`, a path longer than 8 segments; Terraform: a registry source not yet fetched by `terraform init`, a relative source two levels above the repo, a module called from inside a fetched module, `handler = var.handler` in a reusable module; non-Python, non-Node Lambda runtimes (listed as entries with no start).
- `beyond`: a dependency counts as declared when a manifest at the repo root or one folder down declares it, or a `package.json` up to three folders down (`siblings.declared`, `nested_packages`): the follower is not told which file a call sits in, so the nearest manifest is not picked.
- `beyond`: the 45-second budget is checked before each installed build, not during one, and only installed trees are budgeted (checkouts are not); nothing evicts old installed-package caches from the state directory.
- Terraform surface: a Lambda whose code location or `handler` is not written out in the file gets no entry and is not counted.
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
