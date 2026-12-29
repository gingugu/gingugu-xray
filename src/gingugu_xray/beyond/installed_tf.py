"""Terraform: the module ``terraform init`` fetched, by ``.terraform/modules/modules.json``.

``terraform init`` writes, beside the root module, a manifest of every module
call it resolved: ``Key`` (the call's name), ``Source``, ``Version`` and ``Dir``.
A call whose source no local checkout provides (a registry address, a git URL)
is followed into that ``Dir`` - only when the directory really sits inside the
repo's own ``.terraform`` folder, reached through no link.

The ``Source`` is never kept or shown: a git source can carry a token. The copy
is named by the call and its version.
"""

from __future__ import annotations

import os
import posixpath
from pathlib import Path

from . import installed as ins

MAX_MODULES = 5000


def find(env: ins.Installed, declared: str, package: str, origin: Path, call) -> ins.Copy | None:
    if call is None or origin != env.home or not call[3]:
        return None  # only a call from the repo's own root module has a top-level key
    name = call[3]
    folder = env.home / posixpath.dirname(call[0])
    held = folder / ".terraform"
    if not ins.plain(env.home, held):
        return None
    data = ins.load_json(held / "modules" / "modules.json")
    rows = data.get("Modules") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        return None
    for row in rows[:MAX_MODULES]:
        if not isinstance(row, dict) or row.get("Key") != name:
            continue
        where = row.get("Dir")
        if not isinstance(where, str) or not where or os.path.isabs(where):
            return None
        target = Path(os.path.normpath(folder / where))
        if not ins.plain(held, target):  # inside .terraform, through no link
            return None
        ver = ins.version(row.get("Version"))
        label = f"installed: module.{name}" + (f" {ver}" if ver != "?" else "")
        # The reader's own package carries a //subdir; ``Dir`` already includes it.
        return ins.Copy(target, label, f"terraform:{name}@{ver}:{where}", package="installed")
    return None
