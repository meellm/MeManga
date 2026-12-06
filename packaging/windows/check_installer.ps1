<#
.SYNOPSIS
Release gate for MeManga-windows-x64-setup.exe (issue #320).

.DESCRIPTION
Installs the setup silently for the current user, as a user would get it,
checks the installed app and its uninstall entry, runs the installed
MeManga.exe --verify-playwright, then uninstalls it silently and checks
that the program folder, its uninstall entry and its shortcut are gone
while the user's settings folder is kept. Any failure exits non-zero.

Run it on a machine without MeManga installed, from the repository root
(check-bundle needs packaging/third_party_notices.py and Python):

    ./packaging/windows/check_installer.ps1 -Setup .\MeManga-windows-x64-setup.exe `
        -Notices release\THIRD_PARTY_NOTICES.txt

-Version defaults to the version in memanga/__init__.py.
#>
param(
    [Parameter(Mandatory = $true)] [string] $Setup,
    [Parameter(Mandatory = $true)] [string] $Notices,
    [string] $Version = ''
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

function Fail([string] $Message) {
    Write-Host "::error::$Message"
    exit 1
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
        Where-Object { $_.PSObject.Properties['DisplayName'] -and $_.DisplayName -eq 'MeManga' }
}

# Per-user install: {autopf} is the user's Programs folder.
$app = Join-Path $env:LOCALAPPDATA 'Programs\MeManga'
$exe = Join-Path $app 'MeManga.exe'
$shortcut = Join-Path ([Environment]::GetFolderPath('Programs')) 'MeManga.lnk'
$desktopShortcut = Join-Path ([Environment]::GetFolderPath('DesktopDirectory')) 'MeManga.lnk'
$userData = Join-Path $env:APPDATA 'memanga'
$installLog = Join-Path ([IO.Path]::GetTempPath()) 'memanga-install.log'
$uninstallLog = Join-Path ([IO.Path]::GetTempPath()) 'memanga-uninstall.log'
$noticesTool = Join-Path $PSScriptRoot '..\third_party_notices.py'
if (-not $Version) {
    $Version = "$(& python (Join-Path $PSScriptRoot 'windows_package.py') version)".Trim()
    if ($LASTEXITCODE -ne 0 -or -not $Version) { Fail 'could not read the project version' }
}

if (Test-Path -LiteralPath $app) { Fail "$app exists before the install; uninstall MeManga first" }
if (@(Get-UninstallEntries).Count -ne 0) { Fail 'a MeManga uninstall entry exists before the install' }

# --- Install ---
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

$entries = @(Get-UninstallEntries)
if ($entries.Count -ne 1) { Fail "expected one MeManga uninstall entry, found $($entries.Count)" }
$entry = $entries[0]
Write-Host "Uninstall entry: $($entry.PSPath)"
if ($entry.PSPath -notlike '*HKEY_CURRENT_USER*') { Fail 'the uninstall entry is not per-user (HKCU)' }
if ($entry.PSChildName -notmatch '^\{[0-9A-F-]{36}\}_is1$') { Fail "unexpected uninstall key $($entry.PSChildName)" }
if ($entry.DisplayVersion -ne $Version) { Fail "DisplayVersion is '$($entry.DisplayVersion)', expected '$Version'" }
if ($entry.InstallLocation.TrimEnd('\') -ne $app) { Fail "InstallLocation is '$($entry.InstallLocation)', expected '$app'" }

if (-not (Test-Path -LiteralPath $shortcut)) { Fail "Start Menu shortcut $shortcut is missing" }
if (Test-Path -LiteralPath $desktopShortcut) { Fail 'a desktop shortcut was created although that task is off by default' }

$notices = @(Get-ChildItem -LiteralPath $app -Recurse -Force -Filter 'THIRD_PARTY_NOTICES*')
if ($notices.Count -ne 0) { Fail "the installed folder carries $($notices[0].FullName)" }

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
# The uninstaller finishes from a temporary copy of itself, so the folder
# can outlive the first process for a moment.
$deadline = (Get-Date).AddSeconds(60)
while ((Test-Path -LiteralPath $app) -and (Get-Date) -lt $deadline) { Start-Sleep -Seconds 1 }
if (Test-Path -LiteralPath $app) {
    Get-ChildItem -LiteralPath $app -Recurse -Force | ForEach-Object { Write-Host "left: $($_.FullName)" }
    Show-Log $uninstallLog 'uninstall log'
    Fail "$app is still there after the uninstall"
}
if (@(Get-UninstallEntries).Count -ne 0) { Fail 'the uninstall entry is still there' }
if (Test-Path -LiteralPath $shortcut) { Fail 'the Start Menu shortcut is still there' }
if ($hadUserData -and -not (Test-Path -LiteralPath $userData)) { Fail "the uninstall removed the user's $userData" }

Write-Host "OK: installed to $app, ran, and uninstalled cleanly"
