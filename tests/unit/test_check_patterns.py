"""scripts/check_patterns.py: what a change may not add."""

from __future__ import annotations

import importlib.util
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "check_patterns.py"
CORE = "memanga/state.py"
SWALLOWED = "try:\n    work()\nexcept Exception:\n    pass\n"


@pytest.fixture
def patterns():
    spec = importlib.util.spec_from_file_location("check_patterns", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize(
    ("path", "text", "rule"),
    [
        (CORE, SWALLOWED, "broad-except"),
        (CORE, "try:\n    work()\nexcept (OSError, BaseException):\n    pass\n", "broad-except"),
        (CORE, "import time\ntime.sleep(1)\n", "sleep"),
        (CORE, "x = 1  # noqa: E501\n", "silenced-check"),
        (CORE, "x = 1  # type: ignore[assignment]\n", "silenced-check"),
        (CORE, "with contextlib.suppress(Exception):\n    work()\n", "broad-except"),
        (CORE, "with suppress(OSError, BaseException):\n    work()\n", "broad-except"),
        (CORE, "# ruff: noqa\nx = 1\n", "silenced-check"),
        (CORE, "requests.get(url, verify=False)\n", "unverified-tls"),
        (CORE, "self._request(url, verify=False)\n", "unverified-tls"),
        (CORE, "self.session.verify = False\n", "unverified-tls"),
        (CORE, "from .gui import window\n", "wrong-way-import"),
        (CORE, "from PySide6.QtCore import QObject\n", "wrong-way-import"),
        ("memanga/gui/workers.py", "from ..cli import main\n", "wrong-way-import"),
        (CORE, "# Add one.\nx = 1\n", "comment"),
        ("tests/unit/test_x.py", "@pytest.mark.skip\ndef test_a(): ...\n", "skipped-test"),
        ("tests/unit/test_x.py", "@pytest.mark.xfail(strict=False)\ndef test_a(): ...\n", "skipped-test"),
        ("tests/unit/test_x.py", "pytestmark = pytest.mark.skip\n", "skipped-test"),
        ("tests/unit/test_x.py", "def test_a():\n    pytest.skip('later')\n", "skipped-test"),
        ("memanga/gui/qml/A.qml", "Item {} /* wait */\n", "comment"),
        ("memanga/gui/qml/A.qml", "Timer { interval: 100 }\n", "qml-guess"),
        ("memanga/gui/qml/A.qml", "Item {\n    // wait\n}\n", "comment"),
        ("memanga/new.py", "x = 1\n" * 801, "long-file"),
    ],
)
def test_a_new_bad_pattern_is_named_with_its_fix(patterns, path, text, rule):
    (said,) = patterns.judge({path: (None, text)})
    assert said.startswith(f"{path}: {rule} went from 0 to ")
    assert said.endswith(patterns.FIX[rule])


@pytest.mark.parametrize(
    ("path", "text"),
    [
        (CORE, "try:\n    work()\nexcept Exception:\n    undo()\n    raise\n"),
        (CORE, "try:\n    work()\nexcept OSError:\n    pass\n"),
        (CORE, "# https://bugs.python.org/issue1\nx = 1\n"),
        (CORE, "text = '# noqa and # a comment'\n"),
        (CORE, "client.login(user, verify=False)\n"),
        (CORE, "self.session.verify = True\n"),
        (CORE, "with contextlib.suppress(OSError):\n    work()\n"),
        ("memanga/gui/workers.py", "from PySide6.QtCore import QObject\nfrom ..state import State\n"),
        ("tests/unit/test_x.py", SWALLOWED),
        ("tests/unit/test_x.py", "@pytest.mark.skipif(os.name != 'nt', reason='x')\ndef test_a(): ...\n"),
        ("memanga/gui/qml/A.qml", "/* Qt loses the size\n   https://bugreports.qt.io/browse/QTBUG-1 */\nItem {}\n"),
        ("tests/unit/test_x.py", "def test_a():\n    if os.name != 'nt':\n        pytest.skip('Windows only')\n"),
        ("memanga/gui/qml/A.qml", 'Text { text: "a // b /* c */" }\n'),
        ("memanga/gui/qml/A.qml", "Text { text: `// ${name}` }\n"),
        (CORE, "\ufeffx = 1\n"),
    ],
)
def test_ordinary_code_is_left_alone(patterns, path, text):
    assert patterns.judge({path: (None, text)}) == []


def test_old_patterns_stay_until_someone_removes_them(patterns):
    assert patterns.judge({CORE: (SWALLOWED, SWALLOWED + "x = 1\n")}) == []
    assert patterns.judge({CORE: (SWALLOWED, SWALLOWED * 2)}) != []


@pytest.mark.parametrize(("path", "mark"), [(CORE, "#"), ("memanga/gui/qml/A.qml", "//")])
def test_a_comment_beside_an_old_one_is_new(patterns, path, mark):
    old = f"{mark} an old note\n"
    (said,) = patterns.judge({path: (old, f"{mark} HACK\n{old}")})
    assert "comment went from 1 to 2" in said


def test_moved_code_is_not_new(patterns):
    moved = {CORE: (SWALLOWED, "x = 1\n"), "memanga/other.py": (None, SWALLOWED)}
    assert patterns.judge(moved) == []
    assert patterns.judge({CORE: (SWALLOWED, None), "memanga/other.py": (None, SWALLOWED)}) == []


def test_removed_code_does_not_pay_for_other_code(patterns):
    source = SWALLOWED.replace("work()", "fetch()")
    (said,) = patterns.judge({"memanga/old.py": (source, None), CORE: ("x = 1\n", "x = 1\n" + SWALLOWED)})
    assert said.startswith(f"{CORE}: broad-except went from 0 to 1 (line 4): ")


def test_one_removal_pays_for_one_copy(patterns):
    once = {"memanga/old.py": (SWALLOWED, None), "memanga/a.py": (None, SWALLOWED)}
    assert patterns.judge(once) == []
    assert len(patterns.judge({**once, "memanga/b.py": (None, SWALLOWED)})) == 1


def test_a_file_may_not_cross_the_limit_unseen(patterns):
    old = "x = 1\n" * 1378
    assert patterns.judge({CORE: (old, "x = 1\n" * 1500)}) == []
    (said,) = patterns.judge({CORE: (old, "x = 1\n" * 1900)})
    assert "long-file went from 1378 to 1900" in said


def test_a_long_file_may_not_grow_much(patterns):
    old = "x = 1\n" * 1600
    assert patterns.judge({CORE: (old, old + "y = 2\n" * 30)}) == []
    (said,) = patterns.judge({CORE: (old, old + "y = 2\n" * 31)})
    assert "long-file went from 1600 to 1631" in said


def test_a_long_file_may_be_renamed_but_not_grown_on_the_way(patterns):
    old = "x = 1\n" * 1600
    assert patterns.judge({CORE: (old, None), "memanga/other.py": (None, old)}) == []
    (said,) = patterns.judge({CORE: (old, None), "memanga/other.py": (None, old + "y = 2\n" * 31)})
    assert "memanga/other.py: long-file" in said


def test_code_may_move_from_a_long_file_into_its_own(patterns):
    kept, taken = "x = 1\n" * 1600, "y = 2\n" * 970
    split = {CORE: (kept + taken, kept), "memanga/other.py": (None, taken)}
    assert patterns.judge(split) == []
    split["memanga/other.py"] = (None, taken + "z = 3\n" * 31)
    assert len(patterns.judge(split)) == 1


def test_an_exception_needs_a_reason_a_day_and_a_link(patterns):
    head = "rule\tpath\treason\tlast day\tapproved at\n"
    link = "https://github.com/meellm/MeManga/pull/1"
    good = head + f"sleep\t{CORE}\tthe site asks for it\t2027-01-31\t{link}\n"
    assert patterns.exceptions(good, "2027-01-31") == {("sleep", CORE)}
    assert patterns.exceptions(good, "2027-02-01") == set()
    assert patterns.exceptions(good.replace("the site asks for it", " "), "2027-01-01") == set()
    assert patterns.exceptions(good.replace(link, "yes"), "2027-01-01") == set()
    slept = {CORE: (None, "import time\ntime.sleep(1)\n")}
    assert patterns.judge(slept, {("sleep", CORE)}) == []


@pytest.fixture
def checkout(tmp_path, patterns, monkeypatch):
    """A small repository whose branch starts at a commit called base."""

    def git(*args):
        who = ["-c", "user.name=T", "-c", "user.email=t@example.org", "-c", "commit.gpgsign=false"]
        subprocess.run(["git", *who, *args], cwd=tmp_path, check=True, capture_output=True)

    (tmp_path / "memanga").mkdir()
    (tmp_path / CORE).write_text(SWALLOWED, encoding="utf-8")
    git("init", "-q", "-b", "main")
    git("add", "-A")
    git("commit", "-qm", "base")
    git("tag", "base")
    monkeypatch.setattr(patterns, "ROOT", tmp_path)
    return tmp_path


def test_the_command_reads_committed_changed_and_new_files(patterns, checkout, capsys):
    assert patterns.main(["--base", "base"]) == 0
    (checkout / "memanga/new.py").write_text("import time\ntime.sleep(1)\n", encoding="utf-8")
    assert patterns.main(["--base", "base"]) == 1
    assert "memanga/new.py: sleep went from 0 to 1" in capsys.readouterr().out


def test_a_commit_is_not_held_up_by_a_file_outside_it(patterns, checkout):
    (checkout / "memanga/scratch.py").write_text(SWALLOWED, encoding="utf-8")
    assert patterns.main(["--base", "base"]) == 1
    assert patterns.main(["--base", "base", "--tracked"]) == 0
    subprocess.run(["git", "add", "-A"], cwd=checkout, check=True)
    assert patterns.main(["--base", "base", "--tracked"]) == 1


def test_merging_the_base_does_not_blame_the_branch_for_it(patterns, checkout):
    def git(*args):
        who = ["-c", "user.name=T", "-c", "user.email=t@example.org", "-c", "commit.gpgsign=false"]
        subprocess.run(["git", *who, *args], cwd=checkout, check=True, capture_output=True)

    git("switch", "-qc", "work")
    (checkout / "memanga/mine.py").write_text("x = 1\n", encoding="utf-8")
    git("add", "-A")
    git("commit", "-qm", "mine")
    git("switch", "-q", "main")
    (checkout / "memanga/theirs.py").write_text(SWALLOWED, encoding="utf-8")
    git("add", "-A")
    git("commit", "-qm", "theirs")
    git("switch", "-q", "work")
    git("merge", "--no-commit", "--no-ff", "main")
    assert patterns.main(["--base", "main", "--tracked"]) == 0
    (checkout / "memanga/mine.py").write_text(SWALLOWED, encoding="utf-8")
    assert patterns.main(["--base", "main", "--tracked"]) == 1


def test_fewer_asks_for_an_improvement(patterns, checkout, capsys):
    (checkout / "memanga/new.py").write_text("x = 1\n", encoding="utf-8")
    assert patterns.main(["--base", "base", "--fewer"]) == 1
    assert "removes none" in capsys.readouterr().out
    (checkout / CORE).write_text("work()\n", encoding="utf-8")
    assert patterns.main(["--base", "base", "--fewer"]) == 0


def test_an_unknown_base_is_not_a_pass(patterns, checkout, capsys):
    assert patterns.main(["--base", "nowhere"]) == 2
    assert "Cannot compare with nowhere" in capsys.readouterr().out


def test_a_file_that_does_not_parse_is_not_a_pass(patterns, checkout, capsys):
    (checkout / CORE).write_text("def (\n", encoding="utf-8")
    assert patterns.main(["--base", "base"]) == 1
    assert f"Cannot read {CORE}, line 1" in capsys.readouterr().out
