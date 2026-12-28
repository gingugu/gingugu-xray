# Product Spec

<!-- What belongs here: what the product does and the status of each feature.
Update when a feature ships, gets blocked, or is descoped. -->

## Features

| Command | Answer |
|---|---|
| `brief` | The changed files by rank, and what they reach together |
| `history` | Hotspots, and files that change together without importing each other |
| `blindspots` | Imported source that no test reaches |
| `unused` | Definitions nothing calls: dead, tests only, or possibly external |
| `surface` | Entry points and the sinks they may reach |
| `routes` | HTTP routes and the clients that call them |
| `tables` | Database tables and the code that uses, defines or drops them |
| `env` | Environment variables: where each is read and where it is set |
| `deps` | Third-party packages: who imports them and where each is declared |
| `docs` | Which documents cite a file |
| `links` | What other checkouts on this machine depend on in this one |
| `variants` | Near-copies of a repository and where they diverge |
| `drift` | How the structure changed across a revision range |
| `score` | How X-ray's test predictions fared against the tests that failed |

Python is read with `ast`, TypeScript, JavaScript and Go with tree-sitter, Terraform with a scanner of its own. `score` reads pytest, vitest, jest and `go test` runs.

With gingugu the same answers are `code_xray` actions, alongside `blast`, `overview`, `importers`, `callers`, `refresh` and `ingest`, which answer from a stored snapshot. The editor hooks (map on read, warning before a blind edit, note after an edit, shell-write detection) run only under gingugu.

## Shipped

- 0.1.0 (2026-12-27): everything above, as its own package.

## Blocked or Descoped

- **Standalone has no scar tissue, no snapshots, no MCP tool and no hooks.** Each needs a brain; install gingugu for them.
- **Installed packages are not read into.** A call that lands in a dependency is an external call, so reach stops there.
