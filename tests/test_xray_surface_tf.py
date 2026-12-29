"""Terraform in the surface map: what a stack deploys is an entry point.

A Lambda's handler is code the cloud calls, named only by a string in Terraform.
The map lists the function at its ``.tf`` block, starting at the handler's
definition, and a ``module`` block of a root module reaches what its module
deploys. The Python walk also finds handlers by their ``(event, context)``
signature: one function is still one entry.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from gingugu_xray import surface_tool
from gingugu_xray.lang.terraform import ADAPTER

HANDLER = """\
import subprocess


def lambda_handler(event, context):
    return work(event)


def work(event):
    return subprocess.run(["true"])
"""

LAMBDA_TF = """\
# the router
data "archive_file" "router" {
  type        = "zip"
  source_dir  = "${path.module}/../src/router"
  output_path = "${path.module}/router.zip"
}

resource "aws_lambda_function" "router" {
  function_name = "router"
  filename      = data.archive_file.router.output_path
  handler       = "app.main.lambda_handler"
  runtime       = "python3.12"
}
"""


def _repo(folder: Path, files: dict[str, str], origin: str | None = None) -> Path:
    folder.mkdir(parents=True)
    for rel, text in files.items():
        path = folder / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    git = ["git", "-c", "user.email=t@t", "-c", "user.name=t"]
    for args in (["init", "-q"], ["add", "-A"], ["commit", "-q", "-m", "init"]):
        subprocess.run([*git, *args], cwd=folder, check=True, capture_output=True)
    if origin:
        subprocess.run(
            ["git", "remote", "add", "origin", origin], cwd=folder, check=True, capture_output=True
        )
    return folder


@pytest.fixture
def roots(tmp_path: Path, monkeypatch) -> Path:
    folder = tmp_path / "checkouts"
    monkeypatch.setenv("MEMORY_XRAY_REPOS", str(folder))
    return folder


def _entries(out: dict, kind: str) -> list[dict]:
    return [e for e in out["entries"] if e["kind"] == kind]


def test_the_parse_records_the_line_of_each_block_past_comments_and_heredocs():
    text = (
        "/* two\n   lines */\nlocals {\n  doc = <<-EOT\n    a {\n    b\n  EOT\n}\n"
        'module "api" {\n  source = "./modules/api"\n}\n' + LAMBDA_TF
    )
    raw = ADAPTER.parse("main.tf", text.encode())
    assert raw["mods"] == [["api", "./modules/api", 9]]
    [row] = raw["lambdas"]
    assert row[3:] == [19, "aws_lambda_function.router", "python"]
    assert ADAPTER.valid(raw)
    old = {**raw, "mods": [["api", "./modules/api"]]}  # the shape before lines: parsed again
    assert not ADAPTER.valid(old)


def test_a_lambda_terraform_deploys_is_an_entry_that_reaches_its_handlers_sinks(roots: Path):
    repo = _repo(roots / "app", {"infra/lambda.tf": LAMBDA_TF, "src/router/app/main.py": HANDLER})
    out = surface_tool.answer(str(repo))
    [entry] = _entries(out, "lambda")  # one function, one entry: not also by its signature
    assert (entry["path"], entry["line"]) == ("infra/lambda.tf", 8)
    assert entry["name"] == "aws_lambda_function.router" and entry["handler"] == "lambda_handler"
    assert entry["resolved"] is True
    [reach] = entry["reach"]
    assert (reach["sink"], reach["path"], reach["symbol"]) == (
        "subprocess.run",
        "src/router/app/main.py",
        "work",
    )


def test_a_handler_nothing_in_terraform_names_keeps_its_signature_entry(roots: Path):
    files = {"infra/lambda.tf": LAMBDA_TF, "src/router/app/main.py": HANDLER}
    files["src/other/handler.py"] = HANDLER
    repo = _repo(roots / "app", files)
    found = {(e["path"], e["label"]) for e in _entries(surface_tool.answer(str(repo)), "lambda")}
    assert found == {
        ("infra/lambda.tf", "terraform.lambda"),
        ("src/other/handler.py", "aws.lambda"),
    }


def test_a_lambda_whose_handler_is_not_found_is_listed_unresolved(roots: Path):
    go = (
        'resource "aws_lambda_function" "fast" {\n  handler = "bootstrap"\n  runtime = "go1.x"\n}\n'
    )
    repo = _repo(roots / "app", {"infra/lambda.tf": LAMBDA_TF + go, "README.md": "x\n"})
    out = surface_tool.answer(str(repo))
    assert {e["name"]: e["resolved"] for e in _entries(out, "lambda")} == {
        "aws_lambda_function.router": False,  # its Python file is not in the repo
        "aws_lambda_function.fast": False,  # a runtime with no handler definition to name
    }
    assert out["totals"]["unresolved"] == 2


NODE_TF = """\
module "api" {
  source      = "terraform-aws-modules/lambda/aws"
  handler     = "src/index.handler"
  runtime     = "nodejs20.x"
  source_path = "${path.module}/fn"
}
"""
NODE = (
    'import { execSync } from "child_process";\n\n'
    'export const handler = async (event) => {\n  return execSync("true");\n};\n'
)


def test_a_node_lambda_is_an_entry_too_and_its_file_leans_on_the_terraform(roots: Path):
    repo = _repo(roots / "app", {"infra/api.tf": NODE_TF, "infra/fn/src/index.ts": NODE})
    out = surface_tool.answer(str(repo))
    [entry] = _entries(out, "lambda")
    assert entry["name"] == "module.api" and entry["resolved"] is True
    assert [r["sink"] for r in entry["reach"]] == ["child_process.execSync"]
    from gingugu_xray.extract import extract

    assert ("infra/api.tf", "infra/fn/src/index.ts") in {
        (e.src, e.dst) for e in extract(repo).edges
    }


ROOT_TF = 'module "workers" {\n  source = "../modules/workers"\n}\n'
MIDDLE_TF = 'module "inner" {\n  source = "./inner"\n}\n'
PLAIN_TF = 'module "tags" {\n  source = "../modules/tags"\n}\n'


def test_a_module_block_reaches_what_its_module_deploys_through_local_modules(roots: Path):
    inner = LAMBDA_TF.replace("/../src/router", "/code")
    repo = _repo(
        roots / "app",
        {
            "live/main.tf": ROOT_TF + PLAIN_TF,
            "modules/workers/main.tf": MIDDLE_TF,
            "modules/workers/inner/lambda.tf": inner,
            "modules/workers/inner/code/app/main.py": HANDLER,
            "modules/tags/main.tf": 'variable "x" {}\n',
        },
    )
    out = surface_tool.answer(str(repo))
    [block] = _entries(out, "iac")  # the one that deploys something; "tags" deploys nothing
    assert (block["name"], block["path"], block["line"]) == ("module.workers", "live/main.tf", 1)
    [reach] = block["reach"]
    assert reach["sink"] == "subprocess.run" and reach["hops"] == 4
    assert reach["via"] == [
        "module.workers",
        "module.inner",
        "aws_lambda_function.router",
        "lambda_handler",
        "work",
    ]
    assert [e["name"] for e in _entries(out, "lambda")] == ["aws_lambda_function.router"]
