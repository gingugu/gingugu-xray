# Code and Testing Standards

<!-- What belongs here: the conventions this repo holds itself to. Style, file and
function size limits, error handling, how tests are written and run, and what must
pass before a PR. Update when any of them change. -->

## Code

- Python 3.11+, type hints on public functions, `ruff` and `black` clean at line length 100.
- A module stays under 300 lines; split early.
- Only `host.py` may name gingugu.
- **Every language X-ray parses.** A surface covers Python, TypeScript/JavaScript and Go as far as static reading can take each one. No extension gates: test-file rules go through `lang.is_test`. A language a surface cannot serve is named in its output.
- **Gaps are counted, never hidden.** An unresolved call is counted and the answer says its number is a lower bound.
- The checkout, every cache and every hook payload are untrusted input: validate shape before use, never execute, never follow a path out of the repo.
- A hook never raises and never blocks a session on its own failure.
- A change to what a parse or graph contains bumps `extract.EXTRACTOR_VERSION`.

## Testing

- `uv run pytest -n auto`. The suite must pass with no gingugu installed; `tests/conftest.py` points state at a temp directory and keeps real sibling checkouts and a real brain out.
- No change without tests for the changed surface, for each language it covers.
- Measure a linker change on real repositories per language before review, not only on fixtures.
- A test that needs a database, the MCP server, the proxy or a hook entry point belongs in the gingugu repository.

## Before a PR

- `uv run ruff check . && uv run black --check .` and the full suite green.
- `.ai/plans/status.md` updated; the other `.ai/` files where the change touches them; `CHANGELOG.md` for anything a user can see.
- A README change follows `docs/templates/readme-template.md`.
- A change to `host.__all__`, or to anything gingugu imports, comes with the matching gingugu change.
