"""Which checkout is a TS/JS package, and where in it a specifier starts.

The call shapes are in ``test_xray_surface_beyond_ts_shapes.py``; this file is
about the package: one inside a monorepo, every source extension as the entry,
a default export defined in another file, and a manifest below the repo root.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from gingugu_xray import surface_tool
from tests.test_xray_surface_beyond_ts_shapes import EXEC, _package, _reach, _repo


@pytest.fixture
def roots(tmp_path: Path, monkeypatch) -> Path:
    found = tmp_path / "checkouts"
    monkeypatch.setenv("MEMORY_XRAY_REPOS", str(found))
    return found


def test_a_package_two_manifests_of_one_sibling_claim_is_not_followed(roots: Path):
    mono = {
        "package.json": _package("mono", workspaces=["packages/*"]),
        "packages/a/package.json": _package("@mono/util"),
        "packages/a/src/index.ts": EXEC + 'export function util() { return exec("a"); }\n',
        "packages/b/package.json": _package("@mono/util"),
        "packages/b/src/index.ts": EXEC + 'export function util() { return exec("b"); }\n',
    }
    _repo(roots / "mono-repo", mono)
    body = (
        'import { util } from "@mono/util";\nfunction go() { return util(); }\n'
        'app.get("/go", go);\n'
    )
    app = _repo(roots / "app", {"api.ts": body, "package.json": _package("app", ("@mono/util",))})
    out = surface_tool.answer(str(app))
    assert out["beyond"]["followed"] == {} and out["beyond"]["not_followed"] == {"@mono/util": 1}


@pytest.mark.parametrize("ext", [".tsx", ".mts", ".cts", ".mjs", ".cjs", ".jsx"])
def test_every_source_extension_can_be_a_packages_entry(roots: Path, ext: str):
    if ext == ".cjs":
        lib = (
            'const cp = require("child_process");\n'
            'exports.go = function () { return cp.exec("x"); };\n'
        )
    else:
        lib = EXEC + 'export function go() { return exec("x"); }\n'
    _repo(roots / "ext-lib-repo", {"package.json": _package("ext-lib"), f"src/index{ext}": lib})
    body = 'import { go } from "ext-lib";\nfunction run() { return go(); }\napp.get("/run", run);\n'
    app = _repo(roots / "app", {"api.ts": body, "package.json": _package("app", ("ext-lib",))})
    found = _reach(surface_tool.answer(str(app)), "/run")["child_process.exec"]
    assert found["beyond"]["path"] == f"src/index{ext}"


def test_a_manifest_below_the_repo_root_declares_for_the_files_under_it(roots: Path):
    """A repo may keep its ``package.json`` in a subfolder (``ui/``), with none at the root."""
    lib = EXEC + 'export function go() { return exec("x"); }\n'
    _repo(roots / "ext-lib-repo", {"package.json": _package("ext-lib"), "src/index.ts": lib})
    body = 'import { go } from "ext-lib";\nfunction run() { return go(); }\napp.get("/run", run);\n'
    files = {"ui/src/api.ts": body, "ui/package.json": _package("ui", ("ext-lib",))}
    out = surface_tool.answer(str(_repo(roots / "app", files)))
    assert out["beyond"]["followed"] == {"ext-lib": "ext-lib-repo"}
    assert "child_process.exec" in _reach(out, "/run")


def test_a_default_export_of_an_imported_name_is_followed(roots: Path):
    """``import { inner } from "./inner"; export default inner``: defined elsewhere."""
    lib = {
        "package.json": _package("re-lib"),
        "src/index.ts": 'import { inner } from "./inner";\nexport default inner;\n',
        "src/inner.ts": EXEC + 'export function inner() { return exec("x"); }\n',
    }
    _repo(roots / "re-lib-repo", lib)
    body = 'import go from "re-lib";\nfunction run() { return go(); }\napp.get("/run", run);\n'
    app = _repo(roots / "app", {"api.ts": body, "package.json": _package("app", ("re-lib",))})
    found = _reach(surface_tool.answer(str(app)), "/run")["child_process.exec"]
    assert found["beyond"]["call"] == "re-lib.default"
    assert found["beyond"]["path"] == "src/inner.ts"
