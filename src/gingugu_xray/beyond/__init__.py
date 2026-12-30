"""Following a reference out of a checkout: one reader per language.

``surface_beyond`` follows a call that leaves the repo into the dependency: the
copy the repo has installed (``installed.py``), else the sibling checkout that
is that project (``siblings.py``). Everything it needs to know about a language sits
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
Rust        ``acme_lib.util`` (dotted)     ``go``, ``Client.new``
=========== ============================== =====================

Which package a spec belongs to, and whether the calling checkout declares it,
is asked of the reader (``package``, ``declares``). For the code languages both
are ``dep_scan``'s answer, the same rule the dependency map uses (``Declaring``);
a language whose reference is its own declaration (a Terraform module source)
answers for itself.

``name`` may be ``symbols_out.OPAQUE`` (``?``): the call lands in that package but
the linker cannot say what in it is called. ``locate`` finds nothing for it, so
it is counted and never followed. A linker hands one over rather than drop a
call it knows leaves the repo.

A reader may also offer two optional methods, used when present:
``also_declared(root)`` adds declarations the manifests' plain reading misses
(a Go ``replace``, a ``go.work``), and ``group(package)`` names what ``followed``
lists a package under (a Go module holds many import paths).

A reader may also offer ``redirect(root, sym, package, spec, name)``: when the name
is one the checkout only passes on from another package (a Rust facade's ``pub use
other::f``), the ``(spec, name)`` it really is there (``beyond/redirect.py``).

Adding a language: write a module here with a ``READER``, list it in
``_registry``, make its linker call ``Collector.leave``, and add its manifest
to ``siblings.MANIFESTS`` if ``dep_scan`` does not already read it.
"""

from __future__ import annotations

from pathlib import Path
from typing import Protocol

from .. import dep_scan
from ..symbols import Symbols
from ..symbols_model import Node

# Per-map scratch for readers (a module map, a parsed manifest): keyed by the reader,
# cleared by ``surface_beyond.read`` before and after each map.
memo: dict = {}


class Reader(Protocol):
    lang: str  # the adapter's name: "python", "go", "typescript", "rust", "terraform"
    extensions: tuple[str, ...]  # the source files whose out-calls this reader follows

    def package(self, spec: str) -> str | None:
        """The package ``spec`` belongs to, or None when it names none (the
        standard library, a relative import)."""
        ...

    def declares(self, declared: list, package: str) -> str | None:
        """The name under which a checkout whose manifests declare ``declared``
        (``siblings.declared``) depends on ``package``; None when it does not."""
        ...

    def identity(self, root: Path) -> str | list[str] | None:
        """The project the checkout at ``root`` says it is, spelled so that it
        equals ``same`` of the name a dependent declares; None when it says none.
        Several names when it can be meant in several ways (a Terraform module's
        repo by its origin, or by its folder from a relative source)."""
        ...

    def same(self, declared: str) -> str:
        """A declared dependency name in the spelling ``identity`` uses."""
        ...

    def holds(self, root: Path, package: str) -> bool:
        """Whether ``root`` really contains ``package`` (files, not just a name)."""
        ...

    def locate(
        self, root: Path, sym: Symbols, package: str, spec: str, name: str
    ) -> list[Node] | None:
        """The definitions ``(path, qual)`` in ``sym`` that ``spec``/``name`` starts:
        one for a function, several for a reference that runs several (a module
        that deploys handlers, an interface's implementers), an empty list when it
        names no definition there (counted unresolved), and None when it turns out
        not to be a call at all (a Go type conversion): neither followed nor counted.
        ``sym.aliases`` carries what a module re-exports and what a class inherits."""
        ...

    def shown(self, spec: str, name: str) -> str:
        """The call as a reader of that language would write it."""
        ...


class Declaring:
    """``package`` and ``declares`` for a language the dependency map reads."""

    lang: str

    def package(self, spec: str) -> str | None:
        return dep_scan.import_package(self.lang, spec)

    def declares(self, declared: list, package: str) -> str | None:
        found = dep_scan.match(self.lang, package, declared)
        return found.name if found else None


def _registry() -> tuple[Reader, ...]:
    from . import go, python, rust, terraform, typescript

    return (python.READER, go.READER, typescript.READER, terraform.READER, rust.READER)


READERS: tuple[Reader, ...] = _registry()


def for_path(path: str) -> Reader | None:
    """The reader for the language of the file an out-call sits in."""
    return next((r for r in READERS if path.endswith(r.extensions)), None)
