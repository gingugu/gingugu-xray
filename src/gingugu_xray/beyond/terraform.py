"""Terraform: a ``module`` block whose source is another checkout.

A module source is its own declaration: nothing else in the repo says "this
stack depends on that repo". So this reader answers ``package`` and ``declares``
itself, where the code languages ask the dependency map.

=============================================  ==================================
source (``spec``, as ``terraform_surface`` keeps it)  package
=============================================  ==================================
``git::https://github.com/acme/infra.git//modules/x?ref=v1``  ``github.com/acme/infra//modules/x``
``git@github.com:acme/infra.git``              ``github.com/acme/infra``
``../infra/modules/x`` (path from the repo root)   ``../infra//modules/x``
a registry address, a URL, anything else       the source itself
=============================================  ==================================

The part before ``//`` is who must provide it: for a git source the one sibling
whose origin is that host, owner and name; for a relative source the folder of
that name beside the calling checkout (``direct``), and no other. The part after is the directory
inside it, which must hold ``.tf`` files. A registry or URL source equals no
checkout's identity, so it is never followed and always counted.

Following a module means starting at everything its directory declares in the
sibling's own graph (``terraform_surface``): its Lambdas, and through its module
blocks the Lambdas of its local modules and whatever *it* sources from further
checkouts. A ``?ref=`` is not checked against the sibling's working tree.
"""

from __future__ import annotations

import posixpath
import re
from pathlib import Path

from .. import repo_id
from ..links.mentions_sink import repo_from_url
from ..symbols import Symbols
from ..symbols_model import Node
from . import siblings

_GIT_FORMS = ("git::", "git@", "github.com/")
_UP = "../"
MAX_CONFIG_LINES = 2000


def _split(package: str) -> tuple[str, str]:
    head, _, sub = package.partition("//")
    return head, sub.strip("/")


def _host(url: str) -> str | None:
    """The host a git URL names: ``https://h/o/n``, ``git@h:o/n``, ``h/o/n``."""
    rest = url.rpartition("://")[2]
    head = rest.partition("/")[0].rpartition("@")[2]
    host = head.partition(":")[0].lower()
    return host if re.fullmatch(r"[a-z0-9][a-z0-9.-]{0,252}", host) else None


def _repo(url: str) -> str | None:
    """``host/owner/name`` of a git URL: who it means, host included, so a clone
    whose origin is some other host's ``owner/name`` is not that repo."""
    host, repo = _host(url), repo_from_url(url)
    return f"{host}/{repo}" if host and repo else None


def _git(spec: str) -> tuple[str, str] | None:
    """(host/owner/name, subdir) of a git module source, else None."""
    if not spec.startswith(_GIT_FORMS):
        return None
    url = spec.removeprefix("git::").partition("?")[0]
    scheme, sep, rest = url.rpartition("://")
    rest, _, sub = rest.partition("//")
    repo = _repo(f"{scheme}{sep}{rest}")
    return (repo, sub.strip("/")) if repo else None


def _origin(root: Path) -> str | None:
    """``host/owner/name`` from the checkout's own ``.git/config``, read as a file, line
    by line: no git is run for a sibling that is only being asked who it is, and no
    pattern is run over text it controls."""
    if (root / ".git").is_symlink():
        return None
    data = siblings.read(root / ".git" / "config")
    inside = False
    for line in (data or b"").decode("utf-8", "replace").splitlines()[:MAX_CONFIG_LINES]:
        line = line.strip()
        if line.startswith("["):
            inside = line.replace(" ", "") == '[remote"origin"]'
        elif inside and line.replace(" ", "").startswith("url="):
            return _repo(line.partition("=")[2].strip())
    return None


class TerraformReader:
    lang = "terraform"
    extensions = (".tf",)

    def package(self, spec: str) -> str | None:
        git = _git(spec)
        if git is not None:
            return git[0] + (f"//{git[1]}" if git[1] else "")
        parts = spec.split("/")
        if spec.startswith(_UP) and len(parts) > 1 and parts[1] not in ("..", ""):
            sub = "/".join(parts[2:])
            return f"{_UP}{parts[1]}" + (f"//{sub}" if sub else "")
        return spec  # a registry address or a URL: nobody's identity, so never followed

    def declares(self, declared: list, package: str) -> str | None:
        return package  # the source is the declaration

    def identity(self, root: Path) -> str | None:
        """Who a git source means: the checkout whose origin is that host, owner and
        name. A checkout with no origin is nobody a git source can mean."""
        return _origin(root)

    def direct(self, caller: Path, package: str) -> Path | None:
        """The folder a relative source names, beside the calling checkout: a path,
        not a name, so a same-named folder somewhere else is not it."""
        head = _split(package)[0]
        if not head.startswith(_UP) or "/" in head[len(_UP) :]:
            return None
        return caller.parent / head[len(_UP) :]

    def same(self, declared: str) -> str:
        head = _split(declared)[0]
        return head if head.startswith(_UP) else head.lower()

    def holds(self, root: Path, package: str) -> bool:
        sub = _split(package)[1]
        if ".." in sub.split("/"):
            return False
        folder = root / sub if sub else root
        return siblings.any_file(*(p for p in repo_id.entries(folder) if p.name.endswith(".tf")))

    def locate(self, root: Path, sym: Symbols, package: str, spec: str, name: str) -> list[Node]:
        sub = _split(package)[1]
        return [
            (path, qual)
            for path in sorted(sym.defs)
            if path.endswith(".tf") and posixpath.dirname(path) == sub
            for qual in sym.defs[path]
        ]

    def shown(self, spec: str, name: str) -> str:
        return f"module.{name} ({spec})" if name else spec


READER = TerraformReader()
