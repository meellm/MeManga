"""Windows downloads: the portable .zip and the installer (issue #320).

The Windows leg ships the one-folder app twice: as the portable
MeManga-windows-x64.zip, and as MeManga-windows-x64-setup.exe, a per-user
Inno Setup installer (no administrator rights, Start Menu shortcut,
uninstaller that keeps the user's settings). Both are made by
packaging/windows/windows_package.py from packaging/windows/memanga.iss; the
workflow only calls the scripts.

Compiling and installing need Windows and Inno Setup, so they are proven by
the workflow gate (packaging/windows/check_installer.ps1) and on a Windows
machine. These tests pin the installer settings, the zip layout, how ISCC is
found and called, and the workflow wiring.
"""

from __future__ import annotations

import importlib.util
import re
import subprocess
import zipfile
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
WINDOWS = REPO_ROOT / "packaging" / "windows"
ISS = WINDOWS / "memanga.iss"
SCRIPT = WINDOWS / "windows_package.py"
GATE = WINDOWS / "check_installer.ps1"
WORKFLOW = REPO_ROOT / ".github" / "workflows" / "desktop-build.yml"
APP_ID = "{{3E5C0849-F277-482B-B150-9652DD9FEC7E}"


def _load_script():
    spec = importlib.util.spec_from_file_location("memanga_windows_package", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


wp = _load_script()


# ── memanga.iss ─────────────────────────────────────────────────────────

def _iss_sections():
    """{section: [lines]} without comments, blank lines and preprocessor
    lines."""
    sections, current = {}, None
    for raw in ISS.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith((";", "#")):
            continue
        match = re.fullmatch(r"\[(\w+)\]", line)
        if match:
            current = match.group(1)
            sections.setdefault(current, [])
            continue
        assert current, f"line outside a section: {line}"
        sections[current].append(line)
    return sections


def _setup():
    out = {}
    for line in _iss_sections()["Setup"]:
        key, value = line.split("=", 1)
        assert key not in out, f"{key} set twice"
        out[key] = value
    return out


def _entries(section):
    """Each line of an entry section as {parameter: value}."""
    out = []
    for line in _iss_sections()[section]:
        params = {}
        for part in line.split("; "):
            key, value = part.split(": ", 1)
            params[key] = value.strip('"')
        out.append(params)
    return out


def test_installer_settings_match_the_design():
    setup = _setup()
    expected = {
        "AppId": APP_ID,
        "AppName": "MeManga",
        "AppVersion": "{#AppVersion}",
        "AppPublisher": "MeManga",
        "PrivilegesRequired": "lowest",
        "DefaultDirName": r"{autopf}\MeManga",
        "DisableProgramGroupPage": "yes",
        "ArchitecturesAllowed": "x64compatible",
        "ArchitecturesInstallIn64BitMode": "x64compatible",
        "WizardStyle": "modern",
        "Compression": "lzma2/max",
        "SolidCompression": "yes",
        "SetupIconFile": r"..\icon.ico",
        "UninstallDisplayName": "MeManga",
        "UninstallDisplayIcon": r"{app}\MeManga.exe",
        "CloseApplications": "yes",
        "OutputDir": "{#OutputDir}",
        "OutputBaseFilename": "MeManga-windows-x64-setup",
        "MinVersion": "10.0.17763",
    }
    for key, value in expected.items():
        assert setup.get(key) == value, key
    # Per-user only: no switch to an all-users install, no license page.
    for absent in ("PrivilegesRequiredOverridesAllowed", "LicenseFile",
                   "SignTool", "SetupArchitecture"):
        assert absent not in setup, absent
    for key in ("AppPublisherURL", "AppSupportURL", "AppUpdatesURL"):
        assert setup[key].startswith("https://github.com/meellm/MeManga"), key


def test_installer_app_id_never_changes():
    # Windows, upgrades and package managers know MeManga by this id (its
    # uninstall entry is "{3E5C0849-...}_is1"). Changing it would install a
    # second copy next to the first.
    assert _setup()["AppId"] == APP_ID
    assert re.fullmatch(r"\{\{[0-9A-F]{8}(-[0-9A-F]{4}){3}-[0-9A-F]{12}\}", APP_ID)


def test_installer_needs_inno_setup_6_3_and_its_defines():
    text = ISS.read_text(encoding="utf-8")
    lines = [line.strip() for line in text.splitlines()]
    guard = lines.index("#if VER < EncodeVer(6,3,0)")
    assert lines[guard + 1].startswith("#error ")
    assert lines[guard + 2] == "#endif"
    for name in ("AppVersion", "AppFileVersion", "AppSourceDir", "OutputDir"):
        i = lines.index(f"#ifndef {name}")
        assert lines[i + 1].startswith(f"#error Define {name}"), name
        assert lines[i + 2] == "#endif", name
        assert guard < i < lines.index("[Setup]")
    assert text.isascii()


def test_installer_carries_the_version_in_its_own_resource():
    setup = _setup()
    assert setup["VersionInfoVersion"] == "{#AppFileVersion}"
    assert setup["VersionInfoProductTextVersion"] == "{#AppVersion}"


def test_iscc_passes_the_numeric_form_of_a_pre_release(tmp_path):
    cmd = wp.iscc_command(Path("ISCC.exe"), version="1.0.0rc1",
                          app_dir=tmp_path, out_dir=tmp_path)
    assert "/DAppVersion=1.0.0rc1" in cmd
    assert "/DAppFileVersion=1.0.0.0" in cmd


def test_installer_icon_is_the_app_icon():
    icon = (ISS.parent / _setup()["SetupIconFile"].replace("\\", "/")).resolve()
    assert icon == (REPO_ROOT / "packaging" / "icon.ico").resolve()
    assert icon.is_file()


def test_installer_installs_the_whole_folder_with_a_start_menu_shortcut():
    (files,) = _entries("Files")
    assert files["Source"] == r"{#AppSourceDir}\*"
    assert files["DestDir"] == "{app}"
    assert set(files["Flags"].split()) == {"ignoreversion", "recursesubdirs",
                                            "createallsubdirs"}
    start, desktop = _entries("Icons")
    assert start == {"Name": r"{autoprograms}\MeManga",
                     "Filename": r"{app}\MeManga.exe"}
    assert desktop == {"Name": r"{autodesktop}\MeManga",
                       "Filename": r"{app}\MeManga.exe", "Tasks": "desktopicon"}
    (task,) = _entries("Tasks")
    assert task["Name"] == "desktopicon" and task["Flags"] == "unchecked"
    (run,) = _entries("Run")
    assert run["Filename"] == r"{app}\MeManga.exe"
    assert set(run["Flags"].split()) == {"nowait", "postinstall", "skipifsilent"}


def test_installer_removes_only_the_program_runtime():
    # An upgrade first clears the old runtime folder; the uninstaller removes
    # the program folder and nothing in the user's profile.
    for section in ("InstallDelete", "UninstallDelete"):
        assert _entries(section) == [
            {"Type": "filesandordirs", "Name": r"{app}\_internal"}], section
    assert "UninstallRun" not in _iss_sections()
    code = "\n".join(line for lines in _iss_sections().values() for line in lines)
    for constant in ("{userappdata}", "{localappdata}", "{commonappdata}",
                     "{userdocs}", "{autoappdata}", "{%"):
        assert constant not in code, constant


def test_setup_name_matches_everywhere():
    name = _setup()["OutputBaseFilename"] + ".exe"
    assert wp.SETUP_NAME == name
    data = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    cells = data["jobs"]["build"]["strategy"]["matrix"]["include"]
    with_setup = [c for c in cells if "setup_name" in c]
    assert [(c["os"], c["setup_name"]) for c in with_setup] == [("windows-latest", name)]


# ── windows_package.py: zip ─────────────────────────────────────────────

def _onedir(tmp_path):
    app = tmp_path / "release" / "MeManga"
    files = {
        "MeManga.exe": b"MZ launcher",
        "_internal/python312.dll": b"MZ",
        "_internal/PySide6/__init__.py": b"",
        "_internal/PySide6/Qt6Core.dll": b"MZ qt",
        "_internal/img2pdf.py": b"# img2pdf\n",
    }
    for rel, data in files.items():
        (app / rel).parent.mkdir(parents=True, exist_ok=True)
        (app / rel).write_bytes(data)
    (app / "_internal" / "empty").mkdir()
    return app, files


def test_zip_holds_the_folder_named_after_the_archive(tmp_path):
    app, files = _onedir(tmp_path)
    out = wp.make_zip(app, tmp_path / "out" / "MeManga-windows-x64.zip")
    assert out == tmp_path / "out" / "MeManga-windows-x64.zip"
    with zipfile.ZipFile(out) as zf:
        names = zf.namelist()
        assert zf.testzip() is None
        for rel, data in files.items():
            assert zf.read(f"MeManga-windows-x64/{rel}") == data
    assert all(n.startswith("MeManga-windows-x64/") for n in names)
    assert "MeManga-windows-x64/" in names
    assert "MeManga-windows-x64/_internal/empty/" in names
    # Sorted, so the same build gives the same listing.
    assert names[1:] == sorted(names[1:])
    assert not list(out.parent.glob("*.part"))


def test_zip_extracts_to_the_launcher_and_its_runtime(tmp_path):
    app, _ = _onedir(tmp_path)
    out = wp.make_zip(app, tmp_path / "MeManga-windows-x64.zip")
    with zipfile.ZipFile(out) as zf:
        zf.extractall(tmp_path / "extracted")
    folder = tmp_path / "extracted" / "MeManga-windows-x64"
    assert (folder / "MeManga.exe").is_file()
    assert (folder / "_internal" / "PySide6" / "Qt6Core.dll").is_file()


def test_zip_needs_the_one_folder_build(tmp_path):
    app, _ = _onedir(tmp_path)
    (app / "MeManga.exe").unlink()
    with pytest.raises(wp.PackagingError, match="has no MeManga.exe"):
        wp.make_zip(app, tmp_path / "MeManga-windows-x64.zip")
    assert not (tmp_path / "MeManga-windows-x64.zip").exists()
    app2, _ = _onedir(tmp_path / "second")
    with pytest.raises(wp.PackagingError, match="not a .zip"):
        wp.make_zip(app2, tmp_path / "MeManga-windows-x64.tar")


def test_zip_cli(tmp_path, capsys):
    app, _ = _onedir(tmp_path)
    out = tmp_path / "MeManga-windows-x64.zip"
    assert wp.main(["zip", "--app", str(app), "--out", str(out)]) == 0
    assert zipfile.is_zipfile(out)
    assert wp.main(["zip", "--app", str(tmp_path / "missing"), "--out", str(out)]) == 1
    assert "has no MeManga.exe" in capsys.readouterr().err


# ── windows_package.py: installer ───────────────────────────────────────

def test_version_is_the_app_version(capsys):
    init = (REPO_ROOT / "memanga" / "__init__.py").read_text(encoding="utf-8")
    version = re.search(r'^__version__ = "([^"]+)"', init, re.M).group(1)
    assert wp.source_version() == version
    assert wp.main(["version"]) == 0
    assert capsys.readouterr().out.strip() == version


def test_find_iscc_prefers_the_override_then_path(tmp_path):
    assert wp.find_iscc({"ISCC": r"C:\tools\ISCC.exe"}, which=lambda _: None) \
        == Path(r"C:\tools\ISCC.exe")
    assert wp.find_iscc({}, which=lambda name: f"/bin/{name}") == Path("/bin/ISCC")


def test_find_iscc_looks_in_the_inno_setup_folders(tmp_path):
    x86, pf = tmp_path / "x86", tmp_path / "pf"
    env = {"ProgramFiles(x86)": str(x86), "ProgramFiles": str(pf)}
    assert wp.find_iscc(env, which=lambda _: None) is None
    six = pf / "Inno Setup 6" / "ISCC.exe"
    six.parent.mkdir(parents=True)
    six.write_bytes(b"MZ")
    assert wp.find_iscc(env, which=lambda _: None) == six
    # The 32-bit folder, where Inno Setup 6 installs, comes first.
    x86_six = x86 / "Inno Setup 6" / "ISCC.exe"
    x86_six.parent.mkdir(parents=True)
    x86_six.write_bytes(b"MZ")
    assert wp.find_iscc(env, which=lambda _: None) == x86_six
    # Inno Setup 7 before 6 in the same folder.
    seven = x86 / "Inno Setup 7" / "ISCC.exe"
    seven.parent.mkdir(parents=True)
    seven.write_bytes(b"MZ")
    assert wp.find_iscc(env, which=lambda _: None) == seven


def test_iscc_command_passes_absolute_paths(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    cmd = wp.iscc_command(Path("ISCC.exe"), version="1.2.3",
                          app_dir=Path("release/MeManga"), out_dir=Path("."))
    assert cmd == [
        "ISCC.exe",
        "/DAppVersion=1.2.3",
        "/DAppFileVersion=1.2.3.0",
        f"/DAppSourceDir={(tmp_path / 'release' / 'MeManga').resolve()}",
        f"/DOutputDir={tmp_path.resolve()}",
        str(ISS.resolve()),
    ]


def test_build_installer_runs_iscc_and_checks_its_output(tmp_path):
    app, _ = _onedir(tmp_path)
    out_dir = tmp_path / "out"
    calls = []

    def run(cmd):
        calls.append(cmd)
        (out_dir / wp.SETUP_NAME).write_bytes(b"MZ setup")
        return subprocess.CompletedProcess(cmd, 0)

    setup = wp.build_installer(app, out_dir, version="9.9.9", iscc=Path("ISCC.exe"),
                               run=run)
    assert setup == out_dir / wp.SETUP_NAME
    (cmd,) = calls
    assert cmd[0] == "ISCC.exe" and "/DAppVersion=9.9.9" in cmd
    assert cmd[-1] == str(ISS.resolve())


def test_build_installer_fails_closed(tmp_path, monkeypatch):
    app, _ = _onedir(tmp_path)
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    # A setup left from an earlier build is not taken for this one.
    (out_dir / wp.SETUP_NAME).write_bytes(b"stale")
    with pytest.raises(wp.PackagingError, match="wrote no"):
        wp.build_installer(app, out_dir, version="1", iscc=Path("ISCC.exe"),
                           run=lambda cmd: subprocess.CompletedProcess(cmd, 0))
    with pytest.raises(wp.PackagingError, match="exit code 2"):
        wp.build_installer(app, out_dir, version="1", iscc=Path("ISCC.exe"),
                           run=lambda cmd: subprocess.CompletedProcess(cmd, 2))
    # No compiler anywhere (the real PATH is not consulted here).
    monkeypatch.setattr(wp, "find_iscc", lambda environ=None: None)
    with pytest.raises(wp.PackagingError, match="ISCC.exe was not found"):
        wp.build_installer(app, out_dir, version="1", run=None)


def test_installer_cli_reports_a_missing_compiler(tmp_path, monkeypatch, capsys):
    app, _ = _onedir(tmp_path)
    monkeypatch.setattr(wp, "find_iscc", lambda environ=None: None)
    assert wp.main(["installer", "--app", str(app), "--out-dir", str(tmp_path)]) == 1
    assert "Inno Setup 6.3 or later" in capsys.readouterr().err


# ── desktop-build.yml ───────────────────────────────────────────────────

def _steps():
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))["jobs"]["build"]["steps"]


def _step(name):
    for i, step in enumerate(_steps()):
        if step.get("name") == name:
            return i, step
    raise AssertionError(f"workflow step missing: {name}")


def test_workflow_builds_the_installer_from_the_tested_folder():
    playwright_i, _ = _step("Verify Playwright works inside the built executable (Windows)")
    build_i, build = _step("Build Windows installer")
    package_i, _ = _step("Package artifact for upload")
    assert playwright_i < build_i < package_i
    assert build["if"] == "runner.os == 'Windows'"
    assert build["run"].strip() == (
        "python packaging/windows/windows_package.py installer "
        "--app release/MeManga --out-dir .")


def test_workflow_uploads_the_zip_and_the_installer():
    _, package = _step("Package artifact for upload")
    run = package["run"]
    windows = run.split('elif [ "${{ runner.os }}" = "Windows" ]; then', 1)[1]
    windows = windows.split("elif ", 1)[0]
    assert ('python packaging/windows/windows_package.py zip --app release/MeManga '
            '--out "$asset"') in windows
    # GitHub's multi-line output syntax: one upload path per line.
    lines = [line.strip() for line in windows.splitlines()]
    start = lines.index('echo "upload_path<<UPLOAD_PATHS"')
    assert lines[start + 1:start + 4] == [
        'echo "$asset"', 'echo "${{ matrix.setup_name }}"', 'echo "UPLOAD_PATHS"']
    assert "mv release/MeManga" not in windows
    assert "make_archive" not in run
    _, upload = _step("Upload artifact")
    assert upload["with"]["path"] == "${{ steps.package.outputs.upload_path }}"
    assert upload["with"]["if-no-files-found"] == "error"


def test_workflow_gates_the_installer_before_upload():
    archive_i, _ = _step("Verify Windows archive keeps LGPL files replaceable")
    gate_i, gate = _step("Verify Windows installer installs, runs and uninstalls")
    upload_i, _ = _step("Upload artifact")
    assert archive_i < gate_i < upload_i
    assert gate["if"] == "runner.os == 'Windows'"
    assert gate["shell"] == "pwsh"
    run = " ".join(gate["run"].replace("`\n", " ").split())
    assert run == ('./packaging/windows/check_installer.ps1 '
                   '-Setup ".\\${{ matrix.setup_name }}" '
                   '-Notices release/THIRD_PARTY_NOTICES.txt')


# ── check_installer.ps1 ─────────────────────────────────────────────────

def test_installer_gate_covers_install_run_and_uninstall():
    text = GATE.read_text(encoding="utf-8")
    # Windows PowerShell reads a file without a byte order mark as ANSI.
    assert text.isascii()
    assert "Set-StrictMode -Version Latest" in text
    assert "$ErrorActionPreference = 'Stop'" in text
    flat = " ".join(text.split())
    # Silent per-user install into the default folder.
    assert "'/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART'" in flat
    assert "/DIR" not in text and "/ALLUSERS" not in text
    assert "Join-Path $env:LOCALAPPDATA 'Programs\\MeManga'" in text
    # Its uninstall entry is per-user and Inno Setup's, with this version.
    assert "HKCU:\\Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall" in text
    assert "'*HKEY_CURRENT_USER*'" in text
    assert "_is1$" in text
    assert "$displayVersion = Get-PropertyValue $entry 'DisplayVersion'" in text
    assert '"$displayVersion" -ne $Version' in text
    assert "[Environment]::GetFolderPath('Programs')" in text
    # No notices in the payload, and the LGPL files are replaceable.
    assert "-Filter 'THIRD_PARTY_NOTICES*'" in text
    assert "check-bundle $app --notices $Notices" in text
    # Started like a double-click: no redirected standard streams (#28).
    assert ("Start-Process -FilePath $exe -ArgumentList '--verify-playwright' "
            "-PassThru -Wait") in text
    assert "-Redirect" not in text
    # Silent uninstall, waited for, and nothing of the program left.
    assert "Join-Path $app 'unins000.exe'" in text
    # The gate's own uninstall and the cleanup after a failure.
    assert flat.count("'/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART'") == 3
    assert "Wait-Removed $app 60" in text
    assert text.index("unins000.exe") < text.index("still there after the uninstall")
    assert "the uninstall entry is still there" in text
    assert "the Start Menu shortcut is still there" in text
    assert "$hadUserData -and -not (Test-Path -LiteralPath $userData)" in text
    assert "function Fail" in text and "exit $gateExit" in text


def test_installer_gate_checks_the_exe_version_resource():
    code = _gate_code()
    assert "$exeVersionInfo = (Get-Item -LiteralPath $exe).VersionInfo" in code
    assert 'if (-not $exeFileVersion) { Fail "$exe has no file version" }' in code
    assert "if ($exeFileVersion -ne $Version)" in code
    assert "-not $exeProductVersion.StartsWith($Version)" in code
    # After the install, before the app is started.
    assert (code.index("is missing after the install") < code.index("$exeVersionInfo =")
            < code.index("'--verify-playwright'"))


# The CI run of c92dadd died in this gate with "The property 'Count'
# cannot be found on this object": `$notices = @(...)` assigned to the
# [string] parameter $Notices (PowerShell names ignore case), which turned
# the array into a string. These pin the patterns that keep the gate safe
# under Set-StrictMode -Version Latest.

def _gate_code():
    """The script without its comment-based help and line comments."""
    text = GATE.read_text(encoding="utf-8")
    text = re.sub(r"<#.*?#>", "", text, flags=re.S)
    return "\n".join(line for line in text.splitlines()
                     if not line.lstrip().startswith("#"))


def _gate_params():
    block = re.search(r"param\((.*?)\n\)", _gate_code(), re.S).group(1)
    return set(re.findall(r"\$(\w+)", block)) - {"true", "false"}


def test_installer_gate_never_reuses_a_parameter_name():
    params = {name.lower() for name in _gate_params()}
    assert params == {"setup", "notices", "version"}
    assigned = re.findall(r"^\s*\$(\w+)\s*=[^=]", _gate_code(), re.M)
    clashes = {name for name in assigned if name.lower() in params}
    # Only the documented default: the version read from the project.
    assert clashes == {"Version"}, clashes
    assert re.findall(r"^\s*\$Version\s*=\s*(.*)$", _gate_code(), re.M) == [
        '"$(& python (Join-Path $PSScriptRoot \'windows_package.py\') version)".Trim()']


def test_installer_gate_counts_results_with_measure_object_only():
    code = _gate_code()
    # .Count only inside the helper, on Measure-Object's result.
    assert re.findall(r"[^\s]*\.Count\b", code) == ["Measure-Object).Count"]
    assert "function Get-ItemCount($Items)" in code
    assert "return ($Items | Measure-Object).Count" in code
    assert "(Get-ItemCount (Get-UninstallEntries)) -ne 0" in code
    assert code.count("(Get-ItemCount (Get-UninstallEntries)) -ne 0") == 2
    assert "$entries = @(Get-UninstallEntries)" in code
    assert "$payloadNotices = @(Get-ChildItem" in code


def test_installer_gate_reads_registry_values_null_safely():
    code = _gate_code()
    assert "function Get-PropertyValue($Object, [string] $Name)" in code
    assert "$Object.PSObject.Properties[$Name]" in code
    for name in ("PSPath", "PSChildName", "DisplayVersion", "InstallLocation"):
        assert f"Get-PropertyValue $entry '{name}'" in code, name
        assert f"$entry.{name}" not in code, name
    assert "(Get-PropertyValue $_ 'DisplayName') -eq 'MeManga'" in code
    # No property of a pipeline item is read directly.
    assert "$_.DisplayName" not in code and "$_.PSObject.Properties['DisplayName']" not in code


def test_installer_gate_reports_where_it_failed_and_cleans_up():
    code = _gate_code()
    # Fail throws, so every failure reaches the one catch block.
    assert re.search(r"function Fail\(\[string\] \$Message\) \{\s*throw \$Message\s*\}", code)
    assert "exit 1" not in code
    try_at = code.index("\ntry {")
    catch_at = code.index("} catch {\n    $gateExit = 1")
    finally_at = code.index("} finally {")
    assert try_at < catch_at < finally_at < code.index("exit $gateExit")
    catch = code[catch_at:finally_at]
    assert "$_.InvocationInfo.PositionMessage" in catch
    assert "$_.ScriptStackTrace" in catch
    assert "::error::$($_.Exception.Message)" in catch
    # Whatever this run installed is uninstalled, also after a failure, and
    # never a MeManga that was there before (the check before the install
    # fails first).
    final = code[finally_at:code.index("exit $gateExit")]
    assert "if ($installStarted -and -not $uninstalled) { Remove-Installed }" in final
    assert (code.index("exists before the install") < code.index("$installStarted = $true")
            < code.index("Start-Process -FilePath $Setup"))
    assert code.index("$uninstalled = $true") > code.index("Wait-Removed $app 60")
    cleanup = code[code.index("function Remove-Installed"):code.index("$app = Join-Path")]
    assert "unins000.exe" in cleanup and "'/VERYSILENT'" in cleanup
    assert "Wait-Removed $app 60" in cleanup
    # Cleanup never masks the gate's own error.
    assert "} catch {" in cleanup and "Cleanup failed" in cleanup
