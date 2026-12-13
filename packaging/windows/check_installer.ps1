<#
.SYNOPSIS
Release gate for MeManga-windows-x64-setup.exe (issue #320).

.DESCRIPTION
Installs the setup silently for the current user, as a user would get it,
checks the installed app, its version resource and its uninstall entry,
runs the installed
MeManga.exe --verify-playwright and --verify-qml, then uninstalls it
silently and checks that the program folder, its uninstall entry and its
shortcut are gone while the user's settings folder is kept. Any failure
exits non-zero and prints where in this script it happened; whatever this
run installed is uninstalled again on the way out.

Run it on a machine without MeManga installed, from the repository root
(check-bundle needs packaging/third_party_notices.py and Python):

    ./packaging/windows/check_installer.ps1 -Setup .\MeManga-windows-x64-setup.exe `
        -Notices release\THIRD_PARTY_NOTICES.txt

-Version defaults to the version in memanga/__init__.py.

Written for Set-StrictMode -Version Latest:
- PowerShell variable names ignore case, so no variable below shares a
  name with a parameter ($Setup, $Notices, $Version); assigning to one
  would convert the value to the parameter's type.
- A pipeline returns $null, one object or an array, so results are
  counted with Get-ItemCount (Measure-Object), never with .Count.
- Registry values are read with Get-PropertyValue, which gives $null for
  a value the entry does not have instead of failing.
#>
param(
    [Parameter(Mandatory = $true)] [string] $Setup,
    [Parameter(Mandatory = $true)] [string] $Notices,
    [string] $Version = ''
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

function Fail([string] $Message) {
    throw $Message
}

function Get-ItemCount($Items) {
    # Measure-Object counts $null as nothing and one object as one.
    return ($Items | Measure-Object).Count
}

function Get-PropertyValue($Object, [string] $Name) {
    if ($null -eq $Object) { return $null }
    $property = $Object.PSObject.Properties[$Name]
    if ($null -eq $property) { return $null }
    return $property.Value
}

function Show-Log([string] $Path, [string] $Title) {
    Write-Host "----- $Title -----"
    Get-Content -LiteralPath $Path -ErrorAction SilentlyContinue
}

function Get-UninstallEntries {
    $keys = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\*',
            'HKLM:\Software\Microsoft\Windows\CurrentVersion\Uninstall\*',
            'HKLM:\Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\*'
    Get-ItemProperty -Path $keys -ErrorAction SilentlyContinue |
        Where-Object { (Get-PropertyValue $_ 'DisplayName') -eq 'MeManga' }
}

function Wait-Removed([string] $Path, [int] $Seconds) {
    # The uninstaller finishes from a temporary copy of itself, so the folder
    # can outlive the first process for a moment.
    $deadline = (Get-Date).AddSeconds($Seconds)
    while ((Test-Path -LiteralPath $Path) -and (Get-Date) -lt $deadline) { Start-Sleep -Seconds 1 }
    return -not (Test-Path -LiteralPath $Path)
}

function Remove-Installed {
    # Best effort, after a failure: leave nothing of this run behind.
    try {
        Get-Process -Name 'MeManga' -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
        $cleanupUninstaller = Join-Path $app 'unins000.exe'
        if (Test-Path -LiteralPath $cleanupUninstaller -PathType Leaf) {
            Write-Host "Cleanup: running $cleanupUninstaller"
            $u = Start-Process -FilePath $cleanupUninstaller -PassThru -Wait -ArgumentList `
                '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', "/LOG=`"$cleanupLog`""
            Write-Host "Cleanup: the uninstaller exited with $($u.ExitCode)"
            if (-not (Wait-Removed $app 60)) {
                Get-ChildItem -LiteralPath $app -Recurse -Force -ErrorAction SilentlyContinue |
                    ForEach-Object { Write-Host "Cleanup: left $($_.FullName)" }
            }
        } elseif (Test-Path -LiteralPath $app) {
            Write-Host "Cleanup: $app has no uninstaller; left in place"
        } else {
            Write-Host 'Cleanup: nothing was installed'
        }
    } catch {
        Write-Host "Cleanup failed: $($_.Exception.Message)"
    }
}

# Per-user install: {autopf} is the user's Programs folder.
$app = Join-Path $env:LOCALAPPDATA 'Programs\MeManga'
$exe = Join-Path $app 'MeManga.exe'
$shortcut = Join-Path ([Environment]::GetFolderPath('Programs')) 'MeManga.lnk'
$desktopShortcut = Join-Path ([Environment]::GetFolderPath('DesktopDirectory')) 'MeManga.lnk'
$userData = Join-Path $env:APPDATA 'memanga'
$installLog = Join-Path ([IO.Path]::GetTempPath()) 'memanga-install.log'
$uninstallLog = Join-Path ([IO.Path]::GetTempPath()) 'memanga-uninstall.log'
$cleanupLog = Join-Path ([IO.Path]::GetTempPath()) 'memanga-cleanup-uninstall.log'
$noticesTool = Join-Path $PSScriptRoot '..\third_party_notices.py'

# Set once the setup has been started, and once this gate's own uninstall
# has passed: the finally block cleans up in between.
$installStarted = $false
$uninstalled = $false
$gateExit = 0

try {
    if (-not $Version) {
        $Version = "$(& python (Join-Path $PSScriptRoot 'windows_package.py') version)".Trim()
        if ($LASTEXITCODE -ne 0 -or -not $Version) { Fail 'could not read the project version' }
    }

    if (Test-Path -LiteralPath $app) { Fail "$app exists before the install; uninstall MeManga first" }
    if ((Get-ItemCount (Get-UninstallEntries)) -ne 0) { Fail 'a MeManga uninstall entry exists before the install' }

    # --- Install ---
    $installStarted = $true
    $p = Start-Process -FilePath $Setup -PassThru -Wait -ArgumentList `
        '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', "/LOG=`"$installLog`""
    if ($p.ExitCode -ne 0) {
        Show-Log $installLog 'install log'
        Fail "setup exited with $($p.ExitCode)"
    }
    if (-not (Test-Path -LiteralPath $exe -PathType Leaf)) {
        Show-Log $installLog 'install log'
        Fail "$exe is missing after the install"
    }

    # The version resource built from memanga/__init__.py: its file version
    # is the project version, and its product version starts with it.
    $exeVersionInfo = (Get-Item -LiteralPath $exe).VersionInfo
    $exeFileVersion = "$($exeVersionInfo.FileVersion)".Trim()
    $exeProductVersion = "$($exeVersionInfo.ProductVersion)".Trim()
    Write-Host "MeManga.exe file version: '$exeFileVersion', product version: '$exeProductVersion'"
    if (-not $exeFileVersion) { Fail "$exe has no file version" }
    if ($exeFileVersion -ne $Version) { Fail "the file version of $exe is '$exeFileVersion', expected '$Version'" }
    if (-not $exeProductVersion.StartsWith($Version)) {
        Fail "the product version of $exe is '$exeProductVersion', expected it to start with '$Version'"
    }

    $entries = @(Get-UninstallEntries)
    $entryCount = Get-ItemCount $entries
    if ($entryCount -ne 1) { Fail "expected one MeManga uninstall entry, found $entryCount" }
    $entry = $entries[0]
    $entryPath = Get-PropertyValue $entry 'PSPath'
    $entryKey = Get-PropertyValue $entry 'PSChildName'
    $displayVersion = Get-PropertyValue $entry 'DisplayVersion'
    $installLocation = Get-PropertyValue $entry 'InstallLocation'
    Write-Host "Uninstall entry: $entryPath"
    if ("$entryPath" -notlike '*HKEY_CURRENT_USER*') { Fail 'the uninstall entry is not per-user (HKCU)' }
    if ("$entryKey" -notmatch '^\{[0-9A-F-]{36}\}_is1$') { Fail "unexpected uninstall key $entryKey" }
    if ("$displayVersion" -ne $Version) { Fail "DisplayVersion is '$displayVersion', expected '$Version'" }
    if ("$installLocation".TrimEnd('\') -ne $app) { Fail "InstallLocation is '$installLocation', expected '$app'" }

    if (-not (Test-Path -LiteralPath $shortcut)) { Fail "Start Menu shortcut $shortcut is missing" }
    if (Test-Path -LiteralPath $desktopShortcut) { Fail 'a desktop shortcut was created although that task is off by default' }

    $payloadNotices = @(Get-ChildItem -LiteralPath $app -Recurse -Force -Filter 'THIRD_PARTY_NOTICES*')
    if ((Get-ItemCount $payloadNotices) -ne 0) { Fail "the installed folder carries $($payloadNotices[0].FullName)" }

    # Issue #381: the LGPL components are separate, replaceable files here too.
    & python $noticesTool check-bundle $app --notices $Notices
    if ($LASTEXITCODE -ne 0) { Fail 'check-bundle failed on the installed folder' }

    # --- Run ---
    # Without stream redirection, as a double-click starts it (issue #28).
    $p = Start-Process -FilePath $exe -ArgumentList '--verify-playwright' -PassThru -Wait
    if ($p.ExitCode -ne 0) {
        Show-Log (Join-Path $userData 'runtime.log') 'runtime.log'
        Show-Log (Join-Path $env:USERPROFILE '.config\memanga\runtime.log') 'runtime.log (legacy folder)'
        Fail "the installed MeManga.exe --verify-playwright exited with $($p.ExitCode)"
    }
    # The Qt Quick interface: its QML files, fonts and Qt modules load.
    $p = Start-Process -FilePath $exe -ArgumentList '--verify-qml' -PassThru -Wait
    if ($p.ExitCode -ne 0) {
        Show-Log (Join-Path $userData 'runtime.log') 'runtime.log'
        Show-Log (Join-Path $env:USERPROFILE '.config\memanga\runtime.log') 'runtime.log (legacy folder)'
        Fail "the installed MeManga.exe --verify-qml exited with $($p.ExitCode)"
    }
    $hadUserData = Test-Path -LiteralPath $userData

    # --- Uninstall ---
    $uninstaller = Join-Path $app 'unins000.exe'
    if (-not (Test-Path -LiteralPath $uninstaller -PathType Leaf)) { Fail "$uninstaller is missing" }
    $p = Start-Process -FilePath $uninstaller -PassThru -Wait -ArgumentList `
        '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', "/LOG=`"$uninstallLog`""
    if ($p.ExitCode -ne 0) {
        Show-Log $uninstallLog 'uninstall log'
        Fail "the uninstaller exited with $($p.ExitCode)"
    }
    if (-not (Wait-Removed $app 60)) {
        Get-ChildItem -LiteralPath $app -Recurse -Force | ForEach-Object { Write-Host "left: $($_.FullName)" }
        Show-Log $uninstallLog 'uninstall log'
        Fail "$app is still there after the uninstall"
    }
    $uninstalled = $true
    if ((Get-ItemCount (Get-UninstallEntries)) -ne 0) { Fail 'the uninstall entry is still there' }
    if (Test-Path -LiteralPath $shortcut) { Fail 'the Start Menu shortcut is still there' }
    if ($hadUserData -and -not (Test-Path -LiteralPath $userData)) { Fail "the uninstall removed the user's $userData" }

    Write-Host "OK: installed to $app, ran, and uninstalled cleanly"
} catch {
    $gateExit = 1
    Write-Host "::error::$($_.Exception.Message)"
    Write-Host '----- where -----'
    Write-Host $_.InvocationInfo.PositionMessage
    Write-Host '----- script stack -----'
    Write-Host $_.ScriptStackTrace
} finally {
    if ($installStarted -and -not $uninstalled) { Remove-Installed }
}
exit $gateExit
