"""Every TS/JS shape of a call into a package is either followed or counted.

``test_xray_surface_beyond_ts.py`` covers the import forms. This file covers
what used to fall through: a call or ``new`` as the receiver, a field that holds
a package object, a method inherited from a package's class, longer chains, the
export styles a package may use, a package inside a monorepo, wildcard
``exports`` keys, every source extension, and a manifest below the repo root.
The rule: follow it when static reading can name the target, count it when not,
and never drop a call the linker knows leaves the repo.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from gingugu_xray import hook_common, host, surface_tool

APP = """\
import { make, Client, Base, ns, helper, viaDefault } from "acme-lib";
import anonFn from "anon-fn";
import anonArrow from "anon-arrow";
import Anon from "anon-class";
import { feature } from "wild-lib/feature";
import { util } from "@mono/util";
const cjs = require("cjs-lib");
const { b, c } = require("obj-lib");

class Mine extends Base {
  go() { return this.baseM(); }
}
class Svc {
  client = new Client();
  viaField() { return this.client.send(); }
}

function callReceiver() { return make().send(); }
function newReceiver() { return new Client().send(); }
function field() { const s = new Svc(); return s.viaField(); }
function varField() { const k = new Client(); return k.inner.run(); }
function inherited() { const m = new Mine(); return m.go(); }
function longChain() { const k = new Client(); return k.pool().again().run(); }
function indexed() { const k = new Client(); return k.items[0].run(); }
function nsExport() { return ns.tool(); }
function reExported() { return helper(); }
function defaultOfImported() { return viaDefault(); }
function cjsNamed() { return cjs.foo(); }
function cjsModule() { return cjs.bar(); }
function cjsClass() { const z = new cjs.Baz(); return z.run(); }
function objInline() { return b(); }
function objArrow() { return c(); }
function anonymousFn() { return anonFn(); }
function anonymousArrow() { return anonArrow(); }
function anonymousClass() { const a = new Anon(); return a.run(); }
function wildcard() { return feature(); }
function monorepo() { return util(); }

app.get("/callReceiver", callReceiver);
app.get("/newReceiver", newReceiver);
app.get("/field", field);
app.get("/varField", varField);
app.get("/inherited", inherited);
app.get("/longChain", longChain);
app.get("/indexed", indexed);
app.get("/nsExport", nsExport);
app.get("/reExported", reExported);
app.get("/defaultOfImported", defaultOfImported);
app.get("/cjsNamed", cjsNamed);
app.get("/cjsModule", cjsModule);
app.get("/cjsClass", cjsClass);
app.get("/objInline", objInline);
app.get("/objArrow", objArrow);
app.get("/anonymousFn", anonymousFn);
app.get("/anonymousArrow", anonymousArrow);
app.get("/anonymousClass", anonymousClass);
app.get("/wildcard", wildcard);
app.get("/monorepo", monorepo);
"""
# Calls in APP that leave the repo into a package: every call node counts, so
# `make().send()` is two, `k.pool().again().run()` three, and each `new X()` one.
LEAVING = 30

INDEX = """\
export { make } from "./factory";
export { Client, Base } from "./client";
export * as ns from "./tools";
import { helper } from "./tools";
export { helper };
import dflt from "./tools";
export { dflt as viaDefault };
"""
CLIENT = """\
import { execSync, execFile, fork } from "child_process";
export class Inner {
  run() { return execSync("true"); }
  again(): Inner { return this; }
}
export class Base {
  baseM() { return execFile("true"); }
}
export class Client extends Base {
  inner: Inner = new Inner();
  items: Inner[] = [];
  send() { return fork("x"); }
  pool(): Inner { return this.inner; }
}
"""
FACTORY = (
    'import { Client } from "./client";\n'
    "export function make(): Client { return new Client(); }\n"
)
TOOLS = """\
import { spawn, exec, spawnSync } from "child_process";
export function tool() { return spawn("true"); }
export function helper() { return exec("true"); }
export default function viaDefault() { return spawnSync("true"); }
"""
CJS = """\
const cp = require("child_process");
exports.foo = function () { return cp.exec("true"); };
module.exports.bar = () => cp.execSync("true");
exports.Baz = class { run() { return cp.fork("x"); } };
"""
OBJ = """\
const cp = require("child_process");
module.exports = { b: function () { return cp.execFile("true"); }, c: () => cp.spawn("true") };
"""
EXEC = 'import { exec } from "child_process";\n'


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


DEPS = (
    "acme-lib",
    "anon-fn",
    "anon-arrow",
    "anon-class",
    "wild-lib",
    "@mono/util",
    "cjs-lib",
    "obj-lib",
)


@pytest.fixture
def roots(tmp_path: Path, monkeypatch) -> Path:
    found = tmp_path / "checkouts"
    monkeypatch.setenv("MEMORY_XRAY_REPOS", str(found))
    return found


def _siblings(roots: Path) -> None:
    lib = {
        "package.json": _package("acme-lib", main="dist/index.js"),
        "src/index.ts": INDEX,
        "src/client.ts": CLIENT,
        "src/factory.ts": FACTORY,
        "src/tools.ts": TOOLS,
    }
    _repo(roots / "acme-lib-repo", lib)
    _repo(roots / "cjs-lib-repo", {"package.json": _package("cjs-lib"), "index.js": CJS})
    _repo(roots / "obj-lib-repo", {"package.json": _package("obj-lib"), "index.js": OBJ})
    anon = {
        "anon-fn": EXEC + 'export default function () { return exec("fn"); }\n',
        "anon-arrow": EXEC + 'export default () => exec("arrow");\n',
        "anon-class": EXEC + 'export default class { run() { return exec("class"); } }\n',
    }
    for name, body in anon.items():
        _repo(roots / f"{name}-repo", {"package.json": _package(name), "src/index.ts": body})
    wild = {
        "package.json": _package("wild-lib", exports={"./*": "./dist/*.js"}),
        "src/feature.ts": EXEC + 'export function feature() { return exec("wild"); }\n',
    }
    _repo(roots / "wild-lib-repo", wild)
    mono = {
        "package.json": _package("mono", workspaces=["packages/*"]),
        "packages/util/package.json": _package("@mono/util", main="dist/index.js"),
        "packages/util/src/index.ts": EXEC + 'export function util() { return exec("mono"); }\n',
        "packages/other/package.json": _package("@mono/other"),
        "packages/other/src/index.ts": "export const nothing = 1;\n",
    }
    _repo(roots / "mono-repo", mono)


@pytest.fixture
def out(roots: Path) -> dict:
    _siblings(roots)
    app = _repo(roots / "app", {"api.ts": APP, "package.json": _package("app", DEPS)})
    return surface_tool.answer(str(app))


def _reach(out: dict, route: str) -> dict[str, dict]:
    [entry] = [e for e in out["entries"] if e["route"] == route]
    return {r["sink"]: r for r in entry["reach"]}


@pytest.mark.parametrize(
    ("route", "sink", "call", "path"),
    [
        ("/callReceiver", "child_process.fork", "acme-lib.make.return.send", "src/client.ts"),
        ("/newReceiver", "child_process.fork", "acme-lib.Client.return.send", "src/client.ts"),
        ("/field", "child_process.fork", "acme-lib.Client.send", "src/client.ts"),
        ("/varField", "child_process.execSync", "acme-lib.Client.inner.run", "src/client.ts"),
        ("/inherited", "child_process.execFile", "acme-lib.Base.baseM", "src/client.ts"),
        (
            "/longChain",
            "child_process.execSync",
            "acme-lib.Client.pool.return.again.return.run",
            "src/client.ts",
        ),
        ("/nsExport", "child_process.spawn", "acme-lib.ns.tool", "src/tools.ts"),
        ("/reExported", "child_process.exec", "acme-lib.helper", "src/tools.ts"),
        ("/defaultOfImported", "child_process.spawnSync", "acme-lib.viaDefault", "src/tools.ts"),
        ("/cjsNamed", "child_process.exec", "cjs-lib.foo", "index.js"),
        ("/cjsModule", "child_process.execSync", "cjs-lib.bar", "index.js"),
        ("/cjsClass", "child_process.fork", "cjs-lib.Baz.run", "index.js"),
        ("/objInline", "child_process.execFile", "obj-lib.b", "index.js"),
        ("/objArrow", "child_process.spawn", "obj-lib.c", "index.js"),
        ("/anonymousFn", "child_process.exec", "anon-fn.default", "src/index.ts"),
        ("/anonymousArrow", "child_process.exec", "anon-arrow.default", "src/index.ts"),
        ("/anonymousClass", "child_process.exec", "anon-class.default.run", "src/index.ts"),
        ("/wildcard", "child_process.exec", "wild-lib/feature.feature", "src/feature.ts"),
        ("/monorepo", "child_process.exec", "@mono/util.util", "packages/util/src/index.ts"),
    ],
)
def test_each_shape_is_followed_to_the_packages_sink(out, route, sink, call, path):
    found = _reach(out, route)[sink]
    assert found["beyond"]["call"] == call and found["beyond"]["path"] == path


def test_a_step_static_reading_cannot_name_is_counted_not_dropped(out: dict):
    """``k.items[0].run()``: the receiver came from the package, the index hides what it is."""
    assert _reach(out, "/indexed").get("child_process.execSync") is None
    assert out["beyond"]["unresolved"] == {"acme-lib": 1}
    assert out["beyond"]["not_followed"] == {}


def test_nothing_that_leaves_the_repo_is_dropped(out: dict, roots: Path):
    sym = hook_common.symbols(roots / "app", host.state_dir())
    assert len(sym.outs) == LEAVING
    assert sorted({o[2] for o in sym.outs}) == sorted({*DEPS, "wild-lib/feature"} - {"wild-lib"})


def test_a_path_too_long_to_write_down_is_counted(roots: Path):
    """An item has at most eight segments; past that the call is handed over opaque."""
    _siblings(roots)
    chain = "k" + ".pool().again()" * 4 + ".run()"
    body = (
        'import { Client } from "acme-lib";\n'
        f"function far() {{ const k = new Client(); return {chain}; }}\n"
        'app.get("/far", far);\n'
    )
    app = _repo(roots / "app", {"api.ts": body, "package.json": _package("app", ("acme-lib",))})
    out = surface_tool.answer(str(app))
    assert out["beyond"]["unresolved"]["acme-lib"] >= 1
    sym = hook_common.symbols(roots / "app", host.state_dir())
    assert ("acme-lib", "?") in {(o[2], o[3]) for o in sym.outs}
