"""Type information of the MeManga.Backend QML module, for the QML linter.

The module is registered from Python (``@QmlElement`` in the modules that
set ``QML_IMPORT_NAME = "MeManga.Backend"``), so the linter cannot see its
types. This script writes them as a ``.qmltypes`` file with a ``qmldir``
under ``packaging/qmltypes/MeManga/Backend/``. Only the lint job puts that
folder on the linter's import path: the running app never sees it, so it
cannot shadow the Python registration.

The types are read from each registered class's meta-object, the same one
the QML engine uses. (pyside6-metaobjectdump cannot read these modules: it
stops at their relative imports.)

    python scripts/qml_types.py           write the two files
    python scripts/qml_types.py --check   exit 1 when they are out of date
"""

from __future__ import annotations

import argparse
import ast
import importlib
import inspect
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "memanga"
OUT = ROOT / "packaging" / "qmltypes" / "MeManga" / "Backend"
MODULE = "MeManga.Backend"
MARK = f'QML_IMPORT_NAME = "{MODULE}"'
TYPES_FILE = "backend.qmltypes"

QMLDIR = f"""module {MODULE}
typeinfo {TYPES_FILE}
depends QtQml
depends QtQuick
"""

# Meta-type names that QML knows under another name.
RENAMED = {"PyObject": "QVariant", "QList<QVariant>": "QVariantList",
           "QMap<QString,QVariant>": "QVariantMap"}
# Base classes from Qt; the linter knows them from Qt's own modules.
QT_BASES = {"QObject", "QAbstractItemModel", "QAbstractListModel", "QAbstractTableModel"}


def _registered_modules() -> list[str]:
    """The dotted names of the modules that register into the module."""
    names = []
    for path in sorted(PACKAGE.rglob("*.py")):
        if MARK in path.read_text(encoding="utf-8"):
            names.append(".".join(path.relative_to(ROOT).with_suffix("").parts))
    return names


def _decorated(module_name: str) -> dict[str, set[str]]:
    """Class name -> the names of its ``Qml...`` decorators."""
    path = ROOT / Path(*module_name.split(".")).with_suffix(".py")
    found = {}
    for node in ast.parse(path.read_text(encoding="utf-8")).body:
        if isinstance(node, ast.ClassDef):
            names = set()
            for decorator in node.decorator_list:
                target = decorator.func if isinstance(decorator, ast.Call) else decorator
                if isinstance(target, ast.Name) and target.id.startswith("Qml"):
                    names.add(target.id)
            if "QmlElement" in names:
                found[node.name] = names
    return found


def _type(name: str) -> tuple[str, bool]:
    """(the type's QML tooling name, whether it is a pointer)."""
    pointer = name.endswith("*")
    name = name.rstrip("*").strip()
    return RENAMED.get(name, name), pointer


def _quoted(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _parameter_names(cls, name: str, count: int) -> list[str]:
    """The Python parameter names of method ``name``; ``argN`` when they
    cannot be read or do not match the meta-method."""
    function = inspect.getattr_static(cls, name, None)
    try:
        function = inspect.unwrap(function)
        names = [p.name for p in inspect.signature(function).parameters.values()][1:]
    except (TypeError, ValueError):
        names = []
    if len(names) != count:
        names = [f"arg{n}" for n in range(count)]
    return names


def _component(cls, decorators: set[str] | None) -> list[str]:
    from PySide6.QtCore import QMetaMethod

    meta = cls.staticMetaObject
    name = meta.className()
    lines = ["    Component {", f"        name: {_quoted(name)}",
             '        accessSemantics: "reference"',
             f"        prototype: {_quoted(meta.superClass().className())}"]
    if decorators is not None:
        lines.append(f'        exports: ["{MODULE}/{name} 1.0"]')
        if "QmlSingleton" in decorators or "QmlUncreatable" in decorators:
            lines.append("        isCreatable: false")
        if "QmlSingleton" in decorators:
            lines.append("        isSingleton: true")
        lines.append("        exportMetaObjectRevisions: [256]")
    for index in range(meta.propertyOffset(), meta.propertyCount()):
        prop = meta.property(index)
        kind, pointer = _type(prop.typeName())
        lines += ["        Property {", f"            name: {_quoted(prop.name())}",
                  f"            type: {_quoted(kind)}"]
        if pointer:
            lines.append("            isPointer: true")
        if not prop.isWritable():
            lines.append("            isReadonly: true")
        if prop.hasNotifySignal():
            notify = bytes(prop.notifySignal().name()).decode()
            lines.append(f"            notify: {_quoted(notify)}")
        lines += [f"            index: {index - meta.propertyOffset()}", "        }"]
    for index in range(meta.methodOffset(), meta.methodCount()):
        method = meta.method(index)
        if method.methodType() not in (QMetaMethod.MethodType.Signal,
                                       QMetaMethod.MethodType.Slot,
                                       QMetaMethod.MethodType.Method):
            continue
        is_signal = method.methodType() == QMetaMethod.MethodType.Signal
        method_name = bytes(method.name()).decode()
        types = [bytes(t).decode() for t in method.parameterTypes()]
        names = ([f"arg{n}" for n in range(len(types))] if is_signal
                 else _parameter_names(cls, method_name, len(types)))
        lines += ["        Signal {" if is_signal else "        Method {",
                  f"            name: {_quoted(method_name)}"]
        result = method.typeName()
        if result and result != "void":
            kind, pointer = _type(result)
            lines.append(f"            type: {_quoted(kind)}")
            if pointer:
                lines.append("            isPointer: true")
        for parameter, raw in zip(names, types):
            kind, pointer = _type(raw)
            extra = "; isPointer: true" if pointer else ""
            lines.append(f"            Parameter {{ name: {_quoted(parameter)}; "
                         f"type: {_quoted(kind)}{extra} }}")
        lines.append("        }")
    lines.append("    }")
    return lines


def render() -> dict[str, str]:
    """File name -> content of the two files, from the current tree."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    exported: dict[str, tuple[type, set[str] | None]] = {}
    for module_name in _registered_modules():
        module = importlib.import_module(module_name)
        for class_name, decorators in _decorated(module_name).items():
            exported[class_name] = (getattr(module, class_name), decorators)
    # Python base classes that are not registered still need a component.
    for cls, _ in list(exported.values()):
        for base in inspect.getmro(cls)[1:]:
            meta = getattr(base, "staticMetaObject", None)
            if meta is None or meta.className() in QT_BASES:
                break
            exported.setdefault(meta.className(), (base, None))
    lines = ["import QtQuick.tooling 1.2", "",
             f"// The types of {MODULE}, read from the registered classes by",
             "// scripts/qml_types.py, for the QML linter only. Do not edit;",
             "// run the script after changing a registered class.", "",
             "Module {"]
    for class_name in sorted(exported):
        cls, decorators = exported[class_name]
        lines += _component(cls, decorators)
    lines.append("}")
    return {"qmldir": QMLDIR, TYPES_FILE: "\n".join(lines) + "\n"}


def stale() -> list[str]:
    """The files that differ from what :func:`render` gives."""
    return sorted(name for name, text in render().items()
                  if not (OUT / name).is_file()
                  or (OUT / name).read_text(encoding="utf-8") != text)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true",
                        help="exit 1 when the written files are out of date")
    args = parser.parse_args(argv)
    if args.check:
        names = stale()
        for name in names:
            print(f"{(OUT / name).relative_to(ROOT)} is out of date: "
                  "run python scripts/qml_types.py", file=sys.stderr)
        return 1 if names else 0
    OUT.mkdir(parents=True, exist_ok=True)
    for name, text in render().items():
        (OUT / name).write_text(text, encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
