"""A plain directory (an installed package) is walked with the scan's refusals and more."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from gingugu_xray import extract, plain_tree


def _tree(root: Path, files: dict[str, str]) -> Path:
    for rel, text in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    return root


def _paths(root: Path, only: tuple[str, ...] = ()) -> list[str]:
    return [row[0] for row in plain_tree.listing(root, only)[0]]


def test_sources_and_manifests_are_listed_and_the_rest_is_not(tmp_path: Path):
    files = {"pkg/a.py": "x = 1\n", "pkg/data.bin": "x", "pkg/go.mod": "module m\n", "b.ts": ""}
    assert _paths(_tree(tmp_path, files)) == ["b.ts", "pkg/a.py", "pkg/go.mod"]


def test_only_keeps_to_the_named_top_level_entries(tmp_path: Path):
    files = {"mine/a.py": "", "mine.py": "", "theirs/b.py": "", "other.py": ""}
    assert _paths(_tree(tmp_path, files), ("mine", "mine.py")) == ["mine.py", "mine/a.py"]


def test_hidden_folders_and_nested_dependencies_are_not_entered(tmp_path: Path):
    files = {"a.py": "", ".git/x.py": "", "node_modules/dep/i.js": "", "p/__pycache__/c.py": ""}
    assert _paths(_tree(tmp_path, files)) == ["a.py"]


@pytest.mark.skipif(os.name == "nt", reason="needs symbolic links")
def test_no_link_is_followed_or_read_at_any_depth(tmp_path: Path):
    outside = _tree(tmp_path / "outside", {"secret.py": "TOKEN = 1\n", "deep/more.py": ""})
    root = _tree(tmp_path / "pkg", {"real/a.py": "x = 1\n"})
    (root / "linked_dir").symlink_to(outside, target_is_directory=True)
    (root / "real" / "linked.py").symlink_to(outside / "secret.py")
    rows, skipped = plain_tree.listing(root)
    assert [r[0] for r in rows] == ["real/a.py"]
    assert skipped == [("real/linked.py", "symlink")]  # named, never read; the folder not entered
    sym = plain_tree.symbols(root, "pkg 1", tmp_path / "state")
    assert set(sym.defs) <= {"real/a.py"}


def test_a_file_over_the_size_cap_is_skipped_and_named(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(extract, "MAX_FILE_BYTES", 10)
    root = _tree(tmp_path, {"small.py": "x = 1\n", "big.py": "y = 1\n" * 10})
    rows, skipped = plain_tree.listing(root)
    assert [r[0] for r in rows] == ["small.py"] and skipped == [("big.py", "too_large")]


@pytest.mark.parametrize("cap", ["MAX_FILES", "MAX_TREE_BYTES", "MAX_DIRS"])
def test_a_tree_past_a_cap_is_refused_whole(tmp_path: Path, monkeypatch, cap: str):
    root = _tree(tmp_path, {"a/x.py": "x = 1\n", "b/y.py": "y = 2\n", "c/z.py": "z = 3\n"})
    monkeypatch.setattr(plain_tree, cap, 2)
    with pytest.raises(plain_tree.Unreadable):
        plain_tree.listing(root)


def test_the_graph_is_cached_until_the_listing_or_the_key_changes(tmp_path: Path, monkeypatch):
    root = _tree(tmp_path / "pkg", {"m.py": "def f():\n    return 1\n"})
    state = tmp_path / "state"
    first = plain_tree.symbols(root, "pkg 1", state)
    assert "f" in first.defs["m.py"]
    built = []
    real = extract.extract_sources
    monkeypatch.setattr(
        extract, "extract_sources", lambda *a, **k: built.append(1) or real(*a, **k)
    )
    assert plain_tree.symbols(root, "pkg 1", state).defs == first.defs and built == []
    plain_tree.symbols(root, "pkg 2", state)  # another version: not the same thing
    (root / "m.py").write_text("def g():\n    return 2\n")
    assert "g" in plain_tree.symbols(root, "pkg 2", state).defs["m.py"]
    assert len(built) == 2


def test_a_tree_not_in_the_cache_is_not_built_when_there_is_no_time(tmp_path: Path):
    root = _tree(tmp_path / "pkg", {"m.py": "x = 1\n"})
    with pytest.raises(plain_tree.Deferred):
        plain_tree.symbols(root, "pkg 1", tmp_path / "state", allow=lambda: False)
