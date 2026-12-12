"""No test reaches the system keyring: each runs on an in-memory one, the
processes tests start have none, and the app reaches the keyring only
through the modules that bound or own their calls."""

from __future__ import annotations

import ast
import os
import subprocess
import sys
from pathlib import Path

import keyring

ROOT = Path(__file__).resolve().parents[2]
PACKAGE = ROOT / "memanga"
# The gateway (app password, bounded), the tracker tokens (their own
# daemon thread) and the diagnostics (backend name only, no secret).
KEYRING_USERS = {"keyring_access.py", "trackers/tokens.py", "doctor.py"}


def _imported(path: Path) -> set[str]:
    names = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            names.add(node.module)
    return {name.split(".")[0] for name in names}


def _users(package: str) -> set[str]:
    return {path.relative_to(PACKAGE).as_posix() for path in sorted(PACKAGE.rglob("*.py"))
            if package in _imported(path)}


def test_each_test_has_an_in_memory_keyring(memory_keyring):
    assert keyring.get_keyring() is memory_keyring
    keyring.set_password("memanga", "app_password", "kept")
    assert memory_keyring.values == {("memanga", "app_password"): "kept"}


def test_the_in_memory_keyring_starts_empty(memory_keyring):
    # Whatever another test stored, this one sees none.
    assert keyring.get_password("memanga", "app_password") is None


def test_processes_started_by_tests_have_no_keyring():
    assert os.environ["PYTHON_KEYRING_BACKEND"] == "keyring.backends.null.Keyring"
    code = ("import keyring\n"
            "kind = type(keyring.get_keyring())\n"
            "print(kind.__module__ + '.' + kind.__qualname__)\n"
            "print(keyring.get_password('memanga', 'app_password'))\n")
    done = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True,
                          text=True, timeout=120)
    assert done.returncode == 0, done.stderr
    assert done.stdout.split() == ["keyring.backends.null.Keyring", "None"]


def test_only_the_gateway_the_tokens_and_the_diagnostics_import_keyring():
    assert _users("keyring") == KEYRING_USERS
    assert _users("secretstorage") == {"keyring_access.py"}


def test_the_interface_never_imports_keyring():
    assert not {user for user in _users("keyring") if user.startswith("gui/")}


def test_the_import_scan_reads_both_forms(tmp_path):
    source = tmp_path / "sample.py"
    source.write_text("import keyring.backends\n"
                      "def later():\n"
                      "    from keyring.errors import KeyringError\n"
                      "from . import keyring_access\n", encoding="utf-8")
    assert _imported(source) == {"keyring"}
