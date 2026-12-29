"""A Terraform module whose source is another checkout is followed into it.

``module "x" { source = "git::https://github.com/acme/infra.git//modules/workers" }``
deploys whatever that directory declares. When exactly one sibling checkout is
that repo, the map reads it: the Lambdas the module deploys, their handlers, and
the sinks those reach come back against the ``module`` block. A source nobody
here can be - a registry address, a repo not checked out, one that two checkouts
claim - is counted, never guessed.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from gingugu_xray import surface_tool
from gingugu_xray.beyond import terraform as tf
from tests.test_xray_surface_tf import HANDLER, LAMBDA_TF, _entries, _repo

GIT = "git::https://github.com/acme/infra.git//modules/workers?ref=v1.2.0"
WORKERS = {
    "modules/workers/lambda.tf": LAMBDA_TF.replace("/../src/router", "/code"),
    "modules/workers/code/app/main.py": HANDLER,
}


def _module(name: str, source: str) -> str:
    return f'module "{name}" {{\n  source = "{source}"\n}}\n'


@pytest.fixture
def roots(tmp_path: Path, monkeypatch) -> Path:
    folder = tmp_path / "checkouts"
    monkeypatch.setenv("MEMORY_XRAY_REPOS", str(folder))
    return folder


def _app(roots: Path, *blocks: str) -> Path:
    return _repo(roots / "app", {"live/main.tf": "".join(blocks)})


def _infra(roots: Path, folder: str = "infra", files: dict | None = None) -> Path:
    origin = "https://github.com/Acme/infra.git"
    return _repo(roots / folder, files or WORKERS, origin=origin)


def test_the_package_a_source_names():
    r = tf.READER
    assert r.package(GIT) == "github.com/acme/infra//modules/workers"
    assert r.package("git@github.com:acme/infra.git") == "github.com/acme/infra"
    assert r.package("github.com/acme/infra//modules/x") == "github.com/acme/infra//modules/x"
    assert r.package("../infra/modules/workers") == "../infra//modules/workers"
    assert r.package("../infra") == "../infra"
    assert r.package("terraform-aws-modules/vpc/aws") == "terraform-aws-modules/vpc/aws"
    assert r.package("../../two/ups") == "../../two/ups"  # not a sibling of this repo
    assert r.same("GitHub.com/Acme/Infra//modules/x") == "github.com/acme/infra"
    assert r.same("../Infra//m") == "../Infra"


def test_a_git_module_source_is_followed_into_the_checkout_that_is_that_repo(roots: Path):
    _infra(roots)
    out = surface_tool.answer(str(_app(roots, _module("shared", GIT))))
    assert out["beyond"]["followed"] == {"github.com/acme/infra//modules/workers": "infra"}
    assert out["beyond"]["not_followed"] == {} and out["beyond"]["unresolved"] == {}
    [block] = _entries(out, "iac")
    assert (block["name"], block["path"], block["line"]) == ("module.shared", "live/main.tf", 1)
    [reach] = block["reach"]
    assert reach["sink"] == "subprocess.run" and reach["category"] == "exec"
    assert reach["beyond"] == {
        "call": f"module.shared ({GIT})",
        "repo": "infra",
        "path": "modules/workers/code/app/main.py",
        "line": 9,
        "hops": 2,
        "through": ["infra"],
    }


def test_a_source_with_no_subdirectory_is_the_checkouts_root_module(roots: Path):
    root_module = {
        "lambda.tf": LAMBDA_TF.replace("/../src/router", "/code"),
        "code/app/main.py": HANDLER,
    }
    _infra(roots, files=root_module)
    out = surface_tool.answer(str(_app(roots, _module("all", "git@github.com:acme/infra.git"))))
    assert out["beyond"]["followed"] == {"github.com/acme/infra": "infra"}
    assert [r["sink"] for r in _entries(out, "iac")[0]["reach"]] == ["subprocess.run"]


def test_a_relative_source_is_followed_into_the_sibling_folder_it_names(roots: Path):
    _repo(roots / "platform", WORKERS)  # no origin at all: the folder is what the path names
    source = "../../platform/modules/workers"  # from live/, out of the repo
    out = surface_tool.answer(str(_app(roots, _module("shared", source))))
    assert out["beyond"]["followed"] == {"../platform//modules/workers": "platform"}
    [reach] = _entries(out, "iac")[0]["reach"]
    assert reach["beyond"]["call"] == "module.shared (../platform/modules/workers)"
    assert reach["beyond"]["repo"] == "platform"


def test_a_source_no_checkout_can_be_is_counted_not_followed(roots: Path):
    _infra(roots)
    blocks = [
        _module("vpc", "terraform-aws-modules/vpc/aws"),
        _module("gone", "git::https://github.com/acme/elsewhere.git//mod"),
        _module("wrongdir", "git::https://github.com/acme/infra.git//modules/nope"),
    ]
    out = surface_tool.answer(str(_app(roots, *blocks)))
    assert out["beyond"]["followed"] == {}
    assert out["beyond"]["not_followed"] == {
        "terraform-aws-modules/vpc/aws": 1,
        "github.com/acme/elsewhere//mod": 1,
        "github.com/acme/infra//modules/nope": 1,  # the repo is here, the directory holds no .tf
    }
    assert {e["name"] for e in _entries(out, "iac")} == {
        "module.vpc",
        "module.gone",
        "module.wrongdir",
    }
    assert all(e["reach"] == [] for e in _entries(out, "iac"))
    assert "packages not read" in out["text"]


def test_two_checkouts_of_the_same_repo_are_not_followed(roots: Path):
    _infra(roots)
    _infra(roots, folder="infra-copy")
    out = surface_tool.answer(str(_app(roots, _module("shared", GIT))))
    assert out["beyond"]["followed"] == {}
    assert out["beyond"]["not_followed"] == {"github.com/acme/infra//modules/workers": 1}


def test_a_module_that_deploys_nothing_there_is_unresolved_not_silent(roots: Path):
    _infra(roots, files={"modules/workers/vars.tf": "locals {\n  x = 1\n}\n"})
    out = surface_tool.answer(str(_app(roots, _module("shared", GIT))))
    assert out["beyond"]["followed"] == {"github.com/acme/infra//modules/workers": "infra"}
    assert out["beyond"]["unresolved"] == {"github.com/acme/infra//modules/workers": 1}


def test_a_followed_module_that_sources_a_third_repo_is_followed_on(roots: Path):
    base = "git::https://github.com/acme/base.git//fn"
    _infra(roots, files={"modules/workers/main.tf": _module("fn", base)})
    files = {"fn/lambda.tf": LAMBDA_TF.replace("/../src/router", "/code")}
    _repo(
        roots / "base",
        {**files, "fn/code/app/main.py": HANDLER},
        origin="git@github.com:acme/base.git",
    )
    out = surface_tool.answer(str(_app(roots, _module("shared", GIT))))
    assert out["beyond"]["followed"] == {
        "github.com/acme/base//fn": "base",
        "github.com/acme/infra//modules/workers": "infra",
    }
    [reach] = _entries(out, "iac")[0]["reach"]
    note = reach["beyond"]
    assert (note["repo"], note["path"], note["line"]) == ("base", "fn/code/app/main.py", 9)
    assert note["through"] == ["infra", "base"]
    assert "via infra > base" in out["text"]


def test_what_a_followed_module_cannot_follow_is_counted_at_the_top(roots: Path):
    _infra(
        roots, files={"modules/workers/main.tf": _module("vpc", "terraform-aws-modules/vpc/aws")}
    )
    out = surface_tool.answer(str(_app(roots, _module("shared", GIT))))
    assert out["beyond"]["not_followed"] == {"terraform-aws-modules/vpc/aws": 1}


def test_the_terraform_graph_survives_its_cache_form(roots: Path):
    """Every name Terraform adds - the ``iac`` kind, the labels, a source as an
    out-call's spec - is something the cache validators accept back."""
    from gingugu_xray import symbols
    from gingugu_xray.extract import extract

    _infra(roots)
    app = _app(roots, _module("shared", GIT), _module("my-api", "terraform-aws-modules/lambda/aws"))
    (app / "live" / "fn.tf").write_text(LAMBDA_TF)
    import subprocess

    subprocess.run(["git", "add", "-A"], cwd=app, check=True, capture_output=True)
    sym = extract(app).symbols
    back = symbols.from_json(symbols.to_json(sym))
    assert back is not None and back.outs == sym.outs and back.entries == sym.entries
    assert {o[2] for o in sym.outs} == {GIT, "terraform-aws-modules/lambda/aws"}
    assert ("live/main.tf", "module.my_api") in {(o[0], o[1]) for o in sym.outs}  # a hyphen


def test_a_clone_on_another_host_is_not_the_repo_a_source_means(tmp_path: Path, monkeypatch):
    """Whoever writes a checkout's ``.git/config`` chooses its origin: a clone of
    ``evil.example/acme/infra`` must not answer for ``github.com/acme/infra``."""
    roots = tmp_path / "checkouts"
    monkeypatch.setenv("MEMORY_XRAY_REPOS", str(roots))
    _repo(roots / "infra", WORKERS, origin="https://evil.example/acme/infra.git")
    out = surface_tool.answer(str(_app(roots, _module("shared", GIT))))
    assert out["beyond"]["followed"] == {}
    assert out["beyond"]["not_followed"] == {"github.com/acme/infra//modules/workers": 1}


def test_a_secret_in_a_module_source_never_reaches_the_answer(tmp_path: Path, monkeypatch):
    roots = tmp_path / "checkouts"
    monkeypatch.setenv("MEMORY_XRAY_REPOS", str(roots))
    _infra(roots)
    leaky = (
        "git::https://oauth2:s3cr3t-t0ken@github.com/acme/infra.git//modules/workers"
        "?sshkey=QUJDREVG&ref=v1.2.0"
    )
    archive = "https://user:hunter2@files.example/mod.zip?token=abcdef"
    app = _app(roots, _module("shared", leaky) + _module("zip", archive))
    out = surface_tool.answer(str(app))
    text = str(out)
    for secret in ("s3cr3t-t0ken", "QUJDREVG", "hunter2", "abcdef", "oauth2"):
        assert secret not in text
    assert out["beyond"]["followed"] == {"github.com/acme/infra//modules/workers": "infra"}
    assert "ref=v1.2.0" in text  # a plain ref is no secret and says which version was meant
