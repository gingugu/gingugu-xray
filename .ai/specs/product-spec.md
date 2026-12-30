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
| `surface` | Entry points (routes, handlers, commands, Lambdas and modules Terraform deploys) and the sinks they may reach, including sinks inside the repo's dependencies: the copy it has installed, else the one sibling checkout that is that project (Python, Go, Rust, TS/JS, Terraform module sources; up to 3 deep). Calls it could not follow are counted |
| `routes` | HTTP routes and the clients that call them |
| `tables` | Database tables and the code that uses, defines or drops them |
| `env` | Environment variables: where each is read and where it is set |
| `deps` | Third-party packages: who imports them and where each is declared |
| `docs` | Which documents cite a file |
| `links` | What other checkouts on this machine depend on in this one |
| `variants` | Near-copies of a repository and where they diverge |
| `drift` | How the structure changed across a revision range |
| `score` | How X-ray's test predictions fared against the tests that failed |

Python is read with `ast`, TypeScript, JavaScript, Go and Rust with tree-sitter, Terraform with a scanner of its own. `score` reads pytest, vitest, jest, `go test`, `gotestsum`, `cargo test`, `cargo nextest run` and `npm`/`pnpm`/`yarn`/`bun test` runs.

With gingugu the same answers, except `score`, are `code_xray` actions. `code_xray` adds `blast`, `overview` and `importers`, answered from a stored snapshot, `callers`, computed from the disk, and `refresh` and `ingest`, which write a snapshot. The editor hooks run only under gingugu: the map on read, a denial of a blind edit to a file other files import, the note after an edit, shell-write detection, and a denial that asks a board handoff to name its range.

## Shipped

- 0.1.0 (2026-12-27): everything above, as its own package.

## Blocked or Descoped

- **Standalone has no scar tissue, no snapshots, no MCP tool and no hooks.** Each needs a brain; install gingugu for them. `score` is empty standalone too, since only the hooks record predictions and test runs.
- **Installed packages are read only by `surface`, and only as source.** A call that lands in a dependency is followed into the copy the repo has installed (virtualenv, `node_modules`, Go cache or `vendor/`, Cargo's registry or a vendored crate, `.terraform/modules`), else into the one sibling checkout that is that project; a compiled extension has no source to read, and a call that cannot be followed is counted. `links`, `variants` and `docs` read sibling checkouts; no other map reads a dependency's code.
