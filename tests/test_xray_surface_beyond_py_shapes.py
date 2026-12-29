"""Every way Python code uses an object from another package is followed or counted.

``pkg.fn()`` is the easy case. Most use of a package goes through an object: a
field holding one, a method inherited from its base class, what one of its
methods returned, a module-level instance, a chain. Each is followed when its
type can be read, and a call into the package that names nothing there is
counted, never dropped.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from gingugu_xray import surface_tool

LIB = """\
import subprocess


class Inner:
    def run(self):
        return subprocess.run(["true"])


class Base:
    def ping(self):
        return subprocess.run(["true"])


class Client(Base):
    def __init__(self):
        self.inner = Inner()

    def child(self) -> Inner:
        return Inner()

    def send(self):
        return subprocess.run(["true"])


SHARED = Client()
"""
APP = """\
from lib_pkg import core
from lib_pkg.core import Base, Client, SHARED


class Mine(Base):
    def __init__(self):
        self.client = Client()

    def inherited_self(self):
        return self.ping()

    def field(self):
        return self.client.send()

    def field_chain(self):
        return self.client.inner.run()


def attr_chain():
    c = Client()
    return c.inner.run()


def two_step():
    c = Client()
    k = c.child()
    return k.run()


def module_var():
    return SHARED.send()


def module_attr_var():
    return core.SHARED.send()


def chained_methods():
    return Client().child().run()


def unknown(x):
    return core.mystery(x).go()


if __name__ == "__main__":
    m = Mine()
    m.inherited_self()
    m.field()
    m.field_chain()
    attr_chain()
    two_step()
    module_var()
    module_attr_var()
    chained_methods()
    unknown(1)
"""


def _repo(folder: Path, files: dict[str, str]) -> Path:
    folder.mkdir(parents=True)
    for rel, text in files.items():
        path = folder / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    git = ["git", "-c", "user.email=t@t", "-c", "user.name=t"]
    for args in (["init", "-q"], ["add", "-A"], ["commit", "-q", "-m", "init"]):
        subprocess.run([*git, *args], cwd=folder, check=True, capture_output=True)
    return folder


@pytest.fixture
def out(tmp_path: Path, monkeypatch) -> dict:
    roots = tmp_path / "checkouts"
    monkeypatch.setenv("MEMORY_XRAY_REPOS", str(roots))
    lib = {
        "pyproject.toml": '[project]\nname = "lib-pkg"\nversion = "0"\n',
        "src/lib_pkg/__init__.py": "",
        "src/lib_pkg/core.py": LIB,
    }
    _repo(roots / "lib-repo", lib)
    manifest = '[project]\nname = "app"\nversion = "0"\ndependencies = ["lib-pkg"]\n'
    return surface_tool.answer(
        str(_repo(roots / "app", {"app.py": APP, "pyproject.toml": manifest}))
    )


def _beyond(out: dict) -> dict[str, list[dict]]:
    """The notes of every sink reached beyond the repo, by the function that reaches it."""
    rows = [r for e in out["entries"] for r in e["reach"]] + out["unreached"]
    found: dict[str, list[dict]] = {}
    for r in rows:
        if r.get("beyond"):
            found.setdefault(r["symbol"], []).append(r["beyond"])
    return found


@pytest.mark.parametrize(
    ("caller", "call", "line"),
    [
        ("Mine.inherited_self", "lib_pkg.core.Base -> ping", 11),  # class Mine(Base): self.ping()
        ("Mine.field", "lib_pkg.core.Client -> send", 22),  # self.client.send()
        ("Mine.field_chain", "lib_pkg.core.Client -> inner.run", 6),  # self.client.inner.run()
        ("attr_chain", "lib_pkg.core.Client -> inner.run", 6),  # c.inner.run()
        ("two_step", "lib_pkg.core.Client -> child.return.run", 6),  # k = c.child(); k.run()
        ("module_var", "lib_pkg.core.SHARED.send", 22),  # an instance at module level
        ("module_attr_var", "lib_pkg.core.SHARED.send", 22),
        ("chained_methods", "lib_pkg.core.Client -> return.child.return.run", 6),
    ],
)
def test_the_object_is_followed_to_the_method_that_runs(out: dict, caller, call, line):
    notes = _beyond(out)[caller]
    assert {"call": call, "line": line} in [{"call": n["call"], "line": n["line"]} for n in notes]
    assert all(n["path"] == "src/lib_pkg/core.py" and n["repo"] == "lib-repo" for n in notes)


def test_a_call_that_names_nothing_in_the_package_is_counted(out: dict):
    assert "unknown" not in _beyond(out)
    assert out["beyond"]["unresolved"] == {"lib_pkg": 2}  # core.mystery(x) and its .go()
    assert out["beyond"]["not_followed"] == {}
