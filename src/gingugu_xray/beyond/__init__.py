"""Following a reference out of a checkout: one reader per language.

``surface_beyond`` follows a call that leaves the repo into the sibling checkout
that provides the package. Everything it needs to know about a language sits
behind a :class:`Reader`; the follower itself knows none of them.

An out-call is recorded by the language's linker as ``(path, caller, spec, name,
line)`` (``Symbols.outs``). ``spec`` is the import as the language writes it and
``name`` the item taken from it:

=========== ============================== =====================
language    spec                           name
=========== ============================== =====================
Python      ``pkg.mod.fn`` (whole dotted)  ``""``
Go          ``github.com/acme/lib/util``   ``Do``
TS / JS     ``@acme/lib/sub``              ``doIt`` or ``default``
=========== ============================== =====================

Which package a spec belongs to, and whether the calling checkout declares it,
is ``dep_scan``'s job for every language (``import_package``, ``declared``,
``match``): the same rule the dependency map uses.

Adding a language: write a module here with a ``READER``, list it in
``_registry``, make its linker call ``Collector.leave``, and add its manifest
to ``siblings.MANIFESTS`` if ``dep_scan`` does not already read it.
"""

from __future__ import annotations

from pathlib import Path
from typing import Protocol

from ..symbols import Symbols
from ..symbols_model import Node


class Reader(Protocol):
    lang: str  # ``dep_scan``'s language key: "python", "go", "typescript"
    extensions: tuple[str, ...]  # the source files whose out-calls this reader follows

    def identity(self, root: Path) -> str | None:
        """The project the checkout at ``root`` says it is, spelled so that it
        equals ``same`` of the name a dependent declares; None when it says none."""
        ...

    def same(self, declared: str) -> str:
        """A declared dependency name in the spelling ``identity`` uses."""
        ...

    def holds(self, root: Path, package: str) -> bool:
        """Whether ``root`` really contains ``package`` (files, not just a name)."""
        ...

    def locate(self, root: Path, sym: Symbols, package: str, spec: str, name: str) -> Node | None:
        """The definition ``(path, qual)`` in ``sym`` that ``spec``/``name`` refers
        to, or None when it is not a definition there. ``sym.aliases`` carries what
        a module re-exports and what a class inherits."""
        ...

    def shown(self, spec: str, name: str) -> str:
        """The call as a reader of that language would write it."""
        ...


def _registry() -> tuple[Reader, ...]:
    from . import python

    return (python.READER,)


READERS: tuple[Reader, ...] = _registry()


def for_path(path: str) -> Reader | None:
    """The reader for the language of the file an out-call sits in."""
    return next((r for r in READERS if path.endswith(r.extensions)), None)
