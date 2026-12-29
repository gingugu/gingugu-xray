"""Terraform in the symbol graph: what a stack deploys, as entry points.

Terraform has no calls, but it decides what runs: a Lambda function's handler is
code the cloud calls, and a ``module`` block deploys whatever its directory
declares. Two steps, because a handler is a definition in another language's graph:

``build`` (the adapter, ``.tf`` files alone)
    - a definition per ``module`` block (``module.<name>``) and per Lambda
      (``aws_lambda_function.<name>``), at the block's line, in the ``.tf`` file;
    - an edge from a module block with a local source to every definition in the
      files of that directory, so a block reaches what its module deploys, through
      however many local modules;
    - an out-call (``Symbols.outs``) for a module block whose source leaves the
      repo: a git, registry or URL source as written, a relative one as its path
      from the repo root (``../other/modules/x``). ``beyond.terraform`` follows it;
    - an entry (kind ``iac``) for a module block of a root module that deploys a
      Lambda somewhere below it or leaves the repo. A block that is itself a
      Lambda (a Lambda module with a ``handler``) is the Lambda entry instead;
    - one ``Deploy`` per Lambda row, deferred.

``settle`` (``extract``, once every language has landed)
    - finds the file a ``Deploy`` names (a literal path, or the one file ending
      ``<zip stem>/<module>``; a Node module by trying its extensions) and the
      handler definition in it;
    - adds the entry (kind ``lambda``, at the ``.tf`` block, named by its Terraform
      address) that starts at that definition, and the edge from the Lambda's own
      ``.tf`` definition to it;
    - drops the entry the Python walk made for the same handler by its
      ``(event, context)`` signature: one function, one entry, and the one that
      says what deploys it wins. A handler nothing in Terraform names keeps its
      signature entry;
    - a Lambda whose handler is not found (or whose runtime X-ray cannot read a
      handler string for) stays an entry with no start: listed, counted unresolved.
"""

from __future__ import annotations

import posixpath
import re
from collections.abc import Callable
from dataclasses import dataclass

from .. import surface_route as sr
from ..model import Edge
from ..symbols import Symbols
from ..symbols_model import Entry, Node
from ..symbols_shape import is_qual
from . import terraform_lambda as tl

LAMBDA_LABEL = "terraform.lambda"
MODULE_LABEL = "terraform.module"
SIGNATURE_LABEL = "aws.lambda"  # surface_lambda_py.LABEL: a handler found by its signature
LAMBDA, IAC = "lambda", "iac"
NODE_EXTS = (".ts", ".tsx", ".mts", ".js", ".mjs", ".cjs", ".jsx")
SUFFIX = "**/"
MAX_SPEC = 300
_LOCAL = ("./", "../")
_SPEC = re.compile(r"[A-Za-z0-9_@.][A-Za-z0-9_.@/+~:?=&%-]*")  # symbols_check._SPEC
_ITEM = re.compile(r"[A-Za-z_]\w{0,199}")
_REF = re.compile(r"ref=[A-Za-z0-9._/+-]{1,200}")
MAX_MODULE_EDGES = 20_000  # module block -> definition edges for one repo
MAX_MODULE_OUTS = 20_000  # module sources that leave the repo (surface_link.MAX_OUTS)


@dataclass(frozen=True)
class Deploy:
    tf: str  # the .tf file
    start: str  # the Lambda's own definition there
    line: int
    address: str  # aws_lambda_function.router, module.api
    target: str | None  # the code file, a ``**/`` suffix, a Node path with no extension
    fn: str  # the handler's name in that file
    family: str  # terraform_lambda.PYTHON | NODE | OTHER


def qual(address: str) -> str:
    """A Terraform address as a qualified name: ``module.my-api`` -> ``module.my_api``."""
    parts = [re.sub(r"\W", "_", p) or "_" for p in address.split(".")]
    return ".".join(p if not p[0].isdigit() else f"_{p}" for p in parts)


def clean(source: str) -> str:
    """A module source with nothing secret left in it. A source can carry a token
    (``https://user:token@host/...``) or a key (``?sshkey=...``, ``?aws_access_key_secret=``),
    and the spec is cached and printed to an agent: the user part and every query
    parameter but a plain ``ref`` are dropped here, before either."""
    head, _, query = source.partition("?")
    ref = next((p for p in query.split("&") if _REF.fullmatch(p)), "")
    scheme, sep, rest = head.rpartition("://")
    host, slash, tail = rest.partition("/")
    if sep and "@" in host:
        rest = host.rpartition("@")[2] + slash + tail  # user[:password]@ goes
    elif not sep and "@" in rest.partition("/")[0]:
        # scp style (``git::user@host:o/r``): only the git user is no secret
        forced, colons, plain = rest.rpartition("::")
        plain = plain if plain.startswith("git@") else "git@" + plain.partition("@")[2]
        rest = f"{forced}{colons}{plain}"
    return f"{scheme}{sep}{rest}" + (f"?{ref}" if ref else "")


def _source_out(d: str, source: str, target: Callable) -> str | None:
    """The spec of a module source that leaves the repo; None for one that stays."""
    if source.startswith(_LOCAL):
        if target(d, source) is not None:
            return None
        spec = posixpath.normpath(posixpath.join(d, source))  # from the repo root: ../x/y
    else:
        spec = clean(source)
    ok = "$" not in spec and len(spec) <= MAX_SPEC and _SPEC.fullmatch(spec)
    return spec if ok else None


def build(
    raws: dict[str, dict],
    dirs: dict[str, list[str]],
    called: set[str],
    code: Callable[[str, list], str | None],
    target: Callable[[str, str], str | None],
) -> tuple[Symbols, list[Deploy]]:
    sym = Symbols()
    deploys: list[Deploy] = []
    local: dict[Node, str] = {}  # a module block -> the repo directory its source names
    blocks: dict[Node, tuple[str, int, str]] = {}  # a module block -> (dir, line, address)
    leaves: set[Node] = set()
    lambdas: set[Node] = set()
    for d, files in dirs.items():
        for rel in files:
            defs: dict[str, tuple] = {}
            for name, source, line in raws[rel]["mods"]:
                q = qual(f"module.{name}")
                if not is_qual(q):
                    continue
                defs.setdefault(q, ("function", line, line))
                blocks.setdefault((rel, q), (d, line, f"module.{name}"))
                spec = _source_out(d, source, target)
                if spec is not None and len(sym.outs) < MAX_MODULE_OUTS:
                    item = name if _ITEM.fullmatch(name) else ""
                    sym.outs.append((rel, q, spec, item, line))
                    leaves.add((rel, q))
                elif source.startswith(_LOCAL) and target(d, source) in dirs:
                    local[(rel, q)] = target(d, source)
            for row in raws[rel]["lambdas"]:
                handler, line, address, family = row[0], row[3], row[4], row[5]
                q = qual(address)
                if not is_qual(q):
                    continue
                defs.setdefault(q, ("function", line, line))
                lambdas.add((rel, q))
                found = code(d, row) if family != tl.OTHER else None
                deploys.append(
                    Deploy(rel, q, line, address, found, handler.rsplit(".", 1)[-1], family)
                )
            if defs:
                sym.defs[rel] = defs
    for (rel, q), there in local.items():
        for f in dirs[there]:
            for q2 in sym.defs.get(f, ()):
                if len(sym.edges) >= MAX_MODULE_EDGES:  # a file of blocks all naming one folder
                    break
                sym.edges[(rel, q, f, q2)] = 1
    deploying = _deploying(dirs, local, lambdas, leaves)
    for node, (d, line, address) in sorted(blocks.items()):
        below = node in leaves or (node in local and local[node] in deploying)
        if d in called or node in lambdas or not below:
            continue
        route = address if sr.is_route(address) else ""
        sym.entries.append(
            Entry(node[0], MODULE_LABEL, IAC, line, node[1], (node,), (), False, "", route)
        )
    return sym, deploys


def _deploying(dirs: dict, local: dict[Node, str], lambdas: set[Node], leaves: set[Node]) -> set:
    """The directories that deploy a Lambda, or leave the repo, themselves or through
    a local module below them."""
    of_file = {rel: d for d, files in dirs.items() for rel in files}
    found = {of_file[rel] for rel, _ in (*lambdas, *leaves)}
    grew = True
    while grew:  # at most one pass per directory
        more = {of_file[rel] for (rel, _), there in local.items() if there in found} - found
        grew = bool(more)
        found |= more
    return found


def _unique(tails: list[str], seen: set[str], by_base: dict[str, list[str]]) -> str | None:
    """The one file whose path is, or ends with ``/`` and, one of ``tails``."""
    hits = {
        p
        for tail in tails
        for p in by_base.get(tail.rpartition("/")[2], ())
        if p == tail or p.endswith("/" + tail)
    }
    return next(iter(hits)) if len(hits) == 1 else None


def _file(dp: Deploy, seen: set[str], by_base: dict[str, list[str]]) -> str | None:
    if dp.target is None:
        return None
    suffix = dp.target.startswith(SUFFIX)
    base = dp.target[len(SUFFIX) :] if suffix else dp.target
    if dp.family == tl.PYTHON or base.endswith(NODE_EXTS):
        tails = [base]
    else:
        tails = [f"{base}{e}" for e in NODE_EXTS] + [f"{base}/index{e}" for e in NODE_EXTS]
    if suffix:
        return _unique(tails, seen, by_base)
    return next((t for t in tails if t in seen), None)


def settle(sym: Symbols, deferred: list, seen: set[str]) -> list[Edge]:
    """Add the Lambda entries to ``sym`` (in place) and answer with the import edges
    only this step can know: a Terraform file to the Node module it deploys."""
    deploys = [d for d in deferred if isinstance(d, Deploy)]
    if not deploys:
        return []
    by_base: dict[str, list[str]] = {}
    for p in seen:
        by_base.setdefault(p.rpartition("/")[2], []).append(p)
    edges: list[Edge] = []
    starts: set[Node] = set()
    for dp in deploys:
        path = _file(dp, seen, by_base)
        node = (path, dp.fn) if path and dp.fn in sym.defs.get(path, {}) else None
        if node is not None:
            sym.edges[(dp.tf, dp.start, *node)] = 1
            starts.add(node)
        if path and dp.family == tl.NODE:
            edges.append(Edge(dp.tf, path, "module", False))
        handler = dp.fn if is_qual(dp.fn) else "handler"
        route = dp.address if sr.is_route(dp.address) else ""
        nodes = (node,) if node else ()
        sym.entries.append(
            Entry(dp.tf, LAMBDA_LABEL, LAMBDA, dp.line, handler, nodes, (), False, "", route)
        )
    sym.entries[:] = [
        e
        for e in sym.entries
        if not (e.label == SIGNATURE_LABEL and len(e.nodes) == 1 and e.nodes[0] in starts)
    ]
    return edges
