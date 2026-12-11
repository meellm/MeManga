#!/usr/bin/env python3
"""Which build this is: the build identity file and the Windows version
resource, both from the one version source (memanga/__init__.py).

The PyInstaller specs load this module by path:

- ``write_build_info(workpath)`` writes ``build_info.json``
  (``{"commit": "<12 hex>", "built": "<YYYY-MM-DD>"}``) into PyInstaller's
  work folder; the spec adds it to the bundle root, and the app's About
  shows it as the "Build" row. The commit comes from ``GITHUB_SHA``, else
  ``git rev-parse HEAD`` in the project, else it is left out. The date is
  ``SOURCE_DATE_EPOCH`` when set, else today (UTC). Nothing is written
  into the source tree.
- ``resource_text(version, commit)`` is the version resource of the
  Windows executable in the text form PyInstaller's ``EXE(version=<file>)``
  reads (as ``pyi-grab_version`` writes it). The numbers are the leading
  integers of the version (a pre-release such as "1.0.0rc1" gives
  1.0.0.0); the strings keep the whole version text.

Pure stdlib and platform-independent: PyInstaller's own version classes
need a Windows-only library, so the text is rendered here and unit tested
on every platform.
"""

from __future__ import annotations

import datetime as _dt
import json
import os
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FILENAME = "build_info.json"
APP_NAME = "MeManga"
EXE_NAME = "MeManga.exe"
COMMIT_LENGTH = 12
# U.S. English, Unicode: the string table and the translation it names.
LANGUAGE = 0x0409
CODEPAGE = 1200

_SHA = re.compile(r"[0-9a-fA-F]{7,40}")


def source_version(root: Path = ROOT) -> str:
    """``__version__`` from memanga/__init__.py."""
    init = Path(root) / "memanga" / "__init__.py"
    for line in init.read_text(encoding="utf-8").splitlines():
        if line.startswith("__version__"):
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    raise ValueError(f"{init} declares no __version__")


def _short(sha) -> str | None:
    text = str(sha or "").strip()
    if not _SHA.fullmatch(text):
        return None
    return text[:COMMIT_LENGTH].lower()


def build_commit(environ=None, run=subprocess.run, root: Path = ROOT) -> str | None:
    """The commit being built, as 12 lower-case hex digits, or None."""
    environ = os.environ if environ is None else environ
    found = _short(environ.get("GITHUB_SHA"))
    if found:
        return found
    try:
        result = run(["git", "rev-parse", "HEAD"], cwd=str(root), capture_output=True,
                     text=True, timeout=30, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None
    return _short(result.stdout)


def build_date(environ=None, today=None) -> str:
    """The build date (UTC), from SOURCE_DATE_EPOCH when it is set."""
    environ = os.environ if environ is None else environ
    epoch = str(environ.get("SOURCE_DATE_EPOCH") or "").strip()
    if epoch.isdigit():
        return _dt.datetime.fromtimestamp(int(epoch), _dt.timezone.utc).date().isoformat()
    if today is None:
        today = _dt.datetime.now(_dt.timezone.utc).date()
    return today.isoformat()


def build_info(environ=None, run=subprocess.run, root: Path = ROOT, today=None) -> dict:
    """``{"commit": ..., "built": ...}``; without a commit the key is left out."""
    info = {}
    commit = build_commit(environ, run=run, root=root)
    if commit:
        info["commit"] = commit
    info["built"] = build_date(environ, today=today)
    return info


def write_build_info(folder, info: dict | None = None) -> Path:
    """Write ``build_info.json`` into ``folder`` (made when missing)."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / FILENAME
    data = build_info() if info is None else info
    path.write_text(json.dumps(data, sort_keys=True) + "\n", encoding="utf-8")
    return path


def version_numbers(version: str) -> tuple[int, int, int, int]:
    """The four numbers of a Windows version from ``version``: its leading
    dot-separated integers, padded with zeros. A part that does not start
    with a digit ends the numbers; each is kept within 16 bits."""
    numbers = []
    for part in str(version).strip().split(".")[:4]:
        match = re.match(r"\d+", part)
        if not match:
            break
        numbers.append(min(int(match.group()), 0xFFFF))
        if match.end() != len(part):
            break  # "0rc1": the pre-release ends the numbers
    numbers += [0] * (4 - len(numbers))
    return tuple(numbers)


def file_version(version: str) -> str:
    """``version_numbers`` as "a.b.c.d" (Inno Setup's VersionInfoVersion)."""
    return ".".join(str(n) for n in version_numbers(version))


def copyright_line(root: Path = ROOT) -> str:
    """The "Copyright ..." line of the project's LICENSE, or ""."""
    try:
        text = (Path(root) / "LICENSE").read_text(encoding="utf-8")
    except OSError:
        return ""
    for line in text.splitlines():
        if line.strip().lower().startswith("copyright"):
            return line.strip()
    return ""


def resource_strings(version: str, commit: str | None = None,
                     copyright: str = "") -> list[tuple[str, str]]:
    """The string table of the version resource, in order."""
    product = f"{version}+{commit}" if commit else version
    strings = [
        ("CompanyName", APP_NAME),
        ("FileDescription", APP_NAME),
        ("FileVersion", version),
        ("InternalName", APP_NAME),
        ("OriginalFilename", EXE_NAME),
        ("ProductName", APP_NAME),
        ("ProductVersion", product),
    ]
    if copyright:
        strings.insert(4, ("LegalCopyright", copyright))
    return strings


def resource_text(version: str, commit: str | None = None, copyright: str = "") -> str:
    """The version resource as PyInstaller's ``EXE(version=<file>)`` reads it.
    Strings are written as Python literals, so any text stays one value."""
    numbers = version_numbers(version)
    table = f"{LANGUAGE:04X}{CODEPAGE:04X}"
    rows = ",\n".join(f"          StringStruct({name!r}, {value!r})"
                      for name, value in resource_strings(version, commit, copyright))
    return (
        "# The version resource of MeManga.exe, written by packaging/version_resource.py.\n"
        "VSVersionInfo(\n"
        "  ffi=FixedFileInfo(\n"
        f"    filevers={numbers!r},\n"
        f"    prodvers={numbers!r},\n"
        "    mask=0x3f,\n"
        "    flags=0x0,\n"
        "    OS=0x40004,\n"
        "    fileType=0x1,\n"
        "    subtype=0x0,\n"
        "    date=(0, 0)\n"
        "  ),\n"
        "  kids=[\n"
        "    StringFileInfo([\n"
        f"      StringTable({table!r}, [\n"
        f"{rows}\n"
        "      ])\n"
        "    ]),\n"
        f"    VarFileInfo([VarStruct('Translation', [{LANGUAGE}, {CODEPAGE}])])\n"
        "  ]\n"
        ")\n"
    )


def write_resource(folder, version: str, commit: str | None = None,
                   copyright: str = "") -> Path:
    """Write the resource text into ``folder`` and return its path."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "version_resource.txt"
    path.write_text(resource_text(version, commit, copyright), encoding="utf-8")
    return path
