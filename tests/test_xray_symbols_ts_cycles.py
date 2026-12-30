"""Values defined in terms of each other end: bundled JavaScript reuses names freely.

``a = b.m(); b = a.n()`` gives neither a type static reading can name. The linker
says so and keeps the rest of the file's call graph: one such pair used to cost a
whole package its graph.
"""

from __future__ import annotations

import pytest

from gingugu_xray.lang import typescript

EXEC = 'import { execSync } from "child_process";\nexport function run() { execSync("true"); }\n'
CYCLES = [
    "var a = b.m(); var b = a.n(); a.go();",
    "var a = a.m(); a.go();",
    "var a = b.x.y; var b = a.x.y; a.go(); b.go();",
    "var a = f(); function f() { return a.g(); } a.go();",
    "var a = b; var b = c; var c = a; a.go();",
]


@pytest.mark.parametrize("body", CYCLES)
def test_values_that_define_each_other_cost_only_their_own_calls(body: str, capsys):
    files = {"src/a.js": EXEC, "src/b.js": f"export function h() {{ {body} }}\n"}
    out = typescript.ADAPTER.extract({k: v.encode() for k, v in files.items()}, {})
    assert "linking failed" not in capsys.readouterr().err
    assert [s[2] for s in out.symbols.sinks] == ["child_process.execSync"]
