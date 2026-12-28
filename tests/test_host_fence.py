"""X-ray names gingugu in exactly one place, ``host.py``, and runs without it."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

import gingugu_xray
from gingugu_xray import host

PKG = Path(gingugu_xray.__file__).parent
DOOR = PKG / "host.py"


def _names_gingugu(path: Path) -> list[str]:
    found = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.ImportFrom) and node.level == 0:
            names = [node.module or ""]
        elif isinstance(node, ast.Import):
            names = [a.name for a in node.names]
        else:
            continue
        found += [
            f"{path.name}:{node.lineno} {n}" for n in names if n == "gingugu" or n[:8] == "gingugu."
        ]
    return found


def test_only_the_host_module_imports_gingugu():
    leaks = [x for p in sorted(PKG.rglob("*.py")) if p != DOOR for x in _names_gingugu(p)]
    assert leaks == []


def test_without_gingugu_xray_keeps_its_own_state_and_asks_no_brain(tmp_path, monkeypatch):
    monkeypatch.setattr(host, "_load", lambda: None)
    monkeypatch.setenv("GINGUGU_XRAY_STATE", str(tmp_path))
    assert host.state_dir() == tmp_path / "xray-state"  # never the folder it was given
    assert host.namespace(tmp_path) == tmp_path.name
    assert host.scar_hits(tmp_path, "x", "core.py") == []
    assert host.can_read("any") is True
    host.require_write("any", "this namespace's X-ray")  # nobody to refuse it


def test_a_relative_state_path_is_ignored(tmp_path, monkeypatch):
    monkeypatch.setattr(host, "_load", lambda: None)
    monkeypatch.setenv("GINGUGU_XRAY_STATE", "state")
    monkeypatch.chdir(tmp_path)
    got = host.state_dir()
    assert got.is_absolute() and tmp_path not in got.parents and got.name == "xray-state"


def test_no_gingugu_installed_is_no_host(monkeypatch):
    def absent():
        raise ModuleNotFoundError("No module named 'gingugu'", name="gingugu")

    monkeypatch.setattr(host, "_import", absent)
    assert host._load() is None


@pytest.mark.parametrize(
    "exc",
    [
        ImportError("cannot import name 'xray_host' from 'gingugu'"),
        ModuleNotFoundError("No module named 'gingugu.xray_host'", name="gingugu.xray_host"),
    ],
)
def test_a_gingugu_that_cannot_supply_its_host_fails_closed(monkeypatch, exc):
    """A broken install must not read as "nobody to refuse": the fence stays shut."""

    def broken():
        raise exc

    monkeypatch.setattr(host, "_import", broken)
    with pytest.raises(ImportError):
        host.can_read("any")
    with pytest.raises(ImportError):
        host.require_write("any", "this namespace's X-ray")
