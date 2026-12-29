# Architecture

<!-- What belongs here: how the system is put together and why. The modules and
their responsibilities, the storage model, and the key decisions with the
alternatives that were rejected. Update when a module is added, the storage model
changes, or a decision is made. -->

## Overview

X-ray reads a git checkout (and, for a few maps, the checkouts beside it and the dependencies it has installed) and answers structural questions about it: what a file reaches, who calls it, what an edit can break. It is static analysis only; nothing in the repo being read is imported or run. It is a gingugu add-on that also runs on its own.

The pipeline is: `scan` reads files (declining anything unsafe and naming what it declined), a language adapter in `lang/` parses each file into records, `extract` links the records into an import graph, `symbols` and the per-language linkers add a call graph on top, and the maps and tools answer one question each from those graphs. Hooks reuse the same cached graph to say something useful while an editor session reads and edits.

## Modules

See the module map in `.ai/memory.md`. The layers, bottom up:

1. **Host door** (`host.py`): everything X-ray needs from outside.
2. **Reading** (`scan`, `lang/`, `parse_cache`): files to per-file records. Parsing depends only on a file's bytes and extension, so it is cached by content.
3. **Linking** (`extract`, `resolve`, `symbols*`, per-language linkers): records to an import graph and a call graph.
4. **Maps** (`surface*`, `route_*`, `env_*`, `table_*`, `dep_*`, `docs_*`, `links/`, `history`): one view of the repo each; `links`, `variants`, `docs` and `surface` also read sibling checkouts, and `surface` the dependencies the repo has installed (its virtualenv, `node_modules`, Go's module cache, Cargo's registry, `.terraform/modules`).
5. **Answers** (`*_tool`, `brief`, `drift`, `summary`): what a command or a `code_xray` action returns.
6. **Hooks** (`*_hook`, `tool_xray`): the same answers, cut down to a line or two for an editor session.

## Key Decisions

- **Reach beyond the repo reads what is installed first, then a sibling checkout.** The first version read only sibling checkouts and never installed packages, on the grounds that a checkout is source one can see and edit. That was the wrong ground: the installed copy is the code that runs, most dependencies are never checked out, and a sibling folder that merely says it is `requests` could then be read in place of the real one. So for a dependency the caller declares, `beyond/installed.py` reads what the analysed repo itself has installed (its own virtualenv, `node_modules`, `vendor/` or Go's module cache, Cargo's registry or a vendored crate, `.terraform/modules`), found from what the installer left on disk; no tool of the repo is run and nothing is imported. An install that is a pointer to a local checkout (editable, `npm link`, a Go `replace` to a path, a Cargo `path` dependency) is followed into that checkout. Only a dependency with nothing installed falls back to `beyond/siblings.py`: declared by the caller, named by the sibling's own manifest, holding the package, and the only such sibling (two candidates are not followed at all). One `Reader` per language (`beyond/`) answers the language-specific questions; `surface_beyond` knows none. Installed trees are read by `plain_tree`, which follows no link and refuses a tree it cannot read whole. Three packages deep, capped per kind, direct and deeper dependencies apart (8 + 8 checkouts, 24 direct installed copies, 16 deeper), 45 seconds of building a map, with a cycle guard; every call not followed is counted. `MEMORY_XRAY_BEYOND` turns it off, or (`names`) keeps every other package's name, version and paths out of the answer.
- **A Terraform module source names a repo by its git origin, never by a folder's name.** Terraform has no manifest that names a project, so the source is the declaration: a git source means the one sibling whose origin is that host, owner and name, a relative source that folder beside the caller, and a registry source only what `terraform init` fetched. A source is stripped of credentials and of every query parameter but `ref` before it is stored or shown, since it is printed to an agent.
- **Terraform's surface entries are settled after every language has linked.** A Lambda's handler is a definition in another language's graph, so the Terraform adapter hands its deploys over (`LangResult.deferred`) and `terraform_surface.settle` resolves them in `extract`.

- **One-way dependency on gingugu.** Only `host.py` imports gingugu; a test (`tests/test_host_fence.py`) fails if any other module does. The name still appears as text in `cli.py` (the program name) and `parse_cache.py` (a cache header key). Rejected: importing gingugu modules where convenient, which is what made X-ray impossible to ship separately.
- **Fail closed at the door.** Only "gingugu is not installed" (`ModuleNotFoundError` naming `gingugu`) means standalone. A gingugu that is installed but cannot supply `xray_host` raises, so grants are never skipped by accident.
- **X-ray keeps using the gingugu database.** Snapshots stay in gingugu's memory database and the tables stay gingugu's. Rejected: a store of its own, which would have dropped remote snapshots and namespace grants.
- **Standalone state is always a folder of X-ray's own** (`xray-state`) under an absolute path, because hooks sweep `xray-*` entries in the state directory.
- **Path-based resolution, no execution.** Imports resolve from where files sit and from manifests (`go.mod`, `tsconfig`, `package.json`, `Cargo.toml`). The checkout is untrusted: symlinks out of the repo and oversized files (2 MB a file, 256 MB in all) are declined, and git runs in an environment (`safe_git.py`) where the commands a checkout's own config can name are off: `core.fsmonitor`; hooks (`core.hooksPath=/dev/null`, and `hook.<name>.enabled=false` for each config-defined hook); clean, smudge and process filters set in the checkout's config, set back to the user's own or to nothing; lazy fetch and every transport (`GIT_NO_LAZY_FETCH`, `GIT_ALLOW_PROTOCOL=none`); submodule recursion in `status` and `diff`; external diff and textconv drivers in `diff`, `show` and `log`. Overrides travel as `GIT_CONFIG_KEY_n`/`VALUE_n`, since `-c` cannot express a key with `=` in it. A filter from the user's own config (git LFS) still runs, unless the checkout sets `lfs.extension.*`. If the config cannot be listed, the call fails instead of running unguarded. A checkout whose config points its working tree elsewhere (`core.worktree`) is refused, a bare-layout folder included; a submodule's own setting passes.
- **Unresolved calls are counted, never hidden.** Where a language defeats static reading, the answer says the number is a lower bound.
- **Tests that need a brain live in gingugu.** This repo's suite must pass with no gingugu installed.
