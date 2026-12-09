"""The reader view-model is one object built from mixins: a private
attribute two mixins set is one value. Shared state is set up in
``reader.py``; any other name set by two mixins is a clash (the M4 fit
keys' hold once reused the slider's ``_held``)."""

from __future__ import annotations

import ast
from pathlib import Path

VIEWMODELS = Path(__file__).resolve().parents[4] / "memanga" / "gui" / "quick" / "viewmodels"


def _set_names(path: Path) -> set[str]:
    """Private names a file sets on ``self`` or as class attributes."""
    names = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        targets = []
        if isinstance(node, (ast.Assign, ast.AugAssign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        elif isinstance(node, ast.ClassDef):
            for item in node.body:
                if isinstance(item, (ast.Assign, ast.AnnAssign)):
                    for target in (item.targets if isinstance(item, ast.Assign)
                                   else [item.target]):
                        if isinstance(target, ast.Name) and target.id.startswith("_"):
                            names.add(target.id)
        for target in targets:
            for part in ast.walk(target):
                if (isinstance(part, ast.Attribute) and isinstance(part.value, ast.Name)
                        and part.value.id == "self" and part.attr.startswith("_")):
                    names.add(part.attr)
    return names


def test_no_two_reader_mixins_share_an_attribute():
    shared = _set_names(VIEWMODELS / "reader.py")
    owners: dict[str, list[str]] = {}
    for path in sorted(VIEWMODELS.glob("reader_*.py")):
        for name in _set_names(path) - shared:
            owners.setdefault(name, []).append(path.name)
    clashes = {name: files for name, files in owners.items() if len(files) > 1}
    assert clashes == {}


def test_the_check_finds_a_clash(tmp_path):
    (tmp_path / "a.py").write_text("class A:\n    _held = 0\n", encoding="utf-8")
    (tmp_path / "b.py").write_text("class B:\n    def f(self):\n        self._held = None\n",
                                   encoding="utf-8")
    assert _set_names(tmp_path / "a.py") == _set_names(tmp_path / "b.py") == {"_held"}
