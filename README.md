# gingugu-xray

Codebase X-ray for [gingugu](https://github.com/gingugu/gingugu): what a file
reaches, who calls it, and what an edit can break, read straight from a git
checkout. No config files, no index to maintain, nothing stored in your repo.

X-ray is a gingugu add-on. Installing gingugu installs it, and that is how most
people use it: the `code_xray` MCP tool, the `gingugu xray` command and the
editor hooks all come from this package. It also runs on its own.

## What it answers

| Command | Answer |
| --- | --- |
| `brief` | The changed files by rank, and what they reach together |
| `history` | Hotspots, and files that change together without importing each other |
| `blindspots` | Imported source that no test reaches |
| `unused` | Definitions nothing calls: dead, used by tests only, or possibly external |
| `surface` | Entry points (routes, handlers, commands) and the sinks they may reach |
| `routes` | HTTP routes and the clients that call them |
| `tables` | Database tables and the code that reads or writes them |
| `env` | Environment variables: where each is read and where it is set |
| `deps` | Third-party packages: who imports them and how far they reach |
| `docs` | Which documents cite a file |
| `links` | What other checkouts on this machine depend on in this one |
| `variants` | Near-copies of a repository and where they diverge |
| `drift` | How the structure changed across a revision range |
| `score` | How well X-ray's own test predictions held up |

Python is read with the standard `ast` module. TypeScript, JavaScript and Go are
read with tree-sitter. Terraform is read with a small scanner of its own.

Every answer is a static estimate. Calls are followed through callbacks, stored
values and interfaces where the code makes the target knowable, and a result
says so where it is a lower bound.

## Install

With gingugu (recommended):

```bash
pip install gingugu
```

On its own:

```bash
pip install gingugu-xray
gingugu-xray brief --range main..HEAD
gingugu-xray unused --path path/to/checkout
```

## With and without gingugu

| | With gingugu | On its own |
| --- | --- | --- |
| State (caches, ledger) | Beside the memory database | `GINGUGU_XRAY_STATE`, else the platform data directory |
| Scar tissue (memories that name a file) | Yes | No |
| Snapshots on a remote brain | Yes, under namespace grants | No |
| `code_xray` MCP tool and editor hooks | Yes | No |

X-ray never imports gingugu directly. One module, `gingugu_xray/host.py`, asks
gingugu for the things only a brain can answer, and answers for itself when
gingugu is not installed.

## Development

```bash
uv sync
uv run pytest -n auto
uv run ruff check . && uv run black .
```

Tests that need a brain (the snapshot store, scar tissue, the MCP tool, the
proxy) live in the gingugu repository.

## License

See [LICENSE](LICENSE).
