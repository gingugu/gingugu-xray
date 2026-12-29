"""Rust: parsed with tree-sitter, placed through ``Cargo.toml``; imports name modules.

A Rust file belongs to one crate and sits at one module path in it
(``rust_modules``). The graph has file nodes only: ``mod x;`` points at the file
it declares, and each ``use`` points at the file of the module it reaches - in
this crate, or in another crate of the repo by its import name. A ``use`` of
anything else (the standard library, a dependency) is counted external; a
``mod`` with no file behind it is counted unresolved.

The adapter gets bytes only and never runs ``cargo`` or ``rustc``.
"""

from __future__ import annotations

from ..model import Edge, FileInfo, LangResult
from . import rust_cargo, rust_modules, rust_symbols, rust_symbols_walk, rust_valid, rust_walk
from .symbols_guard import contained

MAX_MANIFESTS = 2000  # `Cargo.toml` files read for one repo

_PARSER = None


def _parser():
    """Built once; tree-sitter loads only for a repo that holds Rust."""
    global _PARSER
    if _PARSER is None:
        import tree_sitter as ts
        import tree_sitter_rust as tsr

        _PARSER = ts.Parser(ts.Language(tsr.language()))
    return _PARSER


def is_test(path: str) -> bool:
    """A Rust test file, by Cargo's layout. ``is_test`` sees a path alone, so it reads
    the layout from it: a package's ``tests`` and ``benches`` directories sit beside
    its ``src``, never inside it, so those names count only above any ``src``. Inside
    ``src`` a test is what the convention names one: ``tests.rs``, a ``tests``
    module's folder, ``*_test.rs`` and ``*_tests.rs`` (a ``benches`` folder there is
    an ordinary module). An inline ``#[cfg(test)] mod`` is part of its source file."""
    parts = path.split("/")
    folders, name = parts[:-1], parts[-1]
    above = folders[: folders.index("src")] if "src" in folders else folders
    return (
        "tests" in above
        or "benches" in above
        or "tests" in folders  # under src: the folder of a `mod tests;`
        or name == "tests.rs"
        or name.endswith(("_test.rs", "_tests.rs"))
    )


class RustAdapter:
    name = "rust"
    extensions = (".rs",)
    manifests = ("Cargo.toml",)

    def parse(self, rel: str, data: bytes) -> dict:
        """What the bytes alone say; ``rel`` is unused (the answer is cached by content)."""
        root = _parser().parse(data).root_node
        return {
            **rust_walk.modules(root),
            "err": root.has_error,
            "sym": rust_symbols_walk.walk(root),
        }

    @staticmethod
    def valid(raw: object) -> bool:
        return rust_valid.valid(raw)

    def extract(self, sources: dict[str, bytes], manifests: dict[str, bytes]) -> LangResult:
        return self.link({rel: self.parse(rel, data) for rel, data in sources.items()}, manifests)

    def link(self, raws: dict[str, dict], manifests: dict[str, bytes]) -> LangResult:
        out = LangResult()
        files = set(raws)
        packages, shared, ordered = [], {}, sorted(files)
        # the nearest manifests first, should a repo carry more than are read
        nearest = sorted(manifests, key=lambda m: (m.count("/"), m))
        out.skipped += [(m, "too many manifests") for m in nearest[MAX_MANIFESTS:]]
        for mpath in nearest[:MAX_MANIFESTS]:
            ours = rust_cargo.workspace_paths(mpath, manifests[mpath])
            if ours is not None:
                shared[mpath.rpartition("/")[0]] = ours
            pkg = rust_cargo.read(mpath, manifests[mpath], files, ordered)
            if pkg is not None:
                packages.append(pkg)
            elif not rust_cargo.is_workspace(manifests[mpath]):
                out.skipped.append((mpath, "malformed"))
        tree = rust_modules.place(raws, packages, shared)
        entries = {r for p in tree.built for r in (p.lib, *p.programs) if r}
        for rel, raw in raws.items():
            if raw["err"]:
                out.parse_errors.append(rel)
            entry = rel in entries or (raw["main"] and tree.crate[rel] == rel)
            out.files.append(FileInfo(rel, is_test(rel), bool(entry), self.name))
        dsts: dict[tuple[str, str], Edge] = {}
        for src, dst in tree.edges:
            dsts.setdefault((src, dst), Edge(src, dst, "module", True))
        out.unresolved += tree.missing
        for rel, raw in raws.items():
            for inline, path, _alias, _glob, _vis in raw["uses"]:
                found = rust_modules.resolve(tree, rel, inline, path)
                if found is None:
                    out.unresolved += 1
                elif found[0] == "ext":
                    out.external += 1
                elif found[1] != rel:
                    dsts.setdefault((rel, found[1]), Edge(rel, found[1], "module", True))
        out.edges.extend(dsts.values())
        out.symbols = contained(self.name, rust_symbols.link, raws, tree)
        return out


ADAPTER = RustAdapter()
