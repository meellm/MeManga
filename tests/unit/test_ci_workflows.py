"""Static checks for the routine CI, the dependency audit, the scraper
health run, the documentation site and how the release workflow depends
on them (#255, #317, #285, #385, #423, #320)."""
from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = ROOT / ".github" / "workflows"


def _load(name):
    return yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))


def _triggers(data):
    # YAML 1.1 reads the bare key `on` as True.
    return data.get("on", data.get(True))


def _runs(job):
    return [step.get("run", "") for step in job.get("steps", [])]


def _pytest_runs(job):
    return [line for run in _runs(job) for line in run.splitlines()
            if "-m pytest" in line]


@pytest.fixture(scope="module")
def ci():
    return _load("ci.yml")


@pytest.fixture(scope="module")
def release():
    return _load("release.yml")


@pytest.fixture(scope="module")
def desktop():
    return _load("desktop-build.yml")


@pytest.fixture(scope="module")
def audit():
    return _load("dependency-audit.yml")


# ─── Routine CI ─────────────────────────────────────────────────────────

def test_ci_runs_on_main_and_for_the_release(ci):
    on = _triggers(ci)
    assert on["push"]["branches"] == ["main", "release/**", "feat/**"]
    assert on["pull_request"]["branches"] == ["main", "release/**"]
    assert "workflow_call" in on
    assert ci["permissions"] == {"contents": "read"}
    # Whole suite on every docs change too: tests read README.md and
    # CHANGELOG.md, so no path filter.
    assert "paths" not in on["push"] and "paths" not in on["pull_request"]


def test_ci_cancels_only_superseded_pull_request_runs(ci):
    assert ci["concurrency"]["cancel-in-progress"] == (
        "${{ github.event_name == 'pull_request' }}")


def test_ci_steps_fail_on_the_first_failed_command(ci):
    assert ci["defaults"]["run"]["shell"] == "bash"


def test_every_ci_job_has_a_timeout(ci):
    for name, job in ci["jobs"].items():
        assert isinstance(job.get("timeout-minutes"), int), name


def _shards(ci):
    """shard -> (selected paths, --ignore paths) of its pytest run."""
    shards = {}
    for cell in ci["jobs"]["tests"]["strategy"]["matrix"]["include"]:
        args = shlex.split(cell["paths"])
        ignored = [a.split("=", 1)[1] for a in args if a.startswith("--ignore=")]
        selected = [a for a in args if not a.startswith("-")]
        shards[cell["shard"]] = (selected, ignored)
    return shards


def _under(path, roots):
    return any(path == root or path.startswith(root + "/") for root in roots)


def test_every_test_file_runs_in_exactly_one_linux_shard(ci):
    # The full suite runs once, split by path: a new test file or folder
    # must land in a shard, and no file may run twice.
    shards = _shards(ci)
    files = sorted(p.relative_to(ROOT).as_posix()
                   for p in (ROOT / "tests").rglob("test_*.py"))
    assert files
    for path in files:
        owners = [name for name, (selected, ignored) in shards.items()
                  if _under(path, selected) and not _under(path, ignored)]
        assert len(owners) == 1, (path, owners)


def test_setup_heavy_shards_hand_out_single_tests(ci):
    # The GUI and integration tests build the main window per test; with
    # one file per worker the largest file alone sets the shard's time.
    for cell in ci["jobs"]["tests"]["strategy"]["matrix"]["include"]:
        selected, _ = _shards(ci)[cell["shard"]]
        if any(_under(p, ["tests/unit/gui", "tests/integration", "tests/qml"])
               for p in selected):
            assert cell["dist"] == "worksteal", cell["shard"]
    (line,) = _pytest_runs(ci["jobs"]["tests"])
    assert "--dist ${{ matrix.dist }} ${{ matrix.paths }}" in line


def test_qml_engine_tests_run_only_where_they_are_enabled(ci):
    # The QML engine tests skip themselves unless MEMANGA_QML_TESTS=1: one
    # Linux shard and the Windows and macOS qml-compat cells enable them
    # (qml-newest-qt too, see below).
    cells = ci["jobs"]["tests"]["strategy"]["matrix"]["include"]
    enabled = [c for c in cells if c.get("qml") == "1"]
    assert len(enabled) == 1
    assert enabled[0]["paths"] == "tests/qml"
    (run,) = [s for s in ci["jobs"]["tests"]["steps"] if s.get("name") == "Run tests"]
    assert run["env"]["MEMANGA_QML_TESTS"] == "${{ matrix.qml || '0' }}"
    assert run["env"]["QT_QUICK_BACKEND"] == "software"
    job = ci["jobs"]["qml-compat"]
    assert job["runs-on"] == "${{ matrix.os }}"
    assert job["strategy"]["matrix"]["os"] == ["windows-latest", "macos-26-intel"]
    assert job["env"]["MEMANGA_QML_TESTS"] == "1"
    (line,) = _pytest_runs(job)
    selected = [a for a in shlex.split(line) if a.startswith("tests/")]
    assert selected == ["tests/qml"]


# The newest PySide6 that a fresh `pip install memanga[gui]` gets. Bumped
# by hand at each release, together with NEWEST_PYSIDE6 in ci.yml.
NEWEST_PYSIDE6 = "6.12.1"


def _version(text):
    return tuple(int(part) for part in text.split("."))


def test_qml_tests_also_run_on_the_pinned_newest_pyside6(ci):
    # The lock tests an older PySide6 than new installs get: one Linux job
    # runs the QML engine tests on a pinned newest release. It is a normal
    # gate (no continue-on-error) and nothing in it floats, so only a
    # commit can turn it red.
    job = ci["jobs"]["qml-newest-qt"]
    assert job["runs-on"] == "ubuntu-24.04"
    assert "strategy" not in job
    assert "continue-on-error" not in job
    assert not [s for s in job["steps"] if "continue-on-error" in s]
    assert job["env"] == {"NEWEST_PYSIDE6": NEWEST_PYSIDE6,
                          "MEMANGA_QML_TESTS": "1",
                          "QT_QPA_PLATFORM": "offscreen",
                          "QT_QUICK_BACKEND": "software"}
    (setup,) = [s for s in job["steps"]
                if str(s.get("uses", "")).startswith("actions/setup-python@")]
    assert setup["with"]["python-version"] == "3.12"
    lock = (ROOT / "requirements" / "dev.txt").read_text(encoding="utf-8")
    locked = re.search(r"^pyside6==([\d.]+) ", lock, re.M).group(1)
    assert _version(NEWEST_PYSIDE6) > _version(locked)
    # The lock installs with its hashes, then a second pip command without
    # hashes or constraints upgrades PySide6: since 6.12 it pulls
    # distributions the lock does not list.
    runs = _runs(job)
    (lock_install,) = [i for i, r in enumerate(runs)
                       if "--require-hashes -r requirements/dev.txt" in r]
    (upgrade,) = [i for i, r in enumerate(runs) if "PySide6==" in r]
    (tests,) = [i for i, r in enumerate(runs) if "-m pytest" in r]
    assert lock_install < upgrade < tests
    lines = runs[upgrade].splitlines()
    assert lines[0] == 'python -m pip install --upgrade "PySide6==$NEWEST_PYSIDE6"'
    assert "python -m pip check" in lines
    # The log shows what ran, read from the package metadata and from Qt
    # itself: PySide6 6.12 has no PySide6.__version__.
    assert "version('PySide6')" in runs[upgrade]
    assert "QtCore.qVersion()" in runs[upgrade]
    assert "PySide6.__version__" not in runs[upgrade]
    for line in "\n".join(runs).splitlines():
        if "pip install" in line and "pyside6" in line.lower():
            assert "PySide6==" in line, line
            assert "--require-hashes" not in line and " -c " not in line, line
    assert "PIP_REQUIRE_HASHES" not in str(ci)
    (line,) = _pytest_runs(job)
    selected = [a for a in shlex.split(line) if a.startswith("tests/")]
    assert selected == ["tests/qml"]
    # pytest-qt's report header reads PySide6.__version__, which 6.12 no
    # longer has: the run skips the header there, and only there.
    assert "--no-header" in shlex.split(line)
    for name in ("tests", "qml-compat"):
        for other in _pytest_runs(ci["jobs"][name]):
            assert "--no-header" not in other, (name, other)


def test_a_test_that_stops_prints_its_stacks(ci):
    # A worker stuck in one test prints its Python stacks after 300 s;
    # nothing is stopped by it.
    for name in ("tests", "qml-compat", "qml-newest-qt"):
        lines = _pytest_runs(ci["jobs"][name])
        assert lines, name
        for line in lines:
            assert "-o faulthandler_timeout=300" in line, (name, line)
            assert "-n auto" in line, (name, line)


def test_a_stuck_qml_shard_ends_with_a_native_dump(ci):
    # Linux qml shard only: past its deadline every thread of pytest and
    # its workers is dumped with gdb, then they are aborted (Python stacks
    # too), well before the job's timeout.
    job = ci["jobs"]["tests"]
    (run,) = [s for s in job["steps"] if s.get("name") == "Run tests"]
    assert run["env"]["HANG_DEADLINE_S"] == "${{ matrix.qml == '1' && '900' || '' }}"
    deadline = int(re.search(r"&& '(\d+)'", run["env"]["HANG_DEADLINE_S"]).group(1))
    assert 0 < deadline < job["timeout-minutes"] * 60
    assert deadline <= 900  # about four times a green run: a hang wastes little
    text = run["run"]
    assert 'thread apply all bt' in text and "-ABRT" in text
    assert 'sleep "$HANG_DEADLINE_S"' in text
    assert text.splitlines()[-1] == 'exit "$status"'  # pytest's own result
    # Only this run's pytest and its descendants, found by PID: no
    # process is picked by a command line that mentions pytest.
    assert "-f pytest" not in text
    assert "pgrep -P" in text
    # pytest runs in the foreground: a background command of the step's
    # shell starts with SIGINT ignored, and the tests that send SIGINT
    # would never end. A wrapper writes the PID and becomes pytest.
    (pytest_line,) = _pytest_runs(job)
    wrapper = "bash -c 'echo \"$$\" > \"$0\"; exec \"$@\"' \"$pid_file\" python -m pytest "
    assert pytest_line.strip().startswith(wrapper)
    assert pytest_line.rstrip().endswith("|| status=$?")
    assert "$!" not in text.replace("watcher=$!", "")  # nothing else in the background
    assert 'cat "$pid_file"' in text
    assert text.index("watcher=$!") < text.index("python -m pytest")
    (debugger,) = [s for s in job["steps"]
                   if s.get("name") == "Install the debugger for a hang dump"]
    assert debugger["if"] == "matrix.qml == '1'"
    assert debugger["continue-on-error"] is True
    names = [s.get("name") for s in job["steps"]]
    assert names.index("Install the debugger for a hang dump") < names.index("Run tests")
    for other in ("compat", "compat-macos", "qml-compat", "qml-newest-qt"):
        assert "HANG_DEADLINE_S" not in str(ci["jobs"][other]), other


def test_quick_tests_are_left_out_of_the_gui_shard(ci):
    shards = _shards(ci)
    assert shards["gui"] == (["tests/unit/gui"], ["tests/unit/gui/quick"])
    assert shards["quick"] == (["tests/unit/gui/quick"], [])


def test_the_linux_shards_are_named(ci):
    # Branch protection requires the checks by these names.
    cells = ci["jobs"]["tests"]["strategy"]["matrix"]["include"]
    assert [c["shard"] for c in cells] == ["core", "gui", "quick", "qml", "integration"]


def test_linux_shards_run_the_release_python(ci):
    job = ci["jobs"]["tests"]
    assert job["runs-on"] == "ubuntu-latest"
    (setup,) = [s for s in job["steps"]
                if str(s.get("uses", "")).startswith("actions/setup-python@")]
    assert setup["with"]["python-version"] == "3.12"


def test_ci_keeps_the_default_marker_selection(ci):
    # The live/health probes stay out of routine CI.
    for name, job in ci["jobs"].items():
        for line in _pytest_runs(job):
            assert " -m " not in line.replace("-m pytest", ""), (name, line)
            assert "-n auto" in line, (name, line)


def test_core_tests_cover_the_supported_python_range(ci):
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    # The minor version of the floor: setup-python's "3.10" is its newest
    # patch release.
    floor = re.search(r'requires-python = ">=(\d+\.\d+)(?:\.\d+)?"', pyproject).group(1)
    newest = max(re.findall(r'Python :: (3\.\d+)"', pyproject),
                 key=lambda v: int(v.split(".")[1]))
    cells = ci["jobs"]["compat"]["strategy"]["matrix"]["include"]
    linux = {c["python"] for c in cells if c["os"] == "ubuntu-latest"}
    assert {floor, newest} <= linux
    assert {"os": "windows-latest", "python": "3.12"} in cells


def test_macos_core_tests_run_on_intel_for_every_event(ci):
    # GitHub's Apple silicon runners can cancel a queued job unstarted; the
    # Intel runner gets one and runs the same BSD tools, pull requests too.
    job = ci["jobs"]["compat-macos"]
    assert job["runs-on"] == "macos-26-intel"
    assert job["name"] == "core tests (macos-26-intel, 3.12)"
    assert "if" not in job
    assert _pytest_runs(job) == _pytest_runs(ci["jobs"]["compat"])


@pytest.fixture(scope="module")
def rerun():
    return _load("rerun-unstarted.yml")


def test_rerun_follows_failed_release_ci_and_desktop_runs_up_to_attempt_12(
        rerun, ci, release, desktop):
    assert _triggers(rerun) == {"workflow_run": {
        "workflows": [release["name"], ci["name"], desktop["name"]],
        "types": ["completed"]}}
    (job,) = rerun["jobs"].values()
    condition = " ".join(job["if"].split())
    for part in ("(github.event.workflow_run.conclusion == 'failure' ||"
                 " github.event.workflow_run.conclusion == 'cancelled') &&",
                 "github.event.workflow_run.head_repository.full_name"
                 " == github.repository",
                 "github.event.workflow_run.run_attempt < 12"):
        assert part in condition, part


def test_rerun_only_reads_and_reruns_runs(rerun):
    # No checkout, no action, no secret: nothing of the repository runs
    # with the token that can re-run workflows.
    assert rerun["permissions"] == {"actions": "write", "contents": "read"}
    (job,) = rerun["jobs"].values()
    assert "permissions" not in job
    assert all("uses" not in step for step in job["steps"])
    text = (WORKFLOWS / "rerun-unstarted.yml").read_text(encoding="utf-8")
    assert "secrets." not in text and "checkout" not in text
    assert job["env"]["GH_TOKEN"] == "${{ github.token }}"


def test_rerun_only_when_no_failed_job_completed_a_step(rerun):
    (job,) = rerun["jobs"].values()
    check, again = job["steps"]
    assert ('select(.conclusion != "success" and .conclusion != "skipped")'
            in check["run"])
    for part in ('(.conclusion == "cancelled" and all(.steps[]; .status != "completed"))',
                 '((.runner_id // 0) == 0 and env.RUN_CONCLUSION == "failure")',
                 "((.completed_at | fromdate) - (.started_at | fromdate) >= 29 * 60)",
                 "select(($nothing_ran and ($no_runner or $frozen)) | not)"):
        assert part in check["run"], part
    assert "/attempts/$RUN_ATTEMPT/jobs" in check["run"]
    assert again["if"] == f"steps.{check['id']}.outputs.rerun == 'true'"
    assert again["run"].splitlines()[-1] == 'gh run rerun "$RUN_ID" --failed'


def test_a_job_is_called_frozen_only_near_its_time_limit(ci):
    jobs = [ci["jobs"][name] for name in ("compat-macos", "qml-compat")]
    assert min(job["timeout-minutes"] for job in jobs) >= 30


@pytest.mark.skipif(sys.platform == "win32", reason="the step runs in bash on Linux")
@pytest.mark.parametrize(("event", "newest", "again"), [
    ("pull_request", "7", True), ("pull_request", "8", False), ("push", "8", True)])
def test_a_replaced_pull_request_run_is_left_alone(rerun, tmp_path, event, newest, again):
    (job,) = rerun["jobs"].values()
    script = tmp_path / "step.sh"
    script.write_text("sleep() { :; }\n"
                      'gh() { [ "$1" = api ] && echo "$NEWEST" || echo "gh $*"; }\n'
                      + job["steps"][1]["run"], encoding="utf-8")
    done = subprocess.run(
        ["bash", "-eo", "pipefail", str(script)], capture_output=True, text=True, check=True,
        env={"PATH": os.environ["PATH"], "RUN_ID": "7", "RUN_ATTEMPT": "1", "NEWEST": newest,
             "GH_REPO": "o/r", "WORKFLOW_ID": "1", "RUN_BRANCH": "b", "RUN_EVENT": event})
    assert ("gh run rerun 7 --failed" in done.stdout) is again


def test_test_jobs_install_the_hashed_dev_lock(ci):
    for name in ("tests", "compat", "compat-macos", "qml-newest-qt"):
        runs = "\n".join(_runs(ci["jobs"][name]))
        assert "python -m pip install --require-hashes -r requirements/dev.txt" in runs
        assert "python -m pip install --no-deps -e ." in runs


def test_package_mirror_stall_fails_fast(ci):
    # A stalled Ubuntu mirror held a test shard in apt-get until the job
    # timeout; every apt step now has its own short timeout and retries.
    steps = [s for job in ci["jobs"].values() for s in job.get("steps", [])
             if "apt-get" in s.get("run", "")]
    assert steps
    for step in steps:
        assert step["timeout-minutes"] <= 10, step["name"]
        assert "Acquire::http::Timeout=" in step["run"], step["name"]
        for line in step["run"].splitlines():
            if "apt-get" in line:
                assert "$apt_options" in line, line


_QT_STEPS = ("Name the Qt system package cache", "Restore the Qt system packages",
             "Install Linux system libraries for Qt", "Keep the Qt system packages")


def _qt_steps(job):
    return [s for s in job["steps"] if s.get("name") in _QT_STEPS]


def test_linux_jobs_install_qt_libraries_from_a_per_image_cache(ci):
    # The mirror ran at about 40 kB/s and held the step past ten minutes;
    # a runner image seen before installs its cached packages offline.
    steps = _qt_steps(ci["jobs"]["tests"])
    assert [s["name"] for s in steps] == list(_QT_STEPS)
    assert _qt_steps(ci["jobs"]["compat"]) == steps
    assert _qt_steps(ci["jobs"]["qml-newest-qt"]) == steps
    key, restore, install, save = steps
    assert all(s["if"].startswith("runner.os == 'Linux'") for s in steps)
    for name in ("ImageOS", "ImageVersion", "RUNNER_ARCH", "QT_SYSTEM_PACKAGES"):
        assert name in key["run"], name
    assert restore["uses"].startswith("actions/cache/restore@")
    assert save["uses"].startswith("actions/cache/save@")
    for step in (restore, save):
        # No restore-keys: packages of another image would not fit.
        assert step["with"] == {"path": "~/qt-debs",
                                "key": "${{ steps.qt-debs-key.outputs.key }}"}
    assert save["if"] == ("runner.os == 'Linux' && "
                          "steps.qt-debs.outputs.cache-hit != 'true'")
    run = install["run"]
    assert install["env"] == {"CACHE_HIT": "${{ steps.qt-debs.outputs.cache-hit }}"}
    assert "Acquire::Languages=none" in run
    assert "--download-only --no-install-recommends" in run
    assert 'dpkg -i "${packages[@]}"' in run


def test_qt_packages_cover_what_the_offscreen_platform_loads(ci):
    # Every test runs on Qt's offscreen platform, so the xcb libraries of
    # the desktop platform are not installed; the step checks that the
    # libraries Qt links against are there after the install.
    conftest = (ROOT / "tests" / "conftest.py").read_text(encoding="utf-8")
    assert 'os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")' in conftest
    assert ci["jobs"]["qml-compat"]["env"]["QT_QPA_PLATFORM"] == "offscreen"
    packages = ci["env"]["QT_SYSTEM_PACKAGES"].split()
    assert {"libegl1", "libgl1", "libxkbcommon0", "libfontconfig1",
            "libdbus-1-3"} <= set(packages)
    assert not [p for p in packages if "xcb" in p]
    run = "\n".join(s["run"] for s in _qt_steps(ci["jobs"]["tests"]) if "run" in s)
    for lib in ("libEGL.so.1", "libGL.so.1", "libX11.so.6", "libxkbcommon.so.0",
                "libfontconfig.so.1", "libdbus-1.so.3"):
        assert lib in run, lib



def test_qml_lint_fails_on_any_warning(ci):
    # The backend types come from the checked-in packaging/qmltypes copy,
    # so a QML warning fails the run like any other check.
    job = ci["jobs"]["qmllint"]
    assert isinstance(job["timeout-minutes"], int)
    runs = "\n".join(_runs(job))
    assert "python -m pip install --require-hashes -r requirements/dev.txt" in runs
    assert re.search(r"pyside6-qmllint -I memanga/gui/qml -I packaging/qmltypes"
                     r" \\\s+--max-warnings 0", runs)
    assert "git ls-files -z 'memanga/gui/qml/*.qml'" in runs
    assert [name for name, other in ci["jobs"].items()
            if "continue-on-error" in other] == []
    ini = (ROOT / ".qmllint.ini").read_text(encoding="utf-8")
    for category in ("ImportFailure", "MissingType", "UnqualifiedAccess",
                     "UnresolvedType"):
        assert f"{category}=warning" in ini, category


def test_qml_strings_extract_for_translation(ci):
    (step,) = [s for s in ci["jobs"]["qmllint"]["steps"]
               if "pyside6-lupdate" in s.get("run", "")]
    run = step["run"]
    assert ('pyside6-lupdate -extensions qml memanga/gui/qml -ts "$RUNNER_TEMP/memanga.ts"'
            in run)
    assert "grep -Ei" in run and "exit 1" in run

def test_lint_installs_ruff_from_its_hashed_wheel(ci):
    (run,) = [r for r in _runs(ci["jobs"]["lint"]) if "ruff" in r]
    assert re.search(r'"ruff==[\d.]+ --hash=sha256:[0-9a-f]{64}"', run)
    assert "--require-hashes --only-binary :all:" in run
    assert "ruff check" in run


def test_every_pull_request_is_compared_with_its_base():
    workflow = _load("patterns.yml")
    assert _triggers(workflow) == {"pull_request": None}
    assert workflow["permissions"] == {"contents": "read"}
    job = workflow["jobs"]["patterns"]
    assert job["timeout-minutes"] == 5
    checkout, _, check = job["steps"]
    assert checkout["with"]["fetch-depth"] == 0
    assert check["run"] == 'python scripts/check_patterns.py --base "origin/$BASE"'
    assert check["env"] == {"BASE": "${{ github.base_ref }}"}


def test_package_job_builds_checks_and_starts_the_wheel(ci):
    runs = "\n".join(_runs(ci["jobs"]["package"]))
    for command in ('"build==', "pyproject-build --outdir dist .",
                    "dist/memanga-*.tar.gz", "dist/memanga-*-py3-none-any.whl",
                    "twine check --strict dist/*",
                    "--require-hashes -r requirements/cli.txt",
                    "--no-deps dist/memanga-*-py3-none-any.whl", "-m pip check",
                    'bin/memanga" --help'):
        assert command in runs, command


def _python_modules(run):
    return re.findall(r"\bpython3?(?:\s+-[A-Za-z]+)*\s+-m\s+([\w.]+)", run)


def test_python_m_finds_the_intended_module_in_every_workflow():
    # From the checkout, `python -m NAME` runs a repository-root NAME.py
    # before an installed package: `python -m build` ran the desktop dev
    # build (build.py) instead of the sdist/wheel builder.
    shadowing = {p.stem for p in ROOT.glob("*.py")}
    assert "build" in shadowing
    checked = 0
    for workflow in sorted(WORKFLOWS.glob("*.yml")):
        data = _load(workflow.name)
        for name, job in data["jobs"].items():
            for run in _runs(job):
                for module in _python_modules(run):
                    checked += 1
                    assert module.split(".")[0] not in shadowing, (
                        workflow.name, name, module)
    assert checked


def test_python_module_pattern_reads_flags():
    assert _python_modules("python -m build") == ["build"]
    assert _python_modules('python3 -I -m pip install x') == ["pip"]
    assert _python_modules('"$env_python" -m pip check') == []
    assert _python_modules("pyproject-build --outdir dist .") == []


# ─── Release gating ─────────────────────────────────────────────────────

def test_release_publishes_only_after_the_tests_and_builds(release):
    jobs = release["jobs"]
    assert jobs["tests"]["uses"] == "./.github/workflows/ci.yml"
    # The dependency audit reports only (#320); the release does not wait
    # for it.
    assert "audit" not in jobs
    assert not any("dependency-audit.yml" in str(job.get("uses", ""))
                   for job in jobs.values())
    assert set(jobs["release"]["needs"]) == {"build", "tests", "pypi-check"}
    # The builds still start right away, in parallel with the tests.
    assert jobs["build"]["needs"] == "locks"
    assert jobs["build"]["uses"] == "./.github/workflows/desktop-build.yml"
    # Nothing skipped is accepted: every job needs its jobs to succeed.
    for name, job in jobs.items():
        if name != "publish-pypi":
            assert "if" not in job, name


def test_changelog_section_is_checked_before_anything_else_runs(release):
    # A tag without release notes fails in seconds, before the tests and
    # the release builds spend their minutes.
    jobs = release["jobs"]
    notes = jobs["notes"]
    assert "needs" not in notes
    assert notes["permissions"] == {"contents": "read"}
    changelog, announcement = [r.strip() for r in _runs(notes) if r]
    assert changelog == (
        'python3 scripts/release_notes.py "$RELEASE_TAG" > /dev/null')
    assert announcement == (
        "grep -q '[^[:space:]]' "
        '".github/release-announcements/${RELEASE_TAG}.md"')
    for name in ("tests", "locks"):
        assert jobs[name]["needs"] == "notes", name
    # Every other job waits for it, directly or through another job.
    def waits(name, seen=()):
        needs = jobs[name].get("needs", [])
        needs = [needs] if isinstance(needs, str) else needs
        return "notes" in needs or any(waits(n, seen + (name,)) for n in needs
                                       if n not in seen)
    for name in jobs:
        if name != "notes":
            assert waits(name), name


def test_only_the_release_job_can_write(release):
    assert release["permissions"] == {"contents": "read"}
    for name, job in release["jobs"].items():
        permissions = job.get("permissions", {})
        if name == "release":
            # The release, and the attestation of its files (#320).
            assert permissions == {"contents": "write", "id-token": "write",
                                   "attestations": "write",
                                   "artifact-metadata": "write"}
        elif name == "publish-pypi":
            # Its PyPI identity, and no access to the repository.
            assert permissions == {"id-token": "write"}
        else:
            assert "write" not in permissions.values(), name


def test_release_body_is_the_tag_announcement_with_the_licenses_line(release):
    # #320: the announcement, then the third-party licenses line; the
    # CHANGELOG section is not the release text.
    steps = release["jobs"]["release"]["steps"]
    (write,) = [s for s in steps if "scripts/release_notes.py" in s.get("run", "")]
    assert " ".join(write["run"].replace("\\\n", " ").split()).startswith(
        'python3 scripts/release_notes.py "$RELEASE_TAG" '
        '--announcement ".github/release-announcements/${RELEASE_TAG}.md" '
        '--output "$RUNNER_TEMP/release-body.md"')
    (publish,) = [s for s in steps
                  if str(s.get("uses", "")).startswith("softprops/action-gh-release@")]
    with_ = publish["with"]
    assert with_["tag_name"] == "${{ env.RELEASE_TAG }}"
    assert "target_commitish" not in with_
    assert with_["body_path"] == "${{ runner.temp }}/release-body.md"
    assert with_["generate_release_notes"] is False
    assert with_["files"] == "release/*"
    assert with_["fail_on_unmatched_files"] is True
    assert steps.index(write) < steps.index(publish)
    assert str(steps[0].get("uses", "")).startswith("actions/checkout@")


ATTEST = "actions/attest@1e69f48acb82d1966a394da916b4c1698aa569d6"


def test_release_job_checks_sums_and_attests_before_publishing(release):
    steps = release["jobs"]["release"]["steps"]
    names = [s["name"] for s in steps]
    assert names == [
        "Checkout",
        "Download the app artifacts",
        "Assemble the release files and SHA256SUMS",
        "Check SHA256SUMS with sha256sum",
        "Attest the build provenance of the downloads",
        "Render the Homebrew cask",
        "Upload the Homebrew cask",
        "Write the release text",
        "Create GitHub Release",
    ]
    by_name = {s["name"]: s for s in steps}
    assert by_name["Download the app artifacts"]["with"] == {
        "pattern": "MeManga-*", "path": "artifacts/"}
    assert by_name["Assemble the release files and SHA256SUMS"]["run"].strip() == (
        "python3 packaging/release_assets.py assemble --artifacts artifacts --release release")
    check = by_name["Check SHA256SUMS with sha256sum"]
    assert check["working-directory"] == "release"
    assert "LC_ALL=C sha256sum --check --strict SHA256SUMS" in check["run"]
    # actions/attest v4.2.2, pinned by its commit, over every listed file.
    attest = by_name["Attest the build provenance of the downloads"]
    assert attest["uses"] == ATTEST
    assert attest["with"] == {"subject-checksums": "release/SHA256SUMS"}
    text = (WORKFLOWS / "release.yml").read_text(encoding="utf-8")
    assert f"uses: {ATTEST} # v4.2.2" in text


def test_release_renders_the_cask_and_pushes_it_only_when_configured(release):
    release_steps = {s["name"]: s for s in release["jobs"]["release"]["steps"]}
    render = " ".join(release_steps["Render the Homebrew cask"]["run"]
                      .replace("\\\n", " ").split())
    assert ('python3 packaging/homebrew/render_cask.py --version "$RELEASE_TAG" '
            '--sums release/SHA256SUMS --out homebrew-cask/memanga.rb') in render
    upload = release_steps["Upload the Homebrew cask"]
    assert upload["uses"] == "actions/upload-artifact@v7"
    # Not MeManga-*, so never a release file.
    assert upload["with"]["name"] == "homebrew-cask"
    assert upload["with"]["path"] == "homebrew-cask/memanga.rb"
    # The release job holds no credential: the push is its own job.
    assert "secrets." not in str(release["jobs"]["release"])
    tap_job = release["jobs"]["homebrew-tap"]
    assert tap_job["needs"] == "release"
    assert tap_job["permissions"] == {"contents": "read"}
    assert "if" not in tap_job and "continue-on-error" not in tap_job
    assert [s["name"] for s in tap_job["steps"]] == [
        "Checkout",
        "Download the Homebrew cask",
        "Check for the Homebrew tap credential",
        "Push the cask to the Homebrew tap",
    ]
    steps = {s["name"]: s for s in tap_job["steps"]}
    download = steps["Download the Homebrew cask"]
    assert download["uses"] == "actions/download-artifact@v8"
    assert download["with"] == {"name": "homebrew-cask", "path": "homebrew-cask"}
    detect = steps["Check for the Homebrew tap credential"]
    assert detect["id"] == "tap"
    assert detect["env"] == {"HOMEBREW_TAP_TOKEN": "${{ secrets.HOMEBREW_TAP_TOKEN }}"}
    assert '[ -z "$HOMEBREW_TAP_TOKEN" ]' in detect["run"]
    assert r'^v[0-9]+\.[0-9]+\.[0-9]+$' in detect["run"]
    assert detect["run"].count('echo "push=true"') == 1
    assert "if" not in detect
    push = steps["Push the cask to the Homebrew tap"]
    assert push["if"] == "steps.tap.outputs.push == 'true'"
    assert push["env"] == detect["env"]
    assert push["run"].strip() == (
        'bash packaging/homebrew/push_tap.sh homebrew-cask/memanga.rb "${RELEASE_TAG#v}"')
    # The credential reaches only the two steps that need it.
    others = [s for name, s in steps.items() if name not in (
        "Check for the Homebrew tap credential", "Push the cask to the Homebrew tap")]
    assert not [s for s in others if "secrets." in str(s)]
    assert [name for name, job in release["jobs"].items()
            if "secrets." in str(job)] == ["homebrew-tap"]


def test_a_failed_tap_push_cannot_hold_back_pypi(release):
    # The tap is optional; the PyPI upload waits only for the release.
    jobs = release["jobs"]

    def upstream(name):
        needs = jobs[name].get("needs", [])
        needs = [needs] if isinstance(needs, str) else list(needs)
        return set(needs).union(*(upstream(n) for n in needs)) if needs else set()

    assert "homebrew-tap" not in upstream("publish-pypi")
    assert not [name for name in jobs if "homebrew-tap" in upstream(name)]


# ─── PyPI publishing ────────────────────────────────────────────────────

def _steps_using(job, action):
    return [s for s in job["steps"]
            if str(s.get("uses", "")).startswith(f"{action}@")]


def test_only_the_release_keeps_the_checked_packages(ci, release):
    # #218: PyPI gets the files the package job checked, not a second build.
    upload_dist = _triggers(ci)["workflow_call"]["inputs"]["upload_dist"]
    assert upload_dist["type"] == "boolean" and upload_dist["default"] is False
    assert release["jobs"]["tests"]["with"] == {"upload_dist": True}
    steps = ci["jobs"]["package"]["steps"]
    (upload,) = _steps_using(ci["jobs"]["package"], "actions/upload-artifact")
    assert steps[-1] is upload
    assert upload["if"] == "inputs.upload_dist"
    assert upload["with"]["name"] == "python-dist"
    assert upload["with"]["path"] == "dist/"
    assert upload["with"]["if-no-files-found"] == "error"
    # Failed jobs can be run again for 30 days.
    assert upload["with"]["retention-days"] >= 30


def test_pypi_gate_reads_the_packages_before_the_github_release(release):
    job = release["jobs"]["pypi-check"]
    assert job["needs"] == "tests"
    assert job["permissions"] == {"contents": "read"}
    assert job["outputs"] == {"publish": "${{ steps.gate.outputs.publish }}"}
    (checkout,) = _steps_using(job, "actions/checkout")
    assert checkout["with"]["fetch-depth"] == 0
    (download,) = _steps_using(job, "actions/download-artifact")
    assert download["with"] == {"name": "python-dist", "path": "dist"}
    (check,) = [s for s in job["steps"] if s.get("id") == "gate"]
    assert check["run"].strip() == (
        'python3 scripts/pypi_release_gate.py "$RELEASE_TAG" "$GITHUB_SHA" dist')
    assert "pypi-check" in release["jobs"]["release"]["needs"]


def test_pypi_upload_follows_the_github_release(release):
    job = release["jobs"]["publish-pypi"]
    assert set(job["needs"]) == {"release", "pypi-check"}
    # Without a status function the job also needs both jobs to succeed.
    assert job["if"] == "needs.pypi-check.outputs.publish == 'true'"
    assert job["environment"]["name"] == "pypi"
    # Two pinned actions, no repository code.
    download, publish = job["steps"]
    assert download["with"] == {"name": "python-dist", "path": "dist"}
    assert re.fullmatch(r"actions/download-artifact@[0-9a-f]{40}", download["uses"])
    assert re.fullmatch(r"pypa/gh-action-pypi-publish@[0-9a-f]{40}", publish["uses"])
    # Trusted publishing with its default attestations.
    assert "with" not in publish


# ─── Tag-only release and the desktop build ─────────────────────────────

def test_release_runs_only_for_a_pushed_tag(release):
    # The one-shot v0.5.0 recovery (a manual run building an older tag) is
    # gone: every job works on the pushed tag and its commit.
    assert _triggers(release) == {"push": {"tags": ["v*"]}}
    assert release["env"] == {"RELEASE_TAG": "${{ github.ref_name }}"}
    assert "concurrency" not in release
    for name, job in release["jobs"].items():
        if "steps" not in job:
            continue  # a called workflow
        for checkout in _steps_using(job, "actions/checkout"):
            assert "ref" not in checkout.get("with", {}), name
    text = (WORKFLOWS / "release.yml").read_text(encoding="utf-8")
    for gone in ("recovery", "RECOVERY_SOURCE", "RELEASE_SHA", "workflow_dispatch"):
        assert gone not in text, gone
    spec = (ROOT / "packaging" / "memanga-release.spec").read_text(encoding="utf-8")
    assert "MEMANGA_RECIPE_COMMIT" not in spec


def test_release_builds_the_desktop_apps_through_the_reusable_workflow(release, desktop):
    build = release["jobs"]["build"]
    assert build["with"] == {"release_tag": "${{ github.ref_name }}"}
    # The macOS legs read the optional signing secrets.
    assert build["secrets"] == "inherit"
    assert build["permissions"] == {"contents": "read"}
    inputs = _triggers(desktop)["workflow_call"]["inputs"]
    assert set(inputs) == {"release_tag"}
    assert inputs["release_tag"]["type"] == "string"
    assert inputs["release_tag"]["default"] == ""
    # In a called workflow `github` is the caller's context, so the tag
    # input is the only signal that this is a release build.
    text = (WORKFLOWS / "desktop-build.yml").read_text(encoding="utf-8")
    assert "github.event_name" not in text and "RECOVERY" not in text


def test_desktop_build_runs_on_branches_that_change_the_packaging(desktop):
    on = _triggers(desktop)
    assert set(on) == {"workflow_call", "push", "workflow_dispatch"}
    # Branches only: path filters are not applied to tag pushes, so without
    # a branch filter a version tag would start a second, standalone build.
    assert on["push"]["branches"] == ["**"]
    assert "tags" not in on["push"]
    assert on["push"]["paths"] == [
        "packaging/**", "build_app.py", "requirements/build.txt",
        "pyproject.toml", "memanga/gui/__init__.py", "memanga/gui/__main__.py",
        "memanga/gui/runtime_log.py", "memanga/gui/quick/launch.py",
        "memanga/gui/assets/fonts/**",
        ".github/workflows/desktop-build.yml"]
    # The start path of the built app, the frozen-only startup code (the
    # browsers' library path) and the self-tests every built app runs are
    # proven on the branch, not first on a tag.
    for path in ("__init__.py", "__main__.py", "runtime_log.py", "quick/launch.py",
                 "assets/fonts"):
        assert (ROOT / "memanga" / "gui" / path).exists(), path


def test_desktop_build_only_reads_and_keeps_artifacts_per_leg(desktop):
    assert desktop["permissions"] == {"contents": "read"}
    # linux-packages makes the AppImage and .deb from the Linux tarballs,
    # flatpak-packages the Flatpak bundle.
    assert list(desktop["jobs"]) == ["build", "linux-packages", "flatpak-packages"]
    assert "permissions" not in desktop["jobs"]["linux-packages"]
    assert "permissions" not in desktop["jobs"]["flatpak-packages"]
    job = desktop["jobs"]["build"]
    assert "permissions" not in job
    assert job["strategy"]["fail-fast"] is False
    cells = job["strategy"]["matrix"]["include"]
    platforms = [cell["platform"] for cell in cells]
    assert platforms == ["windows-x64", "macos-arm64", "macos-x64", "linux-x64",
                         "linux-arm64"]
    names = [s["with"]["name"] for s in _steps_using(job, "actions/upload-artifact")]
    assert names == ["MeManga-${{ matrix.platform }}",
                     "third-party-notices-${{ matrix.platform }}"]


def test_only_the_release_publisher_and_pages_deploy_request_an_identity():
    # PyPI trusts publish-pypi within release.yml; the Pages deployment
    # needs its own identity.
    # The release job signs its attestation (#320).
    allowed = {("release.yml", "publish-pypi"), ("release.yml", "release"),
               ("docs.yml", "deploy")}
    found = set()
    for workflow in sorted(WORKFLOWS.glob("*.yml")):
        data = _load(workflow.name)
        assert "id-token" not in (data.get("permissions") or {}), workflow.name
        for name, job in data["jobs"].items():
            permissions = job.get("permissions") or {}
            if "id-token" in permissions:
                assert permissions["id-token"] == "write", (workflow.name, name)
                found.add((workflow.name, name))
    assert found == allowed


def test_github_release_assets_leave_out_the_python_packages(release):
    (download,) = _steps_using(release["jobs"]["release"], "actions/download-artifact")
    assert download["with"]["pattern"] == "MeManga-*"


def test_github_release_assets_are_the_desktop_downloads_only(desktop):
    # The release downloads MeManga-*: the app of every leg, never the
    # third-party-notices-* build records.
    for cell in desktop["jobs"]["build"]["strategy"]["matrix"]["include"]:
        assert cell["asset_name"].startswith("MeManga-"), cell["asset_name"]
    (upload, notices) = _steps_using(desktop["jobs"]["build"], "actions/upload-artifact")
    assert upload["with"]["name"].startswith("MeManga-")
    assert not notices["with"]["name"].startswith("MeManga-")
    (packages,) = _steps_using(desktop["jobs"]["linux-packages"], "actions/upload-artifact")
    assert packages["with"]["name"] == "MeManga-${{ matrix.platform }}-packages"
    (flatpak,) = _steps_using(desktop["jobs"]["flatpak-packages"], "actions/upload-artifact")
    assert flatpak["with"]["name"] == "MeManga-${{ matrix.platform }}-flatpak"


NOTARIZED = "steps.notarization.outputs.macos_notarization == 'enabled'"
# Each package check's command for the two self-tests.
CHECK_SCRIPTS = {
    "packaging/windows/check_installer.ps1": "Start-Process -FilePath $exe -ArgumentList '{}'",
    "packaging/macos/check_dmg.sh": '"$app/Contents/MacOS/MeManga" {}',
    "packaging/linux/check_deb_debian13.sh": "as_user memanga-desktop {} 2>&1",
    "packaging/linux/check_flatpak.sh": 'with_session_bus flatpak run --user "$app_id" {}',
}


def test_every_leg_verifies_the_qt_quick_interface(desktop):
    steps = desktop["jobs"]["build"]["steps"]
    names = [step.get("name", "") for step in steps]
    verify = {step["if"]: (i, step) for i, step in enumerate(steps)
              if "--verify-qml" in step.get("run", "")}
    assert set(verify) == {"runner.os == 'Windows'", "runner.os == 'macOS'",
                           "runner.os == 'Linux'", NOTARIZED}
    for i, step in verify.values():
        assert step["timeout-minutes"] == 5, step["name"]
        assert "|| true" not in step["run"].split("--verify-qml", 1)[1].split("\n", 1)[0]
    windows = verify["runner.os == 'Windows'"][1]
    assert windows["shell"] == "pwsh"
    assert '-ArgumentList "--verify-qml" -PassThru -Wait' in windows["run"]
    assert "runtime.log" in windows["run"] and "exit 1" in windows["run"]
    assert ('"release/MeManga.app/Contents/MacOS/${{ matrix.artifact_name }}" '
            '--verify-qml ||') in (
        verify["runner.os == 'macOS'"][1]["run"])
    assert '"./release/MeManga/${{ matrix.artifact_name }}" --verify-qml ||' in (
        verify["runner.os == 'Linux'"][1]["run"])
    assert '"release/MeManga.app/Contents/MacOS/MeManga" --verify-qml ||' in (
        verify[NOTARIZED][1]["run"])
    # Right after the Playwright self-tests, before anything is packaged.
    playwright = max(names.index(f"Verify Playwright works inside the built executable ({system})")
                     for system in ("Windows", "macOS"))
    size = names.index("Report the app size")
    for key in ("runner.os == 'Windows'", "runner.os == 'macOS'", "runner.os == 'Linux'"):
        assert playwright < verify[key][0] < names.index("Package macOS app bundle (MeManga.app)")
        assert size < verify[key][0]
    signed = names.index("Verify Playwright works inside the signed macOS app")
    assert signed < verify[NOTARIZED][0] < names.index("Build macOS disk image (.dmg)")
    # And in the checks of the installer, the disk image, the Debian 13
    # package and the Flatpak, after their Playwright self-test.
    for script, command in CHECK_SCRIPTS.items():
        text = (ROOT / script).read_text(encoding="utf-8")
        qml, playwright = command.format("--verify-qml"), command.format("--verify-playwright")
        assert text.count(qml) == 1, script
        assert text.index(playwright) < text.index(qml), script
        assert "--verify-qml || true" not in text, script


def test_desktop_build_reports_the_app_size(desktop):
    steps = desktop["jobs"]["build"]["steps"]
    (size,) = [s for s in steps if s.get("name") == "Report the app size"]
    assert "if" not in size and size["shell"] == "bash"
    assert "du -sk release" in size["run"]
    assert '>> "$GITHUB_STEP_SUMMARY"' in size["run"]
    names = [s.get("name") for s in steps]
    assert names.index("Check third-party notices") < names.index("Report the app size")


def test_notices_check_requires_the_interface_fonts(desktop):
    (check,) = [s for s in desktop["jobs"]["build"]["steps"]
                if s.get("name") == "Check third-party notices"]
    for name in ("geist", "instrument-serif"):
        assert f"--require {name}" in check["run"], name


def test_no_desktop_build_step_may_fail_unnoticed(desktop):
    # The release needs the whole desktop build, and every download it
    # publishes is required (#320): no job or step may continue past a
    # failure.
    for name, job in desktop["jobs"].items():
        assert "continue-on-error" not in job, name
        for step in job["steps"]:
            assert "continue-on-error" not in step, (name, step.get("name"))


# ─── Dependency audit ───────────────────────────────────────────────────

def test_audit_scans_every_lock(audit):
    (run,) = [r for r in _runs(audit["jobs"]["osv-scanner"]) if "scan source" in r]
    scanned = set(re.findall(r"--lockfile=requirements\.txt:(requirements/\S+)", run))
    locks = {f"requirements/{p.name}" for p in (ROOT / "requirements").glob("*.txt")}
    assert locks and scanned == locks
    assert "--lockfile=package-lock.json:docs/package-lock.json" in run
    assert (ROOT / "docs" / "package-lock.json").is_file()
    assert "--config=.github/osv-scanner.toml" in run
    assert (ROOT / ".github" / "osv-scanner.toml").is_file()


def test_docs_lock_keeps_the_patched_build_tools():
    # VitePress 1.6.4 asks for Vite 5, which has no patched release, so
    # docs/package.json overrides its Vite. A regenerated lock must not
    # fall back to the vulnerable versions.
    packages = json.loads((ROOT / "docs" / "package-lock.json").read_text(
        encoding="utf-8"))["packages"]
    for name, floor in (("vite", (6, 4, 4)), ("esbuild", (0, 25, 0))):
        found = [entry["version"] for path, entry in packages.items()
                 if path.endswith(f"node_modules/{name}")]
        assert found, name
        for version in found:
            assert tuple(map(int, version.split("-")[0].split("."))) >= floor, (
                name, version)


def test_audit_scanner_is_checksum_pinned(audit):
    (run,) = [r for r in _runs(audit["jobs"]["osv-scanner"]) if "curl" in r]
    assert re.search(r"/releases/download/v[\d.]+/osv-scanner_linux_amd64", run)
    assert re.search(r'echo "[0-9a-f]{64}  \$RUNNER_TEMP/osv-scanner" \| '
                     r"sha256sum --check --strict", run)


def test_audit_runs_on_dependency_changes_weekly_and_by_hand(audit):
    on = _triggers(audit)
    for event in ("push", "pull_request"):
        assert "requirements/**" in on[event]["paths"]
        assert "pyproject.toml" in on[event]["paths"]
        assert "docs/package.json" in on[event]["paths"]
        assert "docs/package-lock.json" in on[event]["paths"]
    assert on["schedule"]
    assert "workflow_dispatch" in on
    # The Docker image workflow calls it (#385); the release does not.
    assert "workflow_call" in on
    assert audit["permissions"] == {"contents": "read"}


def test_audit_reports_without_blocking(audit):
    # #320: the locks keep versions that meet the compatibility floors, so
    # a finding is reported, not a failed check. The steps that can fail
    # carry continue-on-error too, so a calling workflow sees a passed job.
    job = audit["jobs"]["osv-scanner"]
    assert job["continue-on-error"] is True
    steps = {step.get("id"): step for step in job["steps"]}
    for step_id in ("install", "scan"):
        assert steps[step_id].get("continue-on-error") is True, step_id
    assert "scan source" in steps["scan"]["run"]
    assert "curl" in steps["install"]["run"]
    header = (WORKFLOWS / "dependency-audit.yml").read_text(encoding="utf-8")
    assert "It reports and does not block" in header


def test_audit_warns_on_findings_or_a_scanner_failure(audit):
    # A step with continue-on-error shows as passed; the warning makes a
    # finding or a broken scanner visible in the run's annotations.
    steps = audit["jobs"]["osv-scanner"]["steps"]
    (report,) = [s for s in steps if s.get("name") == "Report findings or a scanner failure"]
    assert report["if"] == ("steps.install.outcome == 'failure' || "
                            "steps.scan.outcome == 'failure'")
    assert report["run"].strip() == (
        'echo "::warning::Dependency audit: findings or a scanner failure; '
        "see this job's log.\"")
    assert "continue-on-error" not in report
    # It is the last step, after both it reads.
    ids = [s.get("id") for s in steps]
    assert steps[-1] is report
    assert ids.index("install") < ids.index("scan") < len(steps) - 1


_LOCAL_CALL = re.compile(r"^\./\.github/workflows/([^/@]+\.ya?ml)$")


def test_every_called_local_workflow_is_reusable():
    # GitHub refuses to call a workflow without on.workflow_call, and the
    # calling workflow then fails before any job runs.
    calls = []
    for path in sorted(WORKFLOWS.glob("*.y*ml")):
        for name, job in (_load(path.name).get("jobs") or {}).items():
            uses = str(job.get("uses", ""))
            if uses.startswith("./"):
                match = _LOCAL_CALL.match(uses)
                assert match, (path.name, name, uses)
                calls.append((path.name, name, match.group(1)))
    assert ("docker-image.yml", "audit", "dependency-audit.yml") in calls
    assert ("release.yml", "build", "desktop-build.yml") in calls
    for caller, job, target in calls:
        assert (WORKFLOWS / target).is_file(), (caller, job, target)
        on = _triggers(_load(target))
        assert isinstance(on, dict) and "workflow_call" in on, (caller, job, target)


def test_dependabot_updates_the_workflow_actions():
    data = yaml.safe_load((ROOT / ".github" / "dependabot.yml").read_text(
        encoding="utf-8"))
    ecosystems = {u["package-ecosystem"] for u in data["updates"]}
    # The Python locks are generated by scripts/lock_dependencies.py.
    assert ecosystems == {"github-actions"}


# ─── Scraper health ─────────────────────────────────────────────────────

def test_scraper_health_runs_the_live_probes_on_a_schedule_only():
    data = _load("scraper-health.yml")
    on = _triggers(data)
    assert set(on) == {"schedule", "workflow_dispatch"}
    job = data["jobs"]["live"]
    (line,) = _pytest_runs(job)
    assert "-m live tests/scrapers/live/" in line
    assert "--health-report=health.json" in line
    (upload,) = [s for s in job["steps"]
                 if str(s.get("uses", "")).startswith("actions/upload-artifact@")]
    assert upload["if"] == "always()"
    assert upload["with"]["path"] == "health.json"


def test_scraper_health_runs_without_qt():
    # pytest-qt imports Qt in every pytest run it loads in, and Qt needs
    # system libraries (libEGL first); the probes use no Qt, so the
    # health run does not load the plugin nor install those libraries.
    job = _load("scraper-health.yml")["jobs"]["live"]
    (line,) = _pytest_runs(job)
    assert "-p no:pytest-qt" in line
    assert not [r for r in _runs(job) if "apt-get" in r]


def test_scraper_health_runs_where_the_pinned_playwright_installs():
    # Playwright 1.60 cannot install its browsers on Ubuntu 26.04, which
    # ubuntu-latest became; the job stays on the newest image it supports.
    job = _load("scraper-health.yml")["jobs"]["live"]
    assert job["runs-on"] == "ubuntu-24.04"
    lock = (ROOT / "requirements" / "dev.txt").read_text(encoding="utf-8")
    assert re.search(r"^playwright==1\.60\.", lock, re.M), (
        "Playwright moved: check its supported Ubuntu releases and runs-on")


def test_scraper_health_fails_only_on_a_broken_run():
    # Failing sources are reported; the run fails when the browsers do not
    # start, the probes do not run, or health.json does not account for
    # every failed test (scripts/check_health_report.py).
    job = _load("scraper-health.yml")["jobs"]["live"]
    steps = job["steps"]
    names = [s.get("name") for s in steps]
    assert all("continue-on-error" not in s for s in steps)
    assert all("|| true" not in r for r in _runs(job))
    browsers, probes, check = (names.index(n) for n in (
        "Check that the browsers start", "Run live probes",
        "Check the health report"))
    assert browsers < probes < check
    assert steps[browsers]["run"] == (
        "memanga doctor --check browsers --launch-browsers")
    assert "if" not in steps[browsers]
    run = steps[probes]["run"].splitlines()
    assert run[0] == "set +e" and "-m pytest" in run[1]
    assert run[2] == 'echo "exit-code=$?" >> "$GITHUB_OUTPUT"'
    assert steps[check]["run"] == (
        "python scripts/check_health_report.py health.json "
        '"${{ steps.%s.outputs.exit-code }}"' % steps[probes]["id"])
    assert "if" not in steps[check]


def test_branch_checks_can_run_by_hand():
    # The read-only checks run on a branch without a pull request.
    for name in ("ci.yml", "dependency-audit.yml", "dependency-locks.yml",
                 "source-docs.yml", "scraper-health.yml", "desktop-build.yml"):
        assert "workflow_dispatch" in _triggers(_load(name)), name


# ─── Documentation site ─────────────────────────────────────────────────

# `<<< path` and `<!--@include: path-->` put another file into a page.
_EMBED = re.compile(r"^<<<\s+(\S+)|<!--\s*@include:\s*(\S+?)\s*-->", re.M)


def _site_pages():
    docs = ROOT / "docs"
    for folder, subfolders, files in os.walk(docs):
        # Installed packages and build output are not site pages.
        subfolders[:] = [d for d in subfolders
                         if d not in {"node_modules", "dist", "cache"}]
        for name in files:
            if name.endswith(".md"):
                yield Path(folder) / name


def _files_shown_from_outside_docs():
    shown = set()
    for page in _site_pages():
        for match in _EMBED.finditer(page.read_text(encoding="utf-8")):
            # Drop a line range or region: file{1-3}, file#region.
            target = re.split(r"[{#]", match[1] or match[2])[0]
            if target.startswith("@/"):
                path = ROOT / "docs" / target[2:]
            else:
                path = page.parent / target
            relative = path.resolve().relative_to(ROOT).as_posix()
            if not relative.startswith("docs/"):
                shown.add(relative)
    return shown


def test_docs_site_is_rebuilt_when_a_file_it_shows_changes():
    # A page can show a file from outside docs/. Without that file in the
    # path filter, a change to it would leave the old copy on the site.
    paths = _triggers(_load("docs.yml"))["push"]["paths"]
    shown = _files_shown_from_outside_docs()
    assert {"compose.yaml", "compose.dev.yaml"} <= shown
    assert "docs/**" in paths
    for relative in sorted(shown):
        assert (ROOT / relative).is_file(), relative
        assert relative in paths, relative
