; Inno Setup script for the MeManga Windows installer (issue #320).
;
; It installs the one-folder release build (release/MeManga: MeManga.exe and
; _internal/) for the current user, without administrator rights, into
; %LOCALAPPDATA%\Programs\MeManga, with a Start Menu shortcut and an
; uninstaller. The LGPL components stay separate files under _internal
; (issue #381), as in the portable .zip.
;
; Built by packaging/windows/windows_package.py, which passes:
;   ISCC /DAppVersion=<version> /DAppFileVersion=<a.b.c.d>
;        /DAppSourceDir=<one-folder app>
;        /DOutputDir=<folder for the setup> packaging\windows\memanga.iss
; AppFileVersion is the numeric form of AppVersion
; (packaging/version_resource.py), for the setup's own version resource.
; Relative paths below are relative to this file's folder.

; x64compatible (x64 Windows and Arm64 Windows 11) needs Inno Setup 6.3.
#if VER < EncodeVer(6,3,0)
  #error Inno Setup 6.3 or later is required to compile this script
#endif
#ifndef AppVersion
  #error Define AppVersion: ISCC /DAppVersion=<version>
#endif
#ifndef AppFileVersion
  #error Define AppFileVersion: ISCC /DAppFileVersion=<a.b.c.d>
#endif
#ifndef AppSourceDir
  #error Define AppSourceDir: ISCC /DAppSourceDir=<one-folder app>
#endif
#ifndef OutputDir
  #error Define OutputDir: ISCC /DOutputDir=<folder for the setup>
#endif

[Setup]
; Identifies MeManga to Windows (uninstall entry {...}_is1) across all
; versions, so a new version installs over the old one. Never change it.
AppId={{3E5C0849-F277-482B-B150-9652DD9FEC7E}
AppName=MeManga
AppVersion={#AppVersion}
; The setup's own version resource: numbers, and the version as text.
VersionInfoVersion={#AppFileVersion}
VersionInfoProductTextVersion={#AppVersion}
AppPublisher=MeManga
AppPublisherURL=https://github.com/meellm/MeManga
AppSupportURL=https://github.com/meellm/MeManga/issues
AppUpdatesURL=https://github.com/meellm/MeManga/releases
; Per-user install: no administrator rights, and {autopf} resolves to
; %LOCALAPPDATA%\Programs.
PrivilegesRequired=lowest
DefaultDirName={autopf}\MeManga
DisableProgramGroupPage=yes
; The app is x64; Arm64 Windows 11 runs it through emulation.
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
; The bundled Qt 6 needs Windows 10 1809 or later.
MinVersion=10.0.17763
WizardStyle=modern
Compression=lzma2/max
SolidCompression=yes
SetupIconFile=..\icon.ico
UninstallDisplayName=MeManga
UninstallDisplayIcon={app}\MeManga.exe
; A running MeManga is closed (and reopened) through the Windows Restart
; Manager before its files are replaced.
CloseApplications=yes
OutputDir={#OutputDir}
OutputBaseFilename=MeManga-windows-x64-setup

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[InstallDelete]
; An older version's runtime files must not stay next to the new ones: the
; one-folder layout changes between versions.
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "{#AppSourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\MeManga"; Filename: "{app}\MeManga.exe"
Name: "{autodesktop}\MeManga"; Filename: "{app}\MeManga.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\MeManga.exe"; Description: "{cm:LaunchProgram,MeManga}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; Only the program folder. Settings, the library and the downloaded browsers
; live in the user's profile (%APPDATA%\memanga, %LOCALAPPDATA%\ms-playwright)
; and are kept.
Type: filesandordirs; Name: "{app}\_internal"
