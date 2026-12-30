# 🩻 gingugu-xray

<div align="center">

[![Python](https://img.shields.io/badge/Python-3.11+-3776AB.svg?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)
[![PyPI](https://img.shields.io/pypi/v/gingugu-xray.svg?style=for-the-badge&logo=pypi&logoColor=white)](https://pypi.org/project/gingugu-xray/)
[![tree-sitter](https://img.shields.io/badge/tree--sitter-0.26-6E9F18.svg?style=for-the-badge)](https://tree-sitter.github.io/tree-sitter/)
[![Code style: black](https://img.shields.io/badge/code%20style-black-000000.svg?style=for-the-badge)](https://github.com/psf/black)

*Codebase X-ray for gingugu: what a file reaches, who calls it, and what an edit can break* 🛠️

</div>

## Overview 🎯

`gingugu-xray` reads a git checkout and answers the questions you ask before
changing code: what does this file reach, who calls it, which tests cover it,
what else breaks if it moves. It works straight from the source and the git
log. No config files, no index to maintain, nothing written into your repo.

X-ray is an add-on for [gingugu](https://github.com/gingugu/gingugu), the brain
your coding agents share. It is the part that understands the code. Installing
gingugu installs this package, and that is how most people use it: the
`code_xray` MCP tool, the `gingugu xray` command and the editor hooks are all
implemented here, and gingugu wires them in. It also runs on its own as the
`gingugu-xray` command.

Every answer is a static estimate. Calls are followed through callbacks, stored
values and interfaces where the code makes the target knowable, and a result
says so where it is a lower bound.

## Features ✨

- **Brief**: the changed files by rank, and what they reach together
- **History**: hotspots, and files that change together without importing each other
- **Blind spots**: imported source that no test reaches
- **Unused**: definitions nothing calls, labelled dead, tests only, or possibly external
- **Surface**: entry points (routes, handlers, commands, the Lambdas and modules Terraform deploys) and the sinks they may reach, including sinks inside the dependencies your repo has installed or checked out beside it (Python, Go, Rust, TypeScript and JavaScript, Terraform modules)
- **Routes**: HTTP routes and the clients that call them
- **Tables**: database tables and the code that reads, writes, defines or drops them
- **Env**: environment variables, where each is read and where it is set
- **Deps**: third-party packages, who imports them and how far they reach
- **Docs**: which documents cite a file
- **Links**: what other checkouts on this machine depend on in this one
- **Variants**: near-copies of a repository and where they diverge
- **Drift**: how the structure changed across a revision range
- **Score**: how well X-ray's own test predictions held up

## Architecture 🏗️

```mermaid
graph LR
    subgraph gingugu-xray
        A[Git checkout] -->|scan| B[Language readers]
        B -->|facts| C[Import and call graph]
        C -->|query| D[Maps and tools]
        D -->|answers| E[CLI and hooks]
        C -->|cache| F[State directory]
    end
    E -->|asks| G[host.py]
    G -->|if installed| H[gingugu]

    style A fill:#FF9900,stroke:#fff,stroke-width:2px
    style B fill:#FF9900,stroke:#fff,stroke-width:2px
    style C fill:#FF9900,stroke:#fff,stroke-width:2px
    style D fill:#527FFF,stroke:#fff,stroke-width:2px
    style E fill:#527FFF,stroke:#fff,stroke-width:2px
    style F fill:#527FFF,stroke:#fff,stroke-width:2px
    style G fill:#6E9F18,stroke:#fff,stroke-width:2px
    style H fill:#6E9F18,stroke:#fff,stroke-width:2px
```

### Components

| Component | Description |
|-----------|-------------|
| 🔄 Language readers | Python through the standard `ast` module; TypeScript, JavaScript, Go and Rust through tree-sitter; Terraform through a small scanner of its own |
| 🌐 Import and call graph | Files, imports, definitions and calls, ranked by how much leans on each file |
| 📊 Maps and tools | One map per question: routes, tables, env vars, dependencies, docs, surface, links, variants, drift |
| 💾 State directory | Parse cache and graph caches, kept outside your repo, with the prediction ledger beside them |
| 🔐 `host.py` | The one module that talks to gingugu. It asks for what only a brain can answer and answers for itself when gingugu is not installed |

### With and without gingugu

| | With gingugu | On its own |
|---|---|---|
| State (caches, ledger) | Beside the memory database | `GINGUGU_XRAY_STATE`, else the platform data directory |
| Scar tissue (memories that name a file) | Yes | No |
| Snapshots on a remote brain | Yes, under namespace grants | No |
| `code_xray` MCP tool and editor hooks | Yes | No |

## Prerequisites 📋

- Python >= 3.11
- git on your `PATH`
- [uv](https://docs.astral.sh/uv/) for development (optional for use)
- gingugu >= 0.70 for the MCP tool, hooks and snapshots (optional)

## Quick Start 🚦

1. Install with gingugu (recommended):
   ```bash
   pip install gingugu
   gingugu xray brief --range main..HEAD
   ```
2. Or install it on its own:
   ```bash
   pip install gingugu-xray
   ```
3. Ask a question from inside a checkout:
   ```bash
   gingugu-xray brief --range main..HEAD
   gingugu-xray unused --path path/to/checkout
   gingugu-xray --help
   ```

## Project Structure 🗂️

```
.
├── src/
│   └── gingugu_xray/     # The package
│       ├── cli.py        # The gingugu-xray command
│       ├── host.py       # The one door to gingugu
│       ├── scan.py       # Lists and reads a checkout's files
│       ├── safe_git.py   # Runs git so a checkout's config runs no command
│       ├── plain_tree.py # Reads an installed package as a plain directory
│       ├── beyond/       # Following a call into a dependency: one reader per language
│       ├── extract.py    # Builds the import graph
│       ├── symbols*.py   # Definitions, calls and call resolution
│       ├── surface*.py   # Entry points and the sinks they reach
│       ├── *_map.py      # Route, table, env, dependency and docs maps
│       ├── *_tool.py     # One answer per command
│       ├── *_hook.py     # Editor hook notes
│       ├── lang/         # Python, TypeScript, Go, Rust and Terraform readers
│       ├── variants*.py  # Near-copies of a repo and their drift
│       └── links/        # Cross-checkout links
├── tests/                # Tests that need no gingugu
├── .github/
│   ├── workflows/        # CI and the PyPI release
│   └── dependabot.yml    # Keeps the pinned actions current
├── CHANGELOG.md
└── pyproject.toml
```

## Configuration ⚙️

```bash
GINGUGU_XRAY_STATE=/abs/path   # Standalone state root (absolute). Caches go in an xray-state folder inside it, the ledger beside that
MEMORY_XRAY_REPOS=~/code:~/work # Folders searched for sibling checkouts (path-separator list; `;` on Windows)
MEMORY_XRAY_MAP=off            # Turn the read hook off: map, history, surface and per-file notes
MEMORY_XRAY_HISTORY=off        # Silence the history note
MEMORY_XRAY_SURFACE=off        # Silence the surface note
MEMORY_XRAY_BEYOND=off         # Keep the surface map inside the repo: read no installed dependency and no sibling checkout
MEMORY_XRAY_BEYOND=names       # Follow, but print no other package's name, version, folder, file or line
MEMORY_XRAY_TRIPWIRE=off       # Turn the edit hooks off: the stop before a blind edit, the note after, shell-write detection, test-run recording
MEMORY_XRAY_ROUTES=off         # Turn the route map off
MEMORY_XRAY_TABLES=off         # Turn the table map off
MEMORY_XRAY_ENV=off            # Turn the env map off
MEMORY_XRAY_DEPS=off           # Turn the dependency map off
MEMORY_XRAY_DOCS=off           # Turn the docs map off
MEMORY_XRAY_LINKS=off          # Turn cross-checkout links off
MEMORY_XRAY_SCARS=off          # Turn scar tissue off (gingugu only)
MEMORY_XRAY_BOARD=off          # Turn the board brief off (gingugu only)
```

Every switch is on by default; `0`, `off` or `false` turns it off.

## Development 💻

- Install: `uv sync`
- Tests: `uv run pytest -n auto`
- Format and lint: `uv run ruff check . && uv run black .` (line length 100)
- Modules stay under 300 lines; split early
- Only `host.py` may import gingugu. A test enforces it
- Tests that need a brain (the snapshot store, scar tissue, the MCP tool, the
  proxy) live in the gingugu repository

## Monitoring & Logging 📊

- `gingugu-xray score` reads the local prediction ledger: of the test files that
  failed after an edit, how many X-ray had predicted
- Every answer names what it could not see, and says where a number is a lower bound
- Exit codes: `0` ok, `1` on a git or X-ray failure, `2` on bad usage
- No telemetry. On its own, nothing leaves your machine
- `score` has data only under gingugu, whose hooks record the predictions and test runs

## Security 🔒

- Read-only on your checkout: X-ray never writes into the repo it reads
- Its git calls do not run the filters, hooks, fetch helpers or diff drivers a checkout's own `.git/config` names; filters from your own git config (git LFS) still run. A filter set only in the checkout's config is skipped, so such a file can show as modified. A checkout whose config points its working tree at another directory is refused
- `surface` also reads your repo's installed dependencies (its own virtualenv, `node_modules`, `vendor/` or Go's module cache, Cargo's registry or a vendored crate, `.terraform/modules`) as source files: nothing in them is imported or run, inside a package no symbolic link is followed (a linked package folder, such as `npm link`, is read only when it is a checkout beside your repo), and no tool of your repo (`pip`, `npm`, `go`, `cargo`, `terraform`) is run to find them
- For a dependency that is not installed, `surface` reads a sibling checkout that is that project, as untrusted as any other checkout. The answer names what was read (package, file, line): `MEMORY_XRAY_BEYOND=names` keeps every other package's name and path out of it, and `=off` reads none of it
- A Terraform module source is never stored or shown with credentials
- No network calls of its own and no accounts. With gingugu pointed at a remote brain, snapshots and scar lookups (a namespace and a file's basename) go to that brain
- State lives outside the repo, and every cache is treated as untrusted input
  when read back
- With gingugu, snapshots on a remote brain follow namespace grants, and a
  gingugu that cannot answer for the host fails closed

## Infrastructure Modules 🏗️

The package has no infrastructure to deploy. Its parts:

- **`lang/`**: one reader per language (Python, TypeScript and JavaScript, Go, Rust, Terraform)
- **`links/`** and **`variants`**: what sibling checkouts depend on, and how near-copies diverge
- **Maps**: routes, tables, env vars, dependencies and docs, each with a hook and a tool
- **Surface and symbols**: entry points, call resolution and reach

## Troubleshooting 🔍

### Common Issues
1. **A map says it is off**
   - A `MEMORY_XRAY_*` switch is set to `off` in your environment
   - Unset it, or set it to `on`

2. **The first `surface` on a repo is slow, or says packages were deferred**
   - It is reading your installed dependencies' source once; their graphs are cached, so the next map is fast
   - A map spends a bounded time on that and builds the rest next time: ask again
   - `MEMORY_XRAY_BEYOND=off` keeps the map inside the repo

3. **`links`, `variants` or `surface` finds no other checkouts**
   - X-ray only searches a few common folders under your home directory
   - List the folders that hold your checkouts in `MEMORY_XRAY_REPOS`

4. **No scar tissue, snapshots or `code_xray` tool**
   - Those need a brain
   - Install gingugu; it brings this package with it

### Debug Mode
Run the command with `--help` to see its options, and check the exit code: `1`
prints the git or X-ray failure it hit, `2` prints the usage error. To start
from a clean slate, point `GINGUGU_XRAY_STATE` at an empty absolute path.

---

<div align="center">

**[ [Back to Top](#-gingugu-xray) ]**

</div>
