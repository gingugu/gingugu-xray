# ruff: noqa: E501 - Rust sources are kept one line to a file where that reads best
"""The surface map reads a Rust crate where Cargo put it.

Most crates are never checked out beside the repo: Cargo fetches them into its
registry, or the repo vendors them. The follow reads that source, at the version
the repo's ``Cargo.lock`` records, and runs nothing.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from gingugu_xray import surface_tool
from gingugu_xray.beyond import installed_rust

REGISTRY = "registry+https://github.com/rust-lang/crates.io-index"

MAIN = "fn main() { handle(); }\n\nfn handle() { helper_lib::runner::go(); }\n"
LIB = "pub mod runner;\n"
RUNNER = 'use std::process::Command;\n\npub fn go() {\n    Command::new("true");\n}\n'


def _cargo(name: str, *deps: str, version: str = "0.1.0") -> str:
    lines = "".join(d + "\n" for d in deps)
    return f'[package]\nname = "{name}"\nversion = "{version}"\n\n[dependencies]\n{lines}'


def _lock(*packages: tuple[str, str]) -> str:
    return "version = 3\n" + "".join(
        f'\n[[package]]\nname = "{name}"\nversion = "{version}"\n'
        + ("" if name == "app" else f'source = "{REGISTRY}"\n')
        for name, version in packages
    )


def _write(folder: Path, files: dict[str, str]) -> Path:
    for rel, text in files.items():
        path = folder / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    return folder


def _repo(folder: Path, files: dict[str, str]) -> Path:
    _write(folder, files)
    git = ["git", "-c", "user.email=t@t", "-c", "user.name=t"]
    for args in (["init", "-q"], ["add", "-A"], ["commit", "-q", "-m", "init"]):
        subprocess.run([*git, *args], cwd=folder, check=True, capture_output=True)
    return folder


@pytest.fixture
def home(tmp_path: Path, monkeypatch) -> Path:
    """A CARGO_HOME of the test's own, and a search root for sibling checkouts."""
    monkeypatch.setenv("MEMORY_XRAY_REPOS", str(tmp_path / "checkouts"))
    monkeypatch.setenv("CARGO_HOME", str(tmp_path / "cargo"))
    return tmp_path


def _app(home: Path, *locked: tuple[str, str], dep: str = 'helper-lib = "1"', **more: str) -> Path:
    files = {"src/main.rs": MAIN, "Cargo.toml": _cargo("app", dep), **more}
    if locked:
        files["Cargo.lock"] = _lock(("app", "0.1.0"), *locked)
    taken = len(list((home / "checkouts").glob("app*"))) if (home / "checkouts").is_dir() else 0
    # a second app of one test gets a folder of its own: nothing is deleted between cases
    return _repo(home / "checkouts" / ("app" if not taken else f"app{taken + 1}"), files)


def _crate(home: Path, name: str, version: str, said: str | None = None) -> Path:
    folder = home / "cargo" / "registry" / "src" / "index.crates.io-6f17d22bba15001f"
    files = {"Cargo.toml": _cargo(said or name, version=version), "src/lib.rs": LIB}
    return _write(folder / f"{name}-{version}", {**files, "src/runner.rs": RUNNER})


def _exec(out: dict) -> dict | None:
    [entry] = [e for e in out["entries"] if e["kind"] == "main"]
    found = [r for r in entry["reach"] if r["category"] == "exec"]
    return found[0] if found else None


def test_a_crate_in_cargos_registry_is_followed_at_the_locked_version(home: Path):
    _crate(home, "helper-lib", "1.4.2")
    _crate(home, "helper-lib", "9.9.9")  # another version on disk, not the one locked
    out = surface_tool.answer(str(_app(home, ("helper-lib", "1.4.2"))))
    label = "installed: helper-lib 1.4.2"
    assert out["beyond"]["followed"] == {"helper_lib": label}
    note = _exec(out)["beyond"]
    assert (note["repo"], note["path"], note["line"]) == (label, "src/runner.rs", 4)


def test_without_a_lock_or_with_two_versions_locked_the_crate_is_not_followed(home: Path):
    _crate(home, "helper-lib", "1.4.2")
    out = surface_tool.answer(str(_app(home)))
    assert out["beyond"]["followed"] == {} and out["beyond"]["not_followed"] == {"helper_lib": 1}


def test_two_locked_versions_are_followed_as_neither(home: Path):
    _crate(home, "helper-lib", "1.4.2")
    _crate(home, "helper-lib", "2.0.0")
    out = surface_tool.answer(str(_app(home, ("helper-lib", "1.4.2"), ("helper-lib", "2.0.0"))))
    assert out["beyond"]["followed"] == {}


def test_a_registry_folder_must_be_the_crate_its_name_says(home: Path):
    _crate(home, "helper-lib", "1.4.2", said="something-else")
    out = surface_tool.answer(str(_app(home, ("helper-lib", "1.4.2"))))
    assert out["beyond"]["followed"] == {}


USED = '[source.crates-io]\nreplace-with = "vendored-sources"\n\n[source.vendored-sources]\ndirectory = "vendor"\n'
VENDORED = {
    ".cargo/config.toml": USED,
    "vendor/helper-lib/Cargo.toml": _cargo("helper-lib", version="1.4.2"),
    "vendor/helper-lib/src/lib.rs": LIB,
    "vendor/helper-lib/src/runner.rs": RUNNER,
}


def test_a_vendored_crate_the_repo_does_not_track_wins_over_the_registry(home: Path):
    _crate(home, "helper-lib", "1.4.2")
    app = _app(home, ("helper-lib", "1.4.2"), **{".gitignore": "vendor/\n"})
    out = surface_tool.answer(str(_write(app, VENDORED)))
    assert out["beyond"]["followed"] == {"helper_lib": "vendored: helper-lib 1.4.2"}
    assert _exec(out)["beyond"]["path"] == "src/runner.rs"


def test_a_vendored_crate_the_repo_tracks_is_read_as_the_vendored_copy(home: Path):
    out = surface_tool.answer(str(_app(home, ("helper-lib", "1.4.2"), **VENDORED)))
    assert out["beyond"]["followed"] == {"helper_lib": "vendored: helper-lib 1.4.2"}


def test_once_a_vendor_directory_is_in_use_the_registry_is_not_read(home: Path):
    """Cargo builds from the directory source alone: a crate missing from it, at another
    version or with no library there, is not the registry's copy either."""
    _crate(home, "helper-lib", "1.4.2")
    old = {**VENDORED, "vendor/helper-lib/Cargo.toml": _cargo("helper-lib", version="1.0.0")}
    bare = {k: v for k, v in VENDORED.items() if not k.endswith(".rs")}
    for n, files in enumerate((old, bare, {".cargo/config.toml": USED})):
        app = _app(home, ("helper-lib", "1.4.2"), **files)
        assert surface_tool.answer(str(app))["beyond"]["followed"] == {}, n


def test_a_vendored_crate_is_found_by_its_manifest_not_its_folder_name(home: Path):
    _crate(home, "helper-lib", "1.4.2")
    moved = {k.replace("vendor/helper-lib", "vendor/zz"): v for k, v in VENDORED.items()}
    out = surface_tool.answer(str(_app(home, ("helper-lib", "1.4.2"), **moved)))
    assert out["beyond"]["followed"] == {"helper_lib": "vendored: helper-lib 1.4.2"}


def test_only_the_source_cargo_takes_crates_io_from_is_the_vendor_directory(home: Path):
    _crate(home, "helper-lib", "1.4.2")
    decoy = '[source.unused]\ngit = "https://example.invalid/x"\nreplace-with = "v"\n\n[source.v]\ndirectory = "vendor"\n'
    out = surface_tool.answer(
        str(_app(home, ("helper-lib", "1.4.2"), **{**VENDORED, ".cargo/config.toml": decoy}))
    )
    assert out["beyond"]["followed"] == {"helper_lib": "installed: helper-lib 1.4.2"}
    # crates.io replaced by a source that is no directory read here, or a config too large
    # to read: what Cargo builds is not the registry copy, so nothing is followed
    other = (
        '[source.crates-io]\nreplace-with = "mirror"\n\n[source.mirror]\nlocal-registry = "reg"\n'
    )
    for config in (other, USED + "#" * 300_000):
        app = _app(home, ("helper-lib", "1.4.2"), **{**VENDORED, ".cargo/config.toml": config})
        assert surface_tool.answer(str(app))["beyond"]["followed"] == {}


def test_cargo_config_without_the_extension_is_the_one_cargo_reads(home: Path):
    _crate(home, "helper-lib", "1.4.2")
    files = {**VENDORED, ".cargo/config": "", ".cargo/config.toml": USED}
    out = surface_tool.answer(str(_app(home, ("helper-lib", "1.4.2"), **files)))
    assert out["beyond"]["followed"] == {"helper_lib": "installed: helper-lib 1.4.2"}


def test_a_library_path_that_climbs_is_followed_where_it_lands_or_not_at_all(home: Path):
    folder = _crate(home, "helper-lib", "1.4.2")
    (folder / "Cargo.toml").write_text(
        _cargo("helper-lib", version="1.4.2") + '\n[lib]\npath = "../other/lib.rs"\n'
    )
    out = surface_tool.answer(str(_app(home, ("helper-lib", "1.4.2"))))
    assert out["beyond"]["followed"] == {}


@pytest.mark.parametrize(
    "dep",
    [
        'helper-lib = { git = "https://example.invalid/fork" }',
        'helper-lib = { version = "1", path = "../not a checkout" }',
        'helper-lib = { version = "1", git = "https://example.invalid/fork" }',
    ],
)
def test_the_registry_never_answers_for_a_git_or_path_dependency(home: Path, dep: str):
    _crate(home, "helper-lib", "1.4.2")
    out = surface_tool.answer(str(_app(home, ("helper-lib", "1.4.2"), dep=dep)))
    assert out["beyond"]["followed"] == {}
    assert out["beyond"]["not_followed"] == {"helper_lib": 1}


def test_a_vendor_folder_cargo_is_not_told_to_use_is_not_read(home: Path):
    _crate(home, "helper-lib", "1.4.2")
    unused = {k: v for k, v in VENDORED.items() if not k.startswith(".cargo")}
    out = surface_tool.answer(str(_app(home, ("helper-lib", "1.4.2"), **unused)))
    assert out["beyond"]["followed"] == {"helper_lib": "installed: helper-lib 1.4.2"}


def test_a_crate_the_lock_has_from_two_places_is_not_the_registry_copy(home: Path):
    _crate(home, "helper-lib", "1.4.2")
    app = _app(home, ("helper-lib", "1.4.2"))
    row = '\n[[package]]\nname = "helper_lib"\nversion = "1.4.2"\nsource = "git+https://example.invalid/f#abc"\n'
    (app / "Cargo.lock").write_text((app / "Cargo.lock").read_text() + row)
    assert surface_tool.answer(str(app))["beyond"]["followed"] == {}


def test_a_lock_row_from_git_is_not_looked_for_in_the_registry(home: Path):
    _crate(home, "helper-lib", "1.4.2")
    app = _app(home, ("helper-lib", "1.4.2"))
    lock = (
        (app / "Cargo.lock").read_text().replace(REGISTRY, "git+https://example.invalid/fork#abc")
    )
    (app / "Cargo.lock").write_text(lock)
    assert surface_tool.answer(str(app))["beyond"]["followed"] == {}


def test_a_relative_cargo_home_is_not_believed(home: Path, monkeypatch):
    monkeypatch.setenv("CARGO_HOME", "cargo")
    assert installed_rust.cargo_home() == Path.home() / ".cargo"


def test_a_path_dependency_is_the_sibling_checkout_it_points_at(home: Path):
    lib = {"Cargo.toml": _cargo("helper-lib"), "src/lib.rs": LIB, "src/runner.rs": RUNNER}
    _repo(home / "checkouts" / "helper-src", lib)
    out = surface_tool.answer(str(_app(home, dep='helper-lib = { path = "../helper-src" }')))
    assert out["beyond"]["followed"] == {"helper_lib": "path: helper-src"}
    assert _exec(out)["beyond"]["path"] == "src/runner.rs"


def test_a_path_dependency_outside_the_checkouts_is_not_read(home: Path):
    lib = {"Cargo.toml": _cargo("helper-lib"), "src/lib.rs": LIB, "src/runner.rs": RUNNER}
    _write(home / "elsewhere" / "private", {**lib, ".git/HEAD": "x"})
    out = surface_tool.answer(
        str(_app(home, dep='helper-lib = { path = "../../elsewhere/private" }'))
    )
    assert out["beyond"]["followed"] == {} and "private" not in str(out["beyond"])


def test_a_linked_registry_folder_is_refused(home: Path, tmp_path: Path):
    real = _write(
        tmp_path / "real",
        {
            "Cargo.toml": _cargo("helper-lib", version="1.4.2"),
            "src/lib.rs": LIB,
            "src/runner.rs": RUNNER,
        },
    )
    index = home / "cargo" / "registry" / "src" / "index.crates.io-6f17d22bba15001f"
    index.mkdir(parents=True)
    try:
        (index / "helper-lib-1.4.2").symlink_to(real, target_is_directory=True)
    except OSError:
        pytest.skip("this filesystem makes no symbolic links")
    out = surface_tool.answer(str(_app(home, ("helper-lib", "1.4.2"))))
    assert out["beyond"]["followed"] == {}
