"""The surface map follows a TypeScript or JavaScript call into the npm package it lands in.

The same promise as ``test_xray_surface_beyond.py`` makes for Python, for every
way TS and JS import a package: a sibling checkout that is the declared
dependency is read, the sinks reached there come back against the call site,
and a call that could not be followed is counted.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from gingugu_xray import surface_tool

APP = """\
import { doIt, Client, starred, renamed } from "acme-lib";
import lib from "acme-lib";
import * as ns from "acme-lib";
import { deep } from "@acme/tools/sub/path";
import { readFileSync } from "fs";
import { ghost } from "ghost-lib";
import { nowhere } from "acme-lib";
const req = require("acme-lib");
const { doIt: viaRequire } = require("acme-lib");

function named() { return doIt(); }
function dflt() { return lib(); }
function dfltMember() { return lib.doIt(); }
function namespace() { return ns.doIt(); }
function required() { return req.doIt(); }
function destructured() { return viaRequire(); }
function scoped() { return deep(); }
function barrelStar() { return starred(); }
function barrelRenamed() { return renamed(); }
function made() { const c = new Client(); return c.send(); }
function builtin() { return readFileSync("x"); }
function undeclared() { return ghost(); }
function missing() { return nowhere(); }

app.get("/named", named);
app.get("/dflt", dflt);
app.get("/dfltMember", dfltMember);
app.get("/namespace", namespace);
app.get("/required", required);
app.get("/destructured", destructured);
app.get("/scoped", scoped);
app.get("/barrelStar", barrelStar);
app.get("/barrelRenamed", barrelRenamed);
app.get("/made", made);
app.get("/builtin", builtin);
app.get("/undeclared", undeclared);
app.get("/missing", missing);
"""

INDEX = """\
export { doIt } from "./impl";
export { inner as renamed } from "./impl";
export * from "./more";
export { Client } from "./client";
import { run } from "./impl";
export default function main() { return run(); }
"""
IMPL = """\
import { exec } from "child_process";
export function run() { return exec("true"); }
export function doIt() { return run(); }
export function inner() { return run(); }
"""
MORE = (
    'import { spawn } from "child_process";\nexport function starred() { return spawn("true"); }\n'
)
CLIENT = """\
import { execSync } from "child_process";
import { fork } from "child_process";
export class Client {
  constructor() { fork("x"); }
  send() { return execSync("true"); }
}
"""
TOOLS = """\
const cp = require("child_process");
function deep() { return cp.execFile("true"); }
module.exports = { deep };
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


def _package(name: str, deps: tuple[str, ...] = (), **more) -> str:
    return json.dumps(
        {"name": name, "version": "1.0.0", "dependencies": dict.fromkeys(deps, "*"), **more}
    )


@pytest.fixture
def app(tmp_path: Path, monkeypatch) -> Path:
    roots = tmp_path / "checkouts"
    monkeypatch.setenv("MEMORY_XRAY_REPOS", str(roots))
    files = {"api.ts": APP, "package.json": _package("app", ("acme-lib", "@acme/tools"))}
    return _repo(roots / "app", files)


def _lib(app: Path, folder: str = "acme-lib-repo") -> Path:
    """acme-lib: its ``main`` names build output; the source is under ``src/``."""
    files = {
        "package.json": _package("acme-lib", main="dist/index.js"),
        "src/index.ts": INDEX,
        "src/impl.ts": IMPL,
        "src/more.ts": MORE,
        "src/client.ts": CLIENT,
    }
    return _repo(app.parent / folder, files)


def _tools(app: Path) -> Path:
    """@acme/tools: plain JavaScript, reached by a subpath with no exports map."""
    files = {"package.json": _package("@acme/tools"), "sub/path.js": TOOLS}
    return _repo(app.parent / "acme-tools", files)


def _reach(out: dict, route: str) -> dict[str, dict]:
    [entry] = [e for e in out["entries"] if e["route"] == route]
    return {r["sink"]: r for r in entry["reach"]}


@pytest.fixture
def out(app: Path) -> dict:
    _lib(app)
    _tools(app)
    return surface_tool.answer(str(app))


def test_the_packages_are_followed(out: dict):
    assert out["ok"]
    assert out["beyond"]["followed"] == {"@acme/tools": "acme-tools", "acme-lib": "acme-lib-repo"}


@pytest.mark.parametrize(
    ("route", "sink", "call", "path"),
    [
        ("/named", "child_process.exec", "acme-lib.doIt", "src/impl.ts"),
        ("/dflt", "child_process.exec", "acme-lib.default", "src/impl.ts"),
        ("/dfltMember", "child_process.exec", "acme-lib.doIt", "src/impl.ts"),
        ("/namespace", "child_process.exec", "acme-lib.doIt", "src/impl.ts"),
        ("/required", "child_process.exec", "acme-lib.doIt", "src/impl.ts"),
        ("/destructured", "child_process.exec", "acme-lib.doIt", "src/impl.ts"),
        ("/barrelStar", "child_process.spawn", "acme-lib.starred", "src/more.ts"),
        ("/barrelRenamed", "child_process.exec", "acme-lib.renamed", "src/impl.ts"),
        ("/scoped", "child_process.execFile", "@acme/tools/sub/path.deep", "sub/path.js"),
    ],
)
def test_every_import_form_carries_the_packages_sinks(out, route, sink, call, path):
    found = _reach(out, route)[sink]
    assert found["category"] == "exec" and found["path"] == "api.ts"
    assert found["beyond"]["call"] == call and found["beyond"]["path"] == path


def test_a_class_from_the_package_is_followed_into_its_constructor_and_its_method(out: dict):
    found = _reach(out, "/made")
    assert found["child_process.fork"]["beyond"]["call"] == "acme-lib.Client"
    assert found["child_process.execSync"]["beyond"]["call"] == "acme-lib.Client.send"
    assert found["child_process.execSync"]["beyond"]["path"] == "src/client.ts"


def test_what_is_not_a_package_or_not_followed_is_said(out: dict):
    beyond = out["beyond"]
    assert _reach(out, "/builtin").keys() <= {"fs.readFileSync"}  # a sink or nothing: never an out
    assert not {"fs", "child_process"} & (set(beyond["not_followed"]) | set(beyond["unresolved"]))
    assert beyond["not_followed"] == {"ghost-lib": 1}  # not declared, and nobody is it
    assert beyond["unresolved"] == {"acme-lib": 1}  # `nowhere` is no definition there
    assert _reach(out, "/undeclared") == {} and _reach(out, "/missing") == {}


def test_two_checkouts_claiming_the_package_are_not_followed(app: Path):
    _lib(app)
    _lib(app, folder="acme-lib-copy")
    beyond = surface_tool.answer(str(app))["beyond"]
    assert "acme-lib" not in beyond["followed"] and beyond["not_followed"]["acme-lib"] > 5


def test_a_folder_that_only_looks_like_the_package_is_not_followed(app: Path):
    _repo(app.parent / "aaa", {"package.json": _package("something-else"), "index.js": TOOLS})
    assert surface_tool.answer(str(app))["beyond"]["followed"] == {}


def test_a_call_is_followed_three_packages_deep(app: Path):
    for name, nxt in (("one", "two"), ("two", "three")):
        body = (
            f'import {{ fire as next }} from "{nxt}";\n'
            "export function fire() { return next(); }\n"
        )
        files = {"package.json": _package(name, (nxt,)), "index.ts": body}
        _repo(app.parent / f"{name}-repo", files)
    leaf = (
        'import { exec } from "child_process";\nexport function fire() { return exec("true"); }\n'
    )
    _repo(app.parent / "three-repo", {"package.json": _package("three"), "index.ts": leaf})
    (app / "api.ts").write_text(
        'import { fire } from "one";\nfunction go() { return fire(); }\napp.get("/go", go);\n'
    )
    (app / "package.json").write_text(_package("app", ("one",)))
    subprocess.run(["git", "add", "-A"], cwd=app, check=True, capture_output=True)
    out = surface_tool.answer(str(app))
    note = _reach(out, "/go")["child_process.exec"]["beyond"]
    assert note["call"] == "one.fire" and note["through"] == ["one-repo", "two-repo", "three-repo"]
    assert (note["repo"], note["path"], note["line"]) == ("three-repo", "index.ts", 2)


def test_a_conditional_exports_map_and_a_default_object_are_followed(app: Path):
    """``exports`` as conditions naming build output, and the CommonJS-style default
    object a caller reaches members of: ``import lib from "x"; lib.go()``."""
    manifest = _package(
        "acme-lib", exports={".": {"import": "./dist/index.mjs", "default": "./dist/index.js"}}
    )
    body = (
        'import { exec } from "child_process";\n'
        'function run() { return exec("true"); }\n'
        "export default { go: run };\n"
    )
    _repo(app.parent / "acme-lib-repo", {"package.json": manifest, "src/index.ts": body})
    (app / "api.ts").write_text(
        'import lib from "acme-lib";\nfunction h() { return lib.go(); }\napp.get("/h", h);\n'
    )
    subprocess.run(["git", "add", "-A"], cwd=app, check=True, capture_output=True)
    out = surface_tool.answer(str(app))
    note = _reach(out, "/h")["child_process.exec"]["beyond"]
    assert note["call"] == "acme-lib.go" and note["path"] == "src/index.ts"


def test_the_out_calls_and_aliases_survive_the_cache(app: Path):
    """A sibling is read from its cached graph the second time: what the linker
    wrote down must come back through ``from_json`` unchanged."""
    from gingugu_xray import hook_common, host, symbols_model

    lib = _lib(app)
    for repo in (app, lib):
        sym = hook_common.symbols(repo, host.state_dir())
        again = symbols_model.from_json(symbols_model.to_json(sym))
        assert again is not None and again.outs == sym.outs and again.aliases == sym.aliases
    mine = hook_common.symbols(app, host.state_dir())
    assert ("api.ts", "named", "acme-lib", "doIt", 11) in mine.outs
    assert ("api.ts", "scoped", "@acme/tools/sub/path", "deep", 17) in mine.outs
    assert not [o for o in mine.outs if o[2] in ("fs", "child_process")]
    theirs = hook_common.symbols(lib, host.state_dir())
    assert theirs.aliases[("src/index.ts", "doIt")] == ("src/impl.ts", "doIt")
    assert theirs.aliases[("src/index.ts", "starred")] == ("src/more.ts", "starred")
    assert theirs.aliases[("src/index.ts", "default")] == ("src/index.ts", "main")


FACTORY_APP = """\
import { make, Child } from "acme-lib";

function fromFactory() { const c = make(); return c.send(); }
function inherited() { const k = new Child(); return k.send(); }

app.get("/fromFactory", fromFactory);
app.get("/inherited", inherited);
"""
FACTORY_INDEX = """\
export { make } from "./factory";
export { Child } from "./child";
"""
FACTORY = (
    'import { Client } from "./client";\nexport function make(): Client { return new Client(); }\n'
)
CHILD = 'import { Client } from "./client";\nexport class Child extends Client {}\n'


def test_a_method_on_what_a_package_function_returns_and_an_inherited_one(app: Path):
    """``const c = make(); c.send()`` and a method a class gets from the one it
    extends: both are how a package is ordinarily used."""
    files = {
        "package.json": _package("acme-lib", main="dist/index.js"),
        "src/index.ts": FACTORY_INDEX,
        "src/factory.ts": FACTORY,
        "src/child.ts": CHILD,
        "src/client.ts": CLIENT,
    }
    _repo(app.parent / "acme-lib-repo", files)
    (app / "api.ts").write_text(FACTORY_APP)
    subprocess.run(["git", "add", "-A"], cwd=app, check=True, capture_output=True)
    out = surface_tool.answer(str(app))
    made = _reach(out, "/fromFactory")["child_process.execSync"]["beyond"]
    assert made["call"] == "acme-lib.make.return.send" and made["path"] == "src/client.ts"
    kept = _reach(out, "/inherited")["child_process.execSync"]["beyond"]
    assert kept["call"] == "acme-lib.Child.send" and kept["path"] == "src/client.ts"
    assert out["beyond"]["unresolved"] == {}
