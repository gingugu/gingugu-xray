# Code and Testing Standards

<!-- What belongs here: the conventions this repo holds itself to. Style, file and
function size limits, error handling, how tests are written and run, and what must
pass before a PR. Update when any of them change. -->

## Code

- Python 3.11+, type hints on public functions, `ruff` and `black` clean at line length 100.
- A module stays under 300 lines; split early.
- Only `host.py` may import gingugu.
- **Every language X-ray parses.** A surface covers Python, TypeScript/JavaScript, Go, Rust and Terraform as far as static reading can take each one. No extension gates: test-file rules go through `lang.is_test`, test-name ranking through `hook_common._is_test_name`, and `links` has its own `links.model.is_test`. A language a surface cannot serve is named in its output.
- **Gaps are counted, never hidden.** An unresolved call is counted and the answer says its number is a lower bound.
- The checkout, every cache and every hook payload are untrusted input: validate shape before use, never execute, and never follow a path out of what is being read: a link out of the repo, out of a sibling checkout or out of an installed package is refused. Reading a dependency is `beyond/`'s job alone, and only the copy the repo has installed or a sibling checkout that is that project.
- A hook never breaks a session on its own failure: each catches the failures it expects (`XrayError`, `ValueError`, `OSError`) and gingugu's hook entry points catch the rest.
- A change to what a parse or graph contains bumps `extract.EXTRACTOR_VERSION`.

## Testing

- `uv run pytest -n auto`. The suite must pass with no gingugu installed; `tests/conftest.py` points state at a temp directory (`GINGUGU_XRAY_STATE`), switches scar tissue off and keeps real sibling checkouts out. `GINGUGU_XRAY_STATE` only applies when gingugu is not installed, which is how CI runs; with gingugu installed in the same environment the host's state directory is used instead.
- **macOS runs locally, before every push:** `uv run --python 3.13 pytest -n auto` on an Apple Silicon Mac, green, and the PR body says so. CI runs Linux (3.11-3.13) and Windows (3.11); it has no macOS cell while GitHub is short of arm64 macOS runners (actions/runner-images#15291). The cell goes back into `ci.yml` when that issue is closed as resolved, and this bullet goes with it.
- No change without tests for the changed surface, for each language it covers.
- Measure a linker change on real repositories per language before review, not only on fixtures.
- A test that needs a database, the MCP server, the proxy or a hook entry point belongs in the gingugu repository.

## Before a PR

- `uv run ruff check . && uv run black --check .` and the full suite green.
- `.ai/plans/status.md` updated; the other `.ai/` files where the change touches them; `CHANGELOG.md` for anything a user can see.
- A README change follows `docs/templates/readme-template.md`.
- A change to `host.__all__`, or to anything gingugu imports, comes with the matching gingugu change.
