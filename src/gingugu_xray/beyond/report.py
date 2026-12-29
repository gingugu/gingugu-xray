"""What following beyond the repo found, and how it is said.

``Beyond`` is the follower's result (``surface_beyond.read``): the sinks to add
to the map, the note for each, and the counts of what was and was not followed.
``summary`` is what the answer carries; under ``names`` mode it prints no name
that only a sibling knows.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ..symbols_model import Sink

MAX_LISTED = 50  # packages listed per count in the answer; the totals are whole
SHOWN = 8  # packages named per line of the text
ELSEWHERE = "(in another checkout)"  # a name `names` mode will not print


@dataclass
class Beyond:
    sinks: list[Sink] = field(default_factory=list)
    notes: dict[Sink, dict] = field(default_factory=dict)  # the sink -> where it really is
    followed: dict[str, str] = field(default_factory=dict)  # package -> what was read for it
    not_followed: dict[str, int] = field(default_factory=dict)  # package not read -> calls
    unresolved: dict[str, int] = field(default_factory=dict)  # read, name not a definition
    capped: int = 0  # calls whose sinks were cut to MAX_PER_CALL
    far: set[str] = field(default_factory=set)  # packages only a sibling names, never this repo
    depth: int = 0  # how many packages deep the follow went
    per_call: int = 0  # the sinks kept for one followed call
    deferred: int = 0  # installed copies not read yet: the map's build budget was spent
    partial: int = 0  # installed copies read with some files left out (links, oversized)

    def _near(self, counts: dict, hide: bool) -> dict:
        """``counts`` as it may be shown: under ``names`` a package this repo never
        names itself is a sibling's business, and is counted without its name."""
        if not hide:
            return counts
        out: dict = {}
        for name, n in counts.items():
            key = ELSEWHERE if name in self.far else name
            out[key] = out.get(key, 0) + n if isinstance(n, int) else "(hidden)"
        return out

    def summary(self, hide: bool = False) -> dict:
        def ranked(counts: dict[str, int]) -> dict[str, int]:
            rows = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
            return dict(rows[:MAX_LISTED])

        followed = self._near(self.followed, hide)
        return {
            "followed": dict(sorted(followed.items())),
            "not_followed": ranked(self._near(self.not_followed, hide)),
            "not_followed_calls": sum(self.not_followed.values()),
            "not_followed_packages": len(self.not_followed),
            "unresolved": ranked(self._near(self.unresolved, hide)),
            "capped": self.capped,
            "deferred": self.deferred,
            "partial": self.partial,
            "depth": self.depth,
            "per_call": self.per_call,
        }


def _named(counts: dict[str, int], show) -> str:
    rows = list(counts.items())
    more = f", +{len(rows) - SHOWN} more" if len(rows) > SHOWN else ""
    return ", ".join(f"{show(p)} ({n})" for p, n in rows[:SHOWN]) + more


def text(summary: dict, show) -> str:
    """One line for the map's text: what was followed and what was not."""
    parts = []
    if summary["followed"]:
        rows = list(summary["followed"].items())
        names = ", ".join(f"{show(p)} (in {show(r)})" for p, r in rows[:SHOWN])
        names += f", +{len(rows) - SHOWN} more" if len(rows) > SHOWN else ""
        parts.append(
            f"Calls into other packages followed into their source, "
            f"up to {summary['depth']} packages deep: {names}."
        )
    if summary["not_followed"]:
        parts.append(
            f"{summary['not_followed_calls']} calls leave into "
            f"{summary['not_followed_packages']} packages not read "
            f"(their sinks are not listed): {_named(summary['not_followed'], show)}."
        )
    if summary["unresolved"]:
        parts.append(
            "Calls into a package that was read, to a name that is not a definition there "
            f"(a value, or a re-export not followed): {_named(summary['unresolved'], show)}."
        )
    if summary["capped"]:
        parts.append(
            f"{summary['capped']} followed calls reach more sinks than "
            f"the {summary['per_call']} kept."
        )
    if summary.get("partial"):
        parts.append(
            f"{summary['partial']} installed packages were read with some files left out "
            "(links, oversized files): what those hold is not in the map."
        )
    if summary.get("deferred"):
        parts.append(
            f"{summary['deferred']} installed packages were not read yet (their graphs are "
            "built and cached a few at a time): ask again for the rest."
        )
    return " ".join(parts)
