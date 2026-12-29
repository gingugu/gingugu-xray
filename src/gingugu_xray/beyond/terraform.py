"""Terraform: a ``module`` block whose source is another checkout.

A module source is its own declaration: nothing else in the repo says "this
stack depends on that repo". So this reader answers ``package`` and ``declares``
itself, where the code languages ask the dependency map.

=============================================  ==================================
source (``spec``, as ``terraform_surface`` keeps it)  package
=============================================  ==================================
``git::https://github.com/acme/infra.git//modules/x?ref=v1``  ``acme/infra//modules/x``
``git@github.com:acme/infra.git``              ``acme/infra``
``../infra/modules/x`` (path from the repo root)   ``../infra//modules/x``
a registry address, a URL, anything else       the source itself
=============================================  ==================================

The part before ``//`` is who must provide it: for a git source the sibling whose
origin is that ``owner/name`` (its folder name when it has no origin), for a
relative source the sibling folder of that name. The part after is the directory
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
_ORIGIN = re.compile(r'^\s*\[remote\s+"origin"\]\s*$(.*?)(?=^\s*\[|\Z)', re.M | re.S)
_URL = re.compile(r"^\s*url\s*=\s*(\S+)\s*$", re.M)
_UP = "../"


def _split(package: str) -> tuple[str, str]:
    head, _, sub = package.partition("//")
    return head, sub.strip("/")


def _git(spec: str) -> tuple[str, str] | None:
    """(owner/name, subdir) of a git module source, else None."""
    if not spec.startswith(_GIT_FORMS):
        return None
    url = spec.removeprefix("git::").partition("?")[0]
    scheme, sep, rest = url.rpartition("://")
    rest, _, sub = rest.partition("//")
    repo = repo_from_url(f"{scheme}{sep}{rest}")
    return (repo, sub.strip("/")) if repo else None


def _origin(root: Path) -> str | None:
    """``owner/name`` from the checkout's own ``.git/config``, read as a file: no git
    is run for a sibling that is only being asked who it is."""
    data = siblings.read(root / ".git" / "config")
    section = _ORIGIN.search(data.decode("utf-8", "replace")) if data else None
    url = _URL.search(section.group(1)) if section else None
    return repo_id.normalize(url.group(1)) if url else None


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

    def identity(self, root: Path) -> list[str]:
        """Who a git source means (the origin, else the folder name, as ``repo_id.of``)
        and who a relative source means (the folder)."""
        folder = root.name.lower()
        named = _origin(root) or (folder if repo_id.valid(folder) else None)
        return [n for n in (named, f"{_UP}{root.name}") if n]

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
