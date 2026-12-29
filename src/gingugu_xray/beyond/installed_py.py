"""Python: the distribution installed in the analysed repo's own virtualenv.

Only the repo's own environment is looked at: ``.venv``, ``venv`` or ``env`` at
its root, each proven a virtualenv by ``pyvenv.cfg``. Never the environment X-ray
runs in, never a global ``site-packages``.

The distribution is the one whose ``*.dist-info/METADATA`` says ``Name:`` is the
declared dependency. Which import names it provides is read, not guessed:
``top_level.txt``, else the first path segment of each ``.py`` in ``RECORD``. Only
those top-level names are read out of ``site-packages``.

An editable install (``direct_url.json`` with a ``file://`` URL and
``dir_info.editable``) holds no code of its own: the local directory it points
at is what runs, so that is what is followed. The URL itself is never kept.
"""

from __future__ import annotations

from pathlib import Path
from urllib.parse import unquote, urlparse

from .. import dep_manifests, dep_scan
from . import installed as ins
from . import siblings

VENVS = (".venv", "venv", "env")
MAX_DISTS = 5000
MAX_LINES = 60000  # of a METADATA header or a RECORD


def site_packages(home: Path) -> list[Path]:
    found: list[Path] = []
    for name in VENVS:
        venv = home / name
        if not ins.plain(home, venv) or not siblings.any_file(venv / "pyvenv.cfg"):
            continue
        spots = [venv / "Lib" / "site-packages"]
        lib = venv / "lib"
        if ins.plain(home, lib):
            spots += [p / "site-packages" for p in sorted(lib.glob("python*"))]
        found += [s for s in spots if ins.plain(home, s)]
    return found


def _lines(path: Path) -> list[str]:
    data = ins.read_bytes(path)  # a RECORD outgrows the manifest cap
    return data.decode("utf-8", "replace").splitlines()[:MAX_LINES] if data else []


def _metadata(info: Path) -> tuple[str | None, str, list[str]]:
    """``(name, version, requires)`` from the header of ``METADATA``."""
    name, version, requires = None, "?", []
    for line in _lines(info / "METADATA"):
        if not line.strip():
            break  # the header ends; the long description follows
        key, _, value = line.partition(":")
        value = value.strip()
        if key == "Name" and name is None:
            name = value if dep_scan.valid_name(value) else None
        elif key == "Version":
            version = ins.version(value)
        elif key == "Requires-Dist" and "extra ==" not in value and "extra==" not in value:
            got = dep_manifests.parse_requirement(value.partition(";")[0])
            if got and dep_scan.valid_name(got[0]):
                requires.append(got[0])
    return name, version, requires


def _index(env: ins.Installed) -> dict[str, tuple[Path, Path]]:
    """normalised distribution name -> (site-packages, its dist-info)."""
    if "py" not in env.memo:
        index: dict[str, tuple[Path, Path] | None] = {}
        owners: dict[str, set[str]] = {}  # top-level import name -> the distributions with it
        for site in site_packages(env.home):
            for info in sorted(site.glob("*.dist-info"))[:MAX_DISTS]:
                if not ins.plain(site, info):
                    continue
                name = _metadata(info)[0]
                if not name:
                    continue
                known = dep_scan.normalize(name)
                # The folder is named for the distribution (PEP 427): a dist-info that
                # says it is another one is not believed, and two that claim one name
                # leave it to nobody.
                if dep_scan.normalize(info.name[: -len(".dist-info")].rpartition("-")[0]) != known:
                    continue
                index[known] = None if known in index else (site, info)
                for top in _top_levels(info):
                    owners.setdefault(top, set()).add(known)
        env.memo["py"] = {k: v for k, v in index.items() if v is not None}
        env.memo["py-owners"] = owners
    return env.memo["py"]


def _top_levels(info: Path) -> set[str]:
    """The import names the distribution provides, as its own records say."""
    names = {ln.strip() for ln in _lines(info / "top_level.txt")}
    if not names:
        for line in _lines(info / "RECORD"):
            path = line.partition(",")[0]
            head, sep, _rest = path.partition("/")
            if path.endswith(".py") and ".." not in path:
                names.add(head if sep else head[:-3])
    return {n for n in names if n.isidentifier()}


def _editable(info: Path) -> Path | None:
    """The local directory an editable install points at, else None."""
    data = ins.load_json(info / "direct_url.json")
    if not isinstance(data, dict) or not isinstance(data.get("dir_info"), dict):
        return None
    url = data.get("url")
    if data["dir_info"].get("editable") is not True or not isinstance(url, str):
        return None
    parsed = urlparse(url)
    if parsed.scheme != "file" or parsed.netloc not in ("", "localhost"):
        return None
    path = unquote(parsed.path)
    if len(path) > 2 and path[0] == "/" and path[2] == ":":  # file:///C:/x on Windows
        path = path[1:]
    return Path(path)


def find(env: ins.Installed, declared: str, package: str, origin: Path, call) -> ins.Copy | None:
    found = _index(env).get(dep_scan.normalize(declared))
    if found is None:
        return None
    site, info = found
    name, version, requires = _metadata(info)
    key = f"python:{name}=={version}"
    local = _editable(info)
    if local is not None:
        return ins.local_checkout(env, local, "editable", key)
    tops = _top_levels(info)
    if package not in tops:
        return None  # the distribution does not provide that import name
    if any(len(env.memo["py-owners"].get(t, ())) > 1 for t in tops):
        return None  # a namespace several distributions share: whose code is whose is not known
    if not (ins.plain(site, site / package) or siblings.any_file(site / f"{package}.py")):
        return None  # listed, but not there as a real folder or file (a link is neither)
    only = tuple(sorted({t for t in tops} | {f"{t}.py" for t in tops}))
    deps = tuple(dep_scan.Declared("python", r, "", "METADATA", 0) for r in requires)
    return ins.Copy(site, f"installed: {name} {version}", key, only=only, declared=deps)
