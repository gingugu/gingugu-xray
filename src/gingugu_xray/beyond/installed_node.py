"""TypeScript and JavaScript: the package in ``node_modules``.

Looked for where Node would look from the caller: the ``node_modules`` of the
installed package making the call (a nested copy wins, as it does at run time),
then the ``node_modules`` beside each ``package.json`` of the analysed repo
(the root, and a ``ui/`` or ``web/`` folder that has its own).

The folder is the package only when its own ``package.json`` says ``name`` is the
declared dependency. A folder that is a symbolic link is not read as a package:
if it points at a local directory (``npm link``, a workspace), that directory is
what runs, so that is what is followed; any other link is refused.
"""

from __future__ import annotations

import os
from pathlib import Path

from .. import dep_scan
from . import installed as ins

MANIFEST = "package.json"


def _named(folder: Path, declared: str) -> dict | None:
    data = ins.load_json(folder / MANIFEST)
    return data if isinstance(data, dict) and data.get("name") == declared else None


def find(env: ins.Installed, declared: str, package: str, origin: Path, call) -> ins.Copy | None:
    parts = declared.split("/")
    if not dep_scan.valid_name(declared) or any(p in ("", ".", "..") for p in parts):
        return None
    bases = [origin] if origin != env.home else []
    bases += env.manifest_dirs(MANIFEST)
    for base in dict.fromkeys(bases):
        modules = base / "node_modules"
        if modules.is_symlink() or not modules.is_dir():
            continue
        folder = modules.joinpath(*parts)
        try:
            linked = folder.is_symlink() or any(
                modules.joinpath(*parts[:n]).is_symlink() for n in range(1, len(parts))
            )
        except OSError:
            continue
        if linked:
            target = Path(os.path.realpath(folder))
            data = _named(target, declared) if target.is_dir() else None
            if data is None:
                continue
            key = f"npm:{declared}@{ins.version(data.get('version'))}"
            return ins.local_checkout(env, target, "linked", key)
        if not ins.plain(modules, folder):
            continue
        data = _named(folder, declared)
        if data is None:
            continue
        ver = ins.version(data.get("version"))
        return ins.Copy(folder, f"installed: {declared} {ver}", f"npm:{declared}@{ver}")
    return None
