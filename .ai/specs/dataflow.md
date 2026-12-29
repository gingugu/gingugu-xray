# Data Flow

<!-- What belongs here: how data moves through the system, from where it enters to
where it is stored and read back. Update when that path changes. -->

## Inputs

- A git checkout on the caller's disk: tracked files, the working tree, and `git log`. A past commit is read straight from git objects; nothing is checked out.
- Manifests and lockfiles (`pyproject.toml`, `package.json`, `tsconfig.json`, `go.mod`, `uv.lock`, `go.sum` and the like).
- The analysed repo's installed dependencies, for `surface`: its own virtualenv, `node_modules`, `vendor/` or Go's module cache, `.terraform/modules`. Read as data; nothing is run or imported.
- Sibling checkouts, for `links`, `variants`, `docs` and `surface`, found under `MEMORY_XRAY_REPOS` or a few common folders under the home directory.
- Hook payloads from an editor session (the tool call being made and its session id).
- With gingugu: memories that name a file (scar tissue) and board posts that name a range, both through `host`.

## Processing

1. `scan` lists and reads files, refusing what is unsafe and recording what it refused.
2. The adapter for each file's language parses it into JSON-safe records; `parse_cache` reuses records for bytes it has seen.
3. `extract` resolves imports into edges and marks tests and entry points; `rank` scores what the code leans on.
4. `symbols` and the language linkers resolve calls into a call graph, following callbacks, stored values, typed chains and interface dispatch where the target is knowable.
5. For `surface`, calls that leave the repo (`Symbols.outs`, written by every linker) are followed: the language's `beyond` reader says which package a call names and whether the checkout declares it, `beyond/installed.py` finds the copy the repo has installed (else `beyond/siblings.py` picks the one sibling checkout that is that project), its symbol graph is built (through the same guarded git and caches for a checkout, by `plain_tree` for an installed directory), and the sinks reached there (and through the packages it calls, three deep) are merged in as sinks of the call site before the map is built.
6. A map or tool reads those graphs and answers one question. `summary` can cut any answer down to its totals and headline (gingugu's `summary=True`; the command has no such option).

## Storage and Retrieval

- Caches go to the state directory (see the data model in `.ai/memory.md`), keyed by content, HEAD or size and mtime, and are validated on every read.
- With gingugu, `extract.fingerprint` identifies a checkout's state and `store` ingests the extracted graph as a snapshot in the brain's database. `blast`, `overview` and `importers` are answered from the snapshot whose fingerprint matches; every other answer is computed from the disk each time. A payload is validated as data before anything is written, and reads and writes go through the namespace grants.
- The ledger (`xray-ledger.jsonl`) records test predictions and test failures locally, with hashed session and repo ids. It never reaches a brain.
