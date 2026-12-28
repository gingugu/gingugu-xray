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

- **Knowledge base filled in (2026-12-27).** The `.ai/` files describe the package as it stands at 0.1.0.
- **README on the project template (2026-12-27, #1, #2).** `README.md` follows `docs/templates/readme-template.md`; `CLAUDE.md` says every README does.
- **0.1.0 released (2026-12-27).** X-ray stands as its own package: import name `gingugu_xray`, command `gingugu-xray`, CI on Linux, macOS and Windows, trusted-publishing release workflow.

## Backlog

- The parse cache header is keyed on the host's version (`host.version()`); it should key on this package's own version.
- `gingugu-xray --help` prints its program name as `gingugu xray`.
- No branch protection on `main` yet.
- Security check: `git status` (`bash_state.py`) and `git diff HEAD` (`brief.py`) run in an untrusted checkout with clean and smudge filters left on; confirm whether a repo-configured filter can run, and switch it off if so.
- `tests/conftest.py` isolates state only when gingugu is not installed; make it hold with gingugu in the same environment.
- README does not list the command flags (`--json`, `--limit`, `--files`, `links --warm`, `deps --package`).
- The PyPI project page shows the 0.1.0 README until the next release.
