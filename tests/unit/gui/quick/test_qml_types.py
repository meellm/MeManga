"""The QML linter's copy of the MeManga.Backend types stays in step with
the Python classes that register the module (scripts/qml_types.py)."""

import importlib.util
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
SCRIPT = ROOT / "scripts" / "qml_types.py"


def _load():
    spec = importlib.util.spec_from_file_location("memanga_qml_types", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


qml_types = _load()


def _registered_classes():
    """The classes marked ``@QmlElement`` in the modules of the backend
    module, read from the source text."""
    names = set()
    for path in (ROOT / "memanga").rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        if 'QML_IMPORT_NAME = "MeManga.Backend"' not in text:
            continue
        names |= set(re.findall(r"^@QmlElement\n(?:@\w+.*\n)*class (\w+)", text,
                                re.MULTILINE))
    return names


def test_the_checked_in_types_match_the_classes():
    # A changed slot, property or signal needs `python scripts/qml_types.py`.
    assert qml_types.stale() == []


def test_every_registered_class_is_exported():
    text = (qml_types.OUT / qml_types.TYPES_FILE).read_text(encoding="utf-8")
    exported = set(re.findall(r'exports: \["MeManga\.Backend/(\w+) 1\.0"\]', text))
    registered = _registered_classes()
    assert registered
    assert exported == registered


def test_the_lint_copy_is_outside_the_app():
    # The running app registers the module from Python; a qmldir for it on
    # the app's import path would shadow that.
    assert qml_types.OUT.relative_to(ROOT).parts[0] == "packaging"
    assert not list((ROOT / "memanga").rglob("*.qmltypes"))
    qmldir = (qml_types.OUT / "qmldir").read_text(encoding="utf-8")
    assert qmldir.splitlines()[:2] == ["module MeManga.Backend",
                                       "typeinfo backend.qmltypes"]
