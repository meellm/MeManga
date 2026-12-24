"""Bad patterns may shrink but not grow.

    python scripts/check_patterns.py [--base REF] [--fewer] [--tracked]

Compares the files changed since REF (default: origin/main) with what they were
there. Old code is left alone; a change fails only for what it adds, and code that
only moved is not new. With --fewer it must also leave fewer than it found.

An exception goes in scripts/pattern_exceptions.tsv with a reason, its last day and a
link to where a maintainer agreed.
"""
from __future__ import annotations

import argparse
import ast
import datetime
import io
import re
import subprocess
import sys
import tokenize
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXCEPTIONS = Path(__file__).with_name("pattern_exceptions.tsv")
LONG, SLACK, NEW = 1500, 30, 800
Files = dict[str, tuple[str | None, str | None]]
FIX = {
    "broad-except": "catch the exceptions this call really raises, or re-raise; a swallowed error is a bug nobody sees",
    "sleep": "wait on the event, signal or cancel token instead of sleeping",
    "silenced-check": "fix what the linter or type checker reports instead of silencing it",
    "skipped-test": "make the test pass or delete it; a skipped test proves nothing",
    "unverified-tls": "never turn certificate checks off",
    "wrong-way-import": "the core must not know the screens: pass the value in, or move the code down "
                        "(gui may import the core, never cli; Qt stays in gui)",
    "qml-guess": "a Timer or Qt.callLater guesses when something is ready; bind to the property or signal that knows",
    "comment": "say it in a name, a type or a test. Only a comment with a link to something outside this project "
               "stays; one that explains a workaround means the cause is not fixed",
    "long-file": f"a new file holds at most {NEW} lines, and one over {LONG} may not grow; "
                 "put the new code in a module of its own that does one thing",
}


def broad(handler: ast.ExceptHandler) -> bool:
    names = handler.type.elts if isinstance(handler.type, ast.Tuple) else [handler.type]
    wide = any(n is None or getattr(n, "id", "") in ("Exception", "BaseException") for n in names)
    return wide and not any(isinstance(n, ast.Raise) for n in ast.walk(handler))


MARKS = re.compile(r"#!|#\s*(noqa|type:|pragma|fmt:|ruff:|nosec|-\*-)|//\s*qmllint|SPDX|Copyright")
QML_TEXT = re.compile(r'"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\'|`(?:\\.|[^`\\])*`|(//[^\n]*|/\*.*?\*/)', re.DOTALL)


def comment_lines(text: str, path: str) -> list[tuple[int, str]]:
    """(line, comment) for every line of every comment; text inside strings is none."""
    if not path.endswith(".qml"):
        tokens = tokenize.generate_tokens(io.StringIO(text).readline)
        return [(t.start[0], t.string) for t in tokens if t.type == tokenize.COMMENT]
    found = [(text.count("\n", 0, m.start()) + 1, m[1]) for m in QML_TEXT.finditer(text) if m[1]]
    return [(first + n, line) for first, comment in found for n, line in enumerate(comment.splitlines())]


def comments(text: str, path: str) -> int:
    """Comment lines, except notes to tools and blocks that hold a link."""
    blocks: list[list[str]] = []
    last = -1
    for number, line in comment_lines(text, path):
        if number > last + 1:
            blocks.append([])
        blocks[-1].append(line)
        last = number
    return sum(not MARKS.search(line) for block in blocks for line in block
               if not re.search("https?://", "".join(block)))


WEB = ("get", "post", "put", "patch", "delete", "head", "request", "stream", "Session", "Client", "AsyncClient")


def called(node: ast.AST) -> str:
    return ast.unparse(node.func) if isinstance(node, ast.Call) else ""


def imported(node: ast.AST, path: str) -> list[str]:
    """Full names of the modules an import statement reaches."""
    if isinstance(node, ast.Import):
        return [a.name for a in node.names]
    if not isinstance(node, ast.ImportFrom):
        return []
    above = path.split("/")[:-node.level] if node.level else []
    start = ".".join([*above, *([node.module] if node.module else [])])
    return [f"{start}.{a.name}" for a in node.names]


def wrong_way(name: str, path: str) -> bool:
    """Whether a module at `path` may not import `name`."""
    area = path.split("/")[1].removesuffix(".py") if path.startswith("memanga/") else ""
    if not area or area == "__main__":
        return False
    writes_the_cli_reference = area.endswith("_docs")
    screens = area.startswith("cli") or writes_the_cli_reference
    return (bool(re.match(r"memanga\.cli", name)) and not screens
            or bool(re.match(r"memanga\.gui\b", name)) and not screens and area != "gui"
            or name.startswith("PySide6") and area != "gui")


def count(text: str, path: str) -> dict[str, int]:
    text = text.removeprefix("\ufeff")
    if path.endswith(".qml"):
        return {"qml-guess": len(re.findall(r"\bTimer\s*\{|\bQt\.callLater\b", text)),
                "silenced-check": text.count("qmllint disable"), "comment": comments(text, path)}
    tree = ast.parse(text, path)
    nodes = list(ast.walk(tree))
    tests = path.startswith("tests/")
    return {
        "broad-except": 0 if tests else sum(isinstance(n, ast.ExceptHandler) and broad(n) for n in nodes),
        "sleep": sum(called(n) in ("time.sleep", "sleep") for n in nodes),
        "silenced-check": sum(bool(re.search(r"#\s*(type:\s*ignore|noqa)", c)) for _, c in comment_lines(text, path)),
        "skipped-test": sum(getattr(n, "attr", "") in ("skip", "xfail") and ast.unparse(n).startswith("pytest.mark.")
                            for n in nodes)
        + sum(called(line.value) == "pytest.skip" for n in nodes
              if isinstance(n, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef))
              for line in n.body if isinstance(line, ast.Expr)),
        "unverified-tls": sum(k.arg == "verify" and getattr(k.value, "value", None) is False
                              for n in nodes if called(n).split(".")[-1] in WEB for k in getattr(n, "keywords", [])),
        "comment": comments(text, path),
        "wrong-way-import": sum(wrong_way(name, path) for n in nodes for name in imported(n, path)),
    }


def compare(path: str, old: str | None, new: str) -> list[tuple[str, int, int]]:
    """Rules this change makes worse, with the counts."""
    now = count(new, path)
    before = count(old, path) if old is not None else dict.fromkeys(now, 0)
    worse = [(rule, before[rule], now[rule]) for rule in now if now[rule] > before[rule]]
    size, was = len(new.splitlines()), len((old or "").splitlines())
    if not path.startswith("tests/"):
        if old is None and size > NEW or was > LONG and size > was + SLACK:
            worse.append(("long-file", was, size))
    return worse


def exceptions(text: str, today: str) -> set[tuple[str, str]]:
    """(rule, path) pairs that are complete and not past their last day."""
    rows = [line.split("\t") for line in text.splitlines()[1:] if line.count("\t") == 4]
    return {(rule, path) for rule, path, reason, until, link in rows
            if reason.strip() and until >= today and link.startswith("https://")}


def judge(files: Files, allowed: set[tuple[str, str]] | frozenset = frozenset()) -> list[str]:
    """Complaints about {path: (old text or None, new text or None)}.

    A rule fails only when the whole change adds to it, so moved code is not new.
    """
    worse: list[tuple[str, str, int, int]] = []
    total: Counter[str] = Counter()
    lost = [len((old or "").splitlines()) - len((new or "").splitlines()) for old, new in files.values()]
    for path, (old, new) in files.items():
        if new is None:
            total.subtract(count(old or "", path))
            continue
        now, before = count(new, path), count(old, path) if old is not None else {}
        total.update({rule: now[rule] - before.get(rule, 0) for rule in now if (rule, path) not in allowed})
        for rule, was, size in compare(path, old, new):
            moved = rule == "long-file" and old is None and any(size <= lines + SLACK for lines in lost)
            if not moved and (rule, path) not in allowed:
                worse.append((path, rule, was, size))
    return [f"{path}: {rule} went from {was} to {now}: {FIX[rule]}" for path, rule, was, now in worse
            if rule == "long-file" or total[rule] > 0]


def totals(files: Files, side: int) -> Counter[str]:
    """How many of each pattern the changed files hold before (0) or after (1)."""
    found: Counter[str] = Counter()
    for path, pair in files.items():
        found.update(count(pair[side] or "", path))
    return found


def git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, encoding="utf-8", check=True).stdout


def at(base: str, path: str) -> str | None:
    show = ["git", "show", f"{base}:{path}"]
    done = subprocess.run(show, cwd=ROOT, capture_output=True, encoding="utf-8", check=False)
    return done.stdout if done.returncode == 0 else None


def start(ref: str) -> str:
    """The commit this work left `ref` at, also while a merge is being committed."""
    merging = ["MERGE_HEAD"] if (ROOT / git("rev-parse", "--git-path", "MERGE_HEAD").strip()).is_file() else []
    return git("merge-base", ref, "HEAD", *merging).strip()


def changed(base: str, untracked: bool = True) -> Files:
    """Every changed Python and QML file: (text at the base, text now)."""
    kinds = ["*.py", "*.qml"]
    names = git("diff", "-z", "--name-only", "--no-renames", base, "--", *kinds)
    if untracked:
        names += git("ls-files", "-z", "--others", "--exclude-standard", "--", *kinds)
    out: Files = {}
    for path in sorted(set(filter(None, names.split("\0")))):
        file = ROOT / path
        out[path] = at(base, path), file.read_text(encoding="utf-8") if file.is_file() else None
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Refuse bad patterns that a change adds.")
    parser.add_argument("--base", default="origin/main", help="what to compare with (default: origin/main)")
    parser.add_argument("--fewer", action="store_true", help="the change must also remove some")
    parser.add_argument("--tracked", action="store_true", help="leave out files git does not know yet")
    a = parser.parse_args(argv)
    try:
        files = changed(start(a.base), untracked=not a.tracked)
    except subprocess.CalledProcessError as error:
        print(f"Cannot compare with {a.base}: {error.stderr.strip()}")
        return 2
    allowed = exceptions(EXCEPTIONS.read_text(encoding="utf-8"), datetime.date.today().isoformat())
    try:
        said = judge(files, allowed)
        before, after = totals(files, 0), totals(files, 1)
    except SyntaxError as error:
        print(f"Cannot read {error.filename}, line {error.lineno}: {error.msg}")
        return 1
    if a.fewer and not said and not any(after[rule] < before[rule] for rule in before):
        said = ["this change removes none of the patterns it was meant to reduce"]
    print("\n".join(said) or f"No new bad patterns in {len(files)} changed file(s).")
    return int(bool(said))


if __name__ == "__main__":
    sys.exit(main())
