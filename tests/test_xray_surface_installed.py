"""The surface map follows a call into the dependency the repo has *installed*.

Most dependencies are never checked out beside the repo: they sit in its
virtualenv, its ``node_modules``, Go's module cache, or ``.terraform/modules``.
That copy is what runs, so it is read first - before any sibling checkout that
says it is the same project - with everything in it treated as untrusted, and
nothing in it ever run.
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest

from gingugu_xray import plain_tree, surface_tool
from gingugu_xray.beyond import installed
from gingugu_xray.beyond.report import ELSEWHERE
from tests.test_xray_surface_tf import HANDLER, LAMBDA_TF, _entries

SITE = ".venv/lib/python3.12/site-packages"
APP = """\
from helper_pkg import runner


def handle():
    return runner.go()


if __name__ == "__main__":
    handle()
"""
RUNNER = "import subprocess\n\n\ndef go():\n    return subprocess.run(['true'])\n"
CHAINED = "from second_pkg import core\n\n\ndef go():\n    return core.fire()\n"
SECOND = "import subprocess\n\n\ndef fire():\n    return subprocess.Popen(['true'])\n"


def _project(name: str, *deps: str) -> str:
    listed = ", ".join(f'"{d}"' for d in deps)
    return f'[project]\nname = "{name}"\nversion = "0"\ndependencies = [{listed}]\n'


def _write(folder: Path, files: dict[str, str]) -> None:
    for rel, text in files.items():
        path = folder / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)


def _repo(folder: Path, files: dict[str, str]) -> Path:
    folder.mkdir(parents=True)
    ignore = ".venv/\nnode_modules/\n.terraform/\n"
    _write(folder, {".gitignore": ignore, **files})
    git = ["git", "-c", "user.email=t@t", "-c", "user.name=t"]
    for args in (["init", "-q"], ["add", "-A"], ["commit", "-q", "-m", "init"]):
        subprocess.run([*git, *args], cwd=folder, check=True, capture_output=True)
    return folder


def _dist(app: Path, name: str, top: str, files: dict[str, str], **more) -> Path:
    """Install distribution ``name`` 1.2.3 into the app's virtualenv."""
    site = app / SITE
    _write(app, {".venv/pyvenv.cfg": "home = /usr/bin\n"})
    _write(site, {f"{top}/{rel}": text for rel, text in files.items()})
    info = site / f"{top}-1.2.3.dist-info"
    requires = "".join(f"Requires-Dist: {r}\n" for r in more.get("requires", ()))
    meta = f"Metadata-Version: 2.1\nName: {more.get('named', name)}\nVersion: 1.2.3\n{requires}"
    _write(info, {"METADATA": meta + "\nA long description.\n"})
    if more.get("record"):
        rows = "".join(f"{top}/{rel},sha256=x,1\n" for rel in files)
        _write(info, {"RECORD": rows + f"{top}-1.2.3.dist-info/METADATA,,\n"})
    else:
        _write(info, {"top_level.txt": f"{top}\n"})
    return info


@pytest.fixture
def roots(tmp_path: Path, monkeypatch) -> Path:
    folder = tmp_path / "checkouts"
    monkeypatch.setenv("MEMORY_XRAY_REPOS", str(folder))
    return folder


@pytest.fixture
def app(roots: Path) -> Path:
    return _repo(roots / "app", {"app.py": APP, "pyproject.toml": _project("app", "Helper-Pkg")})


def _reach(out: dict) -> dict[str, dict]:
    [entry] = out["entries"]
    return {r["sink"]: r for r in entry["reach"]}


LIB = {"__init__.py": "", "runner.py": RUNNER}


# --- Python: the repo's own virtualenv -------------------------------------------------


@pytest.mark.parametrize("record", [False, True])
def test_a_distribution_in_the_repos_virtualenv_is_followed(app: Path, record: bool):
    _dist(app, "helper-pkg", "helper_pkg", LIB, record=record)
    out = surface_tool.answer(str(app))
    assert out["beyond"]["followed"] == {"helper_pkg": "installed: helper-pkg 1.2.3"}
    assert _reach(out)["subprocess.run"]["beyond"] == {
        "call": "helper_pkg.runner.go",
        "repo": "installed: helper-pkg 1.2.3",
        "path": "helper_pkg/runner.py",
        "line": 5,
        "hops": 0,
        "through": ["installed: helper-pkg 1.2.3"],
    }


def test_the_distribution_must_say_it_is_the_declared_dependency(app: Path):
    _dist(app, "helper-pkg", "helper_pkg", LIB, named="something-else")
    out = surface_tool.answer(str(app))
    assert out["beyond"]["followed"] == {} and out["beyond"]["not_followed"] == {"helper_pkg": 1}


def test_an_import_name_the_distribution_does_not_list_is_not_followed(app: Path):
    info = _dist(app, "helper-pkg", "helper_pkg", LIB)
    (info / "top_level.txt").write_text("another_name\n")
    assert surface_tool.answer(str(app))["beyond"]["followed"] == {}


def test_the_installed_copy_wins_over_a_sibling_that_says_it_is_the_project(app: Path):
    """A folder beside the repo is not what runs; what is installed is."""
    _dist(app, "helper-pkg", "helper_pkg", LIB)
    decoy = {"pyproject.toml": _project("helper-pkg"), "helper_pkg/__init__.py": ""}
    _repo(
        app.parent / "helper-repo", {**decoy, "helper_pkg/runner.py": "def go():\n    return 1\n"}
    )
    out = surface_tool.answer(str(app))
    assert out["beyond"]["followed"] == {"helper_pkg": "installed: helper-pkg 1.2.3"}
    assert "subprocess.run" in _reach(out)  # the installed code's sink, not the decoy's nothing


def test_an_editable_install_is_followed_into_the_checkout_it_points_at(app: Path):
    """An editable install holds no code: the local checkout is what runs."""
    source = {"pyproject.toml": _project("helper-pkg"), "src/helper_pkg/__init__.py": ""}
    helper = _repo(app.parent / "helper-repo", {**source, "src/helper_pkg/runner.py": RUNNER})
    info = _dist(app, "helper-pkg", "helper_pkg", {})
    url = {"url": helper.as_uri(), "dir_info": {"editable": True}}
    (info / "direct_url.json").write_text(json.dumps(url))
    out = surface_tool.answer(str(app))
    assert out["beyond"]["followed"] == {"helper_pkg": "editable: helper-repo"}
    assert _reach(out)["subprocess.run"]["beyond"]["path"] == "src/helper_pkg/runner.py"
    assert helper.as_uri() not in str(out)  # the URL itself is never shown


def test_with_nothing_installed_the_one_sibling_rule_still_holds(app: Path):
    source = {"pyproject.toml": _project("helper-pkg"), "helper_pkg/__init__.py": ""}
    _repo(app.parent / "helper-repo", {**source, "helper_pkg/runner.py": RUNNER})
    assert surface_tool.answer(str(app))["beyond"]["followed"] == {"helper_pkg": "helper-repo"}


@pytest.mark.skipif(os.name == "nt", reason="needs symbolic links")
def test_a_linked_package_folder_is_refused(app: Path, tmp_path: Path):
    info = _dist(app, "helper-pkg", "helper_pkg", {})
    outside = tmp_path / "elsewhere"
    _write(outside, LIB)
    (info.parent / "helper_pkg").symlink_to(outside, target_is_directory=True)
    out = surface_tool.answer(str(app))
    assert out["beyond"]["followed"] == {} and _reach(out) == {}


@pytest.mark.skipif(os.name == "nt", reason="needs symbolic links")
def test_a_linked_file_inside_a_package_is_never_read(app: Path, tmp_path: Path):
    _dist(app, "helper-pkg", "helper_pkg", {"__init__.py": ""})
    (tmp_path / "real.py").write_text(RUNNER)
    (app / SITE / "helper_pkg" / "runner.py").symlink_to(tmp_path / "real.py")
    out = surface_tool.answer(str(app))
    assert _reach(out) == {} and out["beyond"]["unresolved"] == {"helper_pkg": 1}


def test_a_package_too_big_to_read_whole_is_not_followed(app: Path, monkeypatch):
    _dist(app, "helper-pkg", "helper_pkg", LIB)
    monkeypatch.setattr(plain_tree, "MAX_FILES", 1)
    out = surface_tool.answer(str(app))
    assert out["ok"] and out["beyond"]["followed"] == {} and _reach(out) == {}


def test_no_more_installed_copies_are_read_than_the_cap(app: Path, monkeypatch):
    _dist(app, "helper-pkg", "helper_pkg", LIB)
    monkeypatch.setattr(installed, "MAX_INSTALLED", 0)
    out = surface_tool.answer(str(app))
    assert out["beyond"]["followed"] == {} and out["beyond"]["not_followed"] == {"helper_pkg": 1}


def test_a_dependencys_own_dependencies_never_use_up_the_repos_room(app: Path, monkeypatch):
    chained = {**LIB, "runner.py": CHAINED}
    _dist(app, "helper-pkg", "helper_pkg", chained, requires=["second-pkg"])
    _dist(app, "second-pkg", "second_pkg", {"__init__.py": "", "core.py": SECOND})
    monkeypatch.setattr(installed, "MAX_DEEPER", 0)
    out = surface_tool.answer(str(app))
    assert out["beyond"]["followed"] == {"helper_pkg": "installed: helper-pkg 1.2.3"}
    assert out["beyond"]["not_followed"] == {"second_pkg": 1}


def test_a_map_out_of_build_time_says_so_and_carries_on_next_time(app: Path, monkeypatch):
    _dist(app, "helper-pkg", "helper_pkg", LIB)
    monkeypatch.setattr(installed, "BUDGET_S", 0.0)
    out = surface_tool.answer(str(app))
    assert out["beyond"]["deferred"] == 1 and out["beyond"]["followed"] == {}
    assert out["beyond"]["not_followed"] == {"helper_pkg": 1} and "not read yet" in out["text"]
    monkeypatch.setattr(installed, "BUDGET_S", 45.0)
    again = surface_tool.answer(str(app))
    assert again["beyond"]["deferred"] == 0 and "subprocess.run" in _reach(again)
    monkeypatch.setattr(installed, "BUDGET_S", 0.0)  # cached now: no build time needed
    assert "subprocess.run" in _reach(surface_tool.answer(str(app)))


def test_names_mode_hides_an_installed_copy_like_any_sibling(app: Path, monkeypatch):
    _dist(app, "helper-pkg", "helper_pkg", LIB)
    monkeypatch.setenv("MEMORY_XRAY_BEYOND", "names")
    out = surface_tool.answer(str(app))
    assert out["beyond"]["followed"] == {"helper_pkg": "(hidden)"}
    assert _reach(out)["subprocess.run"]["beyond"] == {
        "call": "helper_pkg.runner.go",
        "hops": 0,
        "hidden": True,
    }
    assert "1.2.3" not in str(out) and "runner.py" not in str(out)


def test_names_mode_names_nothing_known_only_through_another_package(app: Path, monkeypatch):
    chained = {**LIB, "runner.py": CHAINED + "\n\ndef more():\n    import ghost_pkg\n"}
    _dist(app, "helper-pkg", "helper_pkg", chained, requires=["second-pkg", "ghost-pkg"])
    _dist(app, "second-pkg", "second_pkg", {"__init__.py": "", "core.py": SECOND})
    monkeypatch.setenv("MEMORY_XRAY_BEYOND", "names")
    out = surface_tool.answer(str(app))
    # the package this repo names is listed; the one only helper_pkg knows is counted unnamed
    assert out["beyond"]["followed"] == {"helper_pkg": "(hidden)", ELSEWHERE: "(hidden)"}
    assert "second_pkg" not in str(out) and "second-pkg" not in str(out)
    assert "subprocess.Popen" in _reach(out)  # still followed, only not named


def test_an_installed_package_is_followed_into_what_it_requires(app: Path):
    _dist(
        app, "helper-pkg", "helper_pkg", {**LIB, "runner.py": CHAINED}, requires=["second-pkg>=1"]
    )
    _dist(app, "second-pkg", "second_pkg", {"__init__.py": "", "core.py": SECOND})
    out = surface_tool.answer(str(app))
    note = _reach(out)["subprocess.Popen"]["beyond"]
    assert (note["repo"], note["path"]) == ("installed: second-pkg 1.2.3", "second_pkg/core.py")
    assert note["through"] == ["installed: helper-pkg 1.2.3", "installed: second-pkg 1.2.3"]


def test_what_an_installed_package_does_not_require_is_not_followed_from_it(app: Path):
    _dist(app, "helper-pkg", "helper_pkg", {**LIB, "runner.py": CHAINED})  # no Requires-Dist
    _dist(app, "second-pkg", "second_pkg", {"__init__.py": "", "core.py": SECOND})
    out = surface_tool.answer(str(app))
    assert _reach(out) == {} and out["beyond"]["not_followed"] == {"second_pkg": 1}


def test_an_unchanged_package_is_read_from_the_cache(app: Path, monkeypatch):
    _dist(app, "helper-pkg", "helper_pkg", LIB)
    first = surface_tool.answer(str(app))
    built = []
    real = plain_tree.extract.extract_sources
    monkeypatch.setattr(
        plain_tree.extract, "extract_sources", lambda *a, **k: built.append(a) or real(*a, **k)
    )
    assert surface_tool.answer(str(app))["beyond"] == first["beyond"] and built == []
    (app / SITE / "helper_pkg" / "runner.py").write_text(RUNNER + "\n\ndef more():\n    return 2\n")
    surface_tool.answer(str(app))
    assert len(built) == 1  # a changed file is a changed listing: built again


# --- TypeScript / JavaScript: node_modules ---------------------------------------------

API = """\
import { doIt } from "acme-lib";

function named() { return doIt(); }

app.get("/named", named);
"""
ACME = """\
const cp = require("child_process");
function doIt() { return cp.execSync("true"); }
module.exports = { doIt };
"""


def _package(name: str, deps: tuple[str, ...] = (), **more) -> str:
    return json.dumps(
        {"name": name, "version": "4.5.6", "dependencies": dict.fromkeys(deps, "*"), **more}
    )


def _route(out: dict) -> dict[str, dict]:
    [entry] = [e for e in out["entries"] if e["route"] == "/named"]
    return {r["sink"]: r for r in entry["reach"]}


@pytest.mark.parametrize("base", ["", "ui/"])
def test_a_package_in_node_modules_is_followed(roots: Path, base: str):
    """Beside the root ``package.json``, or beside one a folder down (``ui/``)."""
    files = {f"{base}api.ts": API, f"{base}package.json": _package("app", ("acme-lib",))}
    app = _repo(roots / "app", files)
    modules = app / base / "node_modules" / "acme-lib"
    _write(modules, {"package.json": _package("acme-lib"), "index.js": ACME})
    out = surface_tool.answer(str(app))
    assert out["beyond"]["followed"] == {"acme-lib": "installed: acme-lib 4.5.6"}
    note = _route(out)["child_process.execSync"]["beyond"]
    assert (note["repo"], note["path"]) == ("installed: acme-lib 4.5.6", "index.js")


def test_a_folder_in_node_modules_must_be_the_declared_package(roots: Path):
    app = _repo(roots / "app", {"api.ts": API, "package.json": _package("app", ("acme-lib",))})
    modules = app / "node_modules" / "acme-lib"
    _write(modules, {"package.json": _package("not-acme"), "index.js": ACME})
    assert surface_tool.answer(str(app))["beyond"]["followed"] == {}


@pytest.mark.skipif(os.name == "nt", reason="needs symbolic links")
def test_a_linked_package_is_followed_into_the_local_checkout(roots: Path):
    """``npm link``: the folder in ``node_modules`` is a link to the checkout that runs."""
    app = _repo(roots / "app", {"api.ts": API, "package.json": _package("app", ("acme-lib",))})
    lib = _repo(roots / "acme-lib-repo", {"package.json": _package("acme-lib"), "index.js": ACME})
    (app / "node_modules").mkdir()
    (app / "node_modules" / "acme-lib").symlink_to(lib, target_is_directory=True)
    out = surface_tool.answer(str(app))
    assert out["beyond"]["followed"] == {"acme-lib": "linked: acme-lib-repo"}
    assert "child_process.execSync" in _route(out)


# --- Go: replace, vendor, the module cache ---------------------------------------------

MAIN_GO = """\
package main

import "github.com/Acme/lib/util"

func handle() {
	util.Go()
}

func main() {
	handle()
}
"""
UTIL_GO = """\
package util

import "os/exec"

func Go() error {
	return exec.Command("true").Run()
}
"""
MODULE = "github.com/Acme/lib"


def _gomod(module: str, *lines: str) -> str:
    return f"module {module}\n\ngo 1.22\n\n" + "".join(f"{line}\n" for line in lines)


def _go_reach(out: dict) -> dict[str, dict]:
    [entry] = [e for e in out["entries"] if e["kind"] == "main"]
    return {r["sink"]: r for r in entry["reach"]}


@pytest.fixture
def cache(tmp_path: Path, monkeypatch) -> Path:
    folder = tmp_path / "modcache"
    monkeypatch.setenv("GOMODCACHE", str(folder))
    return folder


def test_a_module_in_the_module_cache_is_followed(roots: Path, cache: Path):
    """The version is the repo's ``require``; an upper-case letter is ``!x`` on disk."""
    mod = _gomod("example.com/app", f"require {MODULE} v1.2.3")
    app = _repo(roots / "app", {"main.go": MAIN_GO, "go.mod": mod})
    held = cache / "github.com" / "!acme" / "lib@v1.2.3"
    _write(held, {"go.mod": _gomod(MODULE), "util/util.go": UTIL_GO})
    out = surface_tool.answer(str(app))
    label = f"installed: {MODULE} v1.2.3"
    assert out["beyond"]["followed"] == {MODULE: label}
    note = _go_reach(out)["os/exec.Command"]["beyond"]
    assert (note["repo"], note["path"], note["line"]) == (label, "util/util.go", 6)


def test_another_version_in_the_cache_is_not_the_one_required(roots: Path, cache: Path):
    mod = _gomod("example.com/app", f"require {MODULE} v1.2.3")
    app = _repo(roots / "app", {"main.go": MAIN_GO, "go.mod": mod})
    _write(cache / "github.com" / "!acme" / "lib@v9.9.9", {"util/util.go": UTIL_GO})
    assert surface_tool.answer(str(app))["beyond"]["followed"] == {}


def test_a_vendored_module_wins_over_the_cache(roots: Path, cache: Path):
    mod = _gomod("example.com/app", f"require {MODULE} v1.2.3")
    vendored = {
        "vendor/modules.txt": f"# {MODULE} v1.2.3\n## explicit\n{MODULE}/util\n",
        f"vendor/{MODULE}/util/util.go": UTIL_GO,
    }
    app = _repo(roots / "app", {"main.go": MAIN_GO, "go.mod": mod, **vendored})
    _write(cache / "github.com" / "!acme" / "lib@v1.2.3", {"util/util.go": "package util\n"})
    out = surface_tool.answer(str(app))
    assert out["beyond"]["followed"] == {MODULE: f"vendored: {MODULE} v1.2.3"}
    assert "os/exec.Command" in _go_reach(out)


def test_a_replace_to_a_local_path_is_followed_into_that_checkout(roots: Path, cache: Path):
    mod = _gomod("example.com/app", f"require {MODULE} v1.2.3", f"replace {MODULE} => ../lib-src")
    app = _repo(roots / "app", {"main.go": MAIN_GO, "go.mod": mod})
    _repo(roots / "lib-src", {"go.mod": _gomod(MODULE), "util/util.go": UTIL_GO})
    out = surface_tool.answer(str(app))
    assert out["beyond"]["followed"] == {MODULE: "lib-src"}
    assert "os/exec.Command" in _go_reach(out)


def test_a_replace_to_another_module_reads_that_module_at_its_version(roots: Path, cache: Path):
    line = f"replace {MODULE} => github.com/fork/lib v2.0.0"
    mod = _gomod("example.com/app", f"require {MODULE} v1.2.3", line)
    app = _repo(roots / "app", {"main.go": MAIN_GO, "go.mod": mod})
    _write(cache / "github.com" / "fork" / "lib@v2.0.0", {"util/util.go": UTIL_GO})
    out = surface_tool.answer(str(app))
    assert out["beyond"]["followed"] == {MODULE: f"installed: {MODULE} v2.0.0"}


# --- Terraform: what `terraform init` fetched ---------------------------------------------

REGISTRY = "terraform-aws-modules/workers/aws"
FETCHED = {
    "live/.terraform/modules/shared/lambda.tf": LAMBDA_TF.replace("/../src/router", "/code"),
    "live/.terraform/modules/shared/code/app/main.py": HANDLER,
}


def _tf_app(roots: Path, where: str, **more: str) -> Path:
    block = f'module "shared" {{\n  source  = "{REGISTRY}"\n  version = "1.2.0"\n}}\n'
    rows = [
        {"Key": "", "Source": "", "Dir": "."},
        {
            "Key": "shared",
            "Source": f"registry.terraform.io/{REGISTRY}",
            "Version": "1.2.0",
            "Dir": where,
        },
    ]
    manifest = {"live/.terraform/modules/modules.json": json.dumps({"Modules": rows})}
    return _repo(roots / "app", {"live/main.tf": block, **manifest, **FETCHED, **more})


def test_a_registry_module_terraform_fetched_is_followed(roots: Path):
    out = surface_tool.answer(str(_tf_app(roots, ".terraform/modules/shared")))
    assert out["beyond"]["followed"] == {REGISTRY: "installed: module.shared 1.2.0"}
    [block] = _entries(out, "iac")
    [reach] = block["reach"]
    assert reach["sink"] == "subprocess.run"
    assert reach["beyond"]["path"] == "code/app/main.py"
    assert "registry.terraform.io" not in str(out)  # the recorded source is never shown


@pytest.mark.parametrize("where", ["../outside", "/etc", ".terraform/modules/../../../outside"])
def test_a_module_directory_outside_dot_terraform_is_refused(roots: Path, where: str):
    outside = {"outside/lambda.tf": LAMBDA_TF, "outside/code/app/main.py": HANDLER}
    out = surface_tool.answer(str(_tf_app(roots, where, **outside)))
    assert out["beyond"]["followed"] == {} and out["beyond"]["not_followed"] == {REGISTRY: 1}
