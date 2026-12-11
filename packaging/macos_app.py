#!/usr/bin/env python3
"""macOS `.app` packaging for the MeManga RELEASE build (issue #163).

GitHub serves a raw executable as `application/octet-stream`, so a browser
download lands as a document that opens in TextEdit, without its
executable bit. MeManga ships as a normal, double-clickable macOS app:

    release/MeManga.app            (build_app.py, from PyInstaller)
      -> finished here             (Info.plist, PkgInfo, icon)
      -> signed                    (packaging/macos/adhoc_sign.sh, or
                                    codesign with a Developer ID)
      -> MeManga-macos-<arch>.dmg  (packaging/macos/make_dmg.sh, issue #320)

    MeManga.app/
      Contents/
        Info.plist             (CFBundleExecutable = MeManga, APPL)
        PkgInfo                ("APPL????")
        MacOS/MeManga          (the launcher, mode 0755)
        Frameworks/            (Python, Qt and the other native code)
        Resources/             (data files, icon.icns)

PyInstaller's BUNDLE lays out Frameworks and Resources, with relative
links between them, so nothing is unpacked when the app starts. This
module owns Info.plist: `build` writes it into that bundle. That breaks the
signature PyInstaller gave the bundle, so it is signed afterwards.

Everything here is pure stdlib and platform-independent so the whole
`build -> zip -> validate` pipeline is exercised by the unit tests on the
Linux CI leg — the arch check reads the Mach-O header directly instead of
shelling out to `lipo`. On the macOS release leg the workflow puts the
signed bundle on a disk image, and the disk image gate
(`packaging/macos/check_dmg.sh`) runs `validate` on the MeManga.app inside
the mounted image. The `.zip` support stays for local use and the tests;
the release no longer ships a zip.

Downloaded apps that are not Developer ID signed and notarized may be
reported by Gatekeeper as "damaged". When the optional Apple credentials
are configured, the release workflow signs the bundle with `codesign`,
notarizes it with `notarytool`, staples the ticket with `stapler`, and
assesses it with `spctl` — those Apple tools are the real trust check.
`validate --require-signed --require-stapled` adds a platform-independent
shape check on top for those builds: the bundle must carry its code
signature seal and stapled ticket, and the launcher must embed a Mach-O
code signature, so a notarized build cannot upload an unsigned or
unstapled app. Without the credentials the bundle is ad-hoc signed
(`packaging/macos/adhoc_sign.sh`) and validated with `--require-signed`
only: an ad-hoc signature has the same shape.

The bundle's LSMinimumSystemVersion is the leg's compatibility floor
(issue #320): macOS 14.0 for the Apple silicon build and 13.5 for the
Intel build. `build --min-macos` sets it; without it the floor is taken
from the launcher's own architecture, and a universal or unknown binary
gets the higher one.

CLI:
    python packaging/macos_app.py build    --app release/MeManga.app \
        --icon packaging/icon.icns [--min-macos 14.0]
    python packaging/macos_app.py zip      --app release/MeManga.app --out out.zip
    python packaging/macos_app.py validate --path out.zip --arch x86_64
    python packaging/macos_app.py validate --path out.zip --arch arm64 \
        --require-signed --require-stapled
"""

from __future__ import annotations

import argparse
import fnmatch
import os
import plistlib
import shutil
import stat
import struct
import sys
import zipfile
from pathlib import Path

APP_NAME = "MeManga"
# Reverse-DNS bundle id. `codesign` uses it as the signing identifier and
# notarization records it, so it must stay stable across releases.
BUNDLE_IDENTIFIER = "com.memanga.MeManga"

# Written by `codesign` when it seals the bundle (hashes of every file in
# Contents/), and by `stapler` when it attaches the notarization ticket.
SIGNATURE_SEAL_REL = "Contents/_CodeSignature/CodeResources"
STAPLED_TICKET_REL = "Contents/CodeResources"

# The oldest macOS each release build supports (issue #320), by the
# executable's architecture. Anything else (universal, unknown) gets the
# higher floor, so the bundle never claims more than a slice supports.
MIN_MACOS = {"arm64": "14.0", "x86_64": "13.5"}
MIN_MACOS_FALLBACK = "14.0"

FRAMEWORKS_REL = "Contents/Frameworks"
# Native libraries the app cannot start without, by file name: as a
# framework or as a plain library.
REQUIRED_LIBRARIES = (
    ("Python library", ("Python", "libpython3*.dylib")),
    ("Qt Core library", ("QtCore", "libQt6Core*.dylib")),
)

# ── Mach-O architecture detection ───────────────────────────────────────
# Parsing the header ourselves keeps the arch check identical on the Linux
# test leg and the macOS release leg (no dependency on `lipo`, which only
# exists on macOS). Only the leading 8 bytes matter: a 4-byte magic that
# encodes 32/64-bit + endianness, followed by the 4-byte CPU type.
_MH_MAGIC = 0xFEEDFACE      # 32-bit, big-endian file
_MH_CIGAM = 0xCEFAEDFE      # 32-bit, little-endian file
_MH_MAGIC_64 = 0xFEEDFACF   # 64-bit, big-endian file
_MH_CIGAM_64 = 0xCFFAEDFE   # 64-bit, little-endian file (normal on x86_64/arm64)
_FAT_MAGIC = 0xCAFEBABE     # universal ("fat") archive
_FAT_CIGAM = 0xBEBAFECA

_CPU_TYPE_X86_64 = 0x01000007
_CPU_TYPE_ARM64 = 0x0100000C
_LC_CODE_SIGNATURE = 0x1D
_CPU_NAMES = {_CPU_TYPE_X86_64: "x86_64", _CPU_TYPE_ARM64: "arm64"}


def read_macho_arch(header: bytes) -> str | None:
    """Return "x86_64", "arm64", "universal", or None for the given Mach-O
    header bytes (the first 8 are enough). None means "not a Mach-O" — i.e.
    something that would not launch as an app at all."""
    if len(header) < 8:
        return None
    # The magic is endianness-defining, so read it big-endian and match the
    # constant; that tells us how to read the CPU type that follows.
    magic = struct.unpack(">I", header[:4])[0]
    if magic in (_FAT_MAGIC, _FAT_CIGAM):
        return "universal"
    if magic in (_MH_MAGIC, _MH_MAGIC_64):
        cputype = struct.unpack(">I", header[4:8])[0]
    elif magic in (_MH_CIGAM, _MH_CIGAM_64):
        cputype = struct.unpack("<I", header[4:8])[0]
    else:
        return None
    return _CPU_NAMES.get(cputype)


def has_code_signature(data: bytes) -> bool:
    """True when the Mach-O `data` carries an LC_CODE_SIGNATURE load command
    (for a universal binary: its first slice). This proves a signature is
    embedded, not that it is a valid Developer ID one — `codesign --verify`
    and `spctl` in the release workflow check that."""
    if len(data) < 8:
        return False
    magic = struct.unpack(">I", data[:4])[0]
    if magic in (_FAT_MAGIC, _FAT_CIGAM):
        # fat_header and fat_arch entries are always big-endian.
        if len(data) < 28 or not struct.unpack(">I", data[4:8])[0]:
            return False
        offset = struct.unpack(">I", data[16:20])[0]
        return has_code_signature(data[offset:])
    if magic in (_MH_MAGIC, _MH_MAGIC_64):
        endian = ">"
    elif magic in (_MH_CIGAM, _MH_CIGAM_64):
        endian = "<"
    else:
        return False
    header_size = 32 if magic in (_MH_MAGIC_64, _MH_CIGAM_64) else 28
    if len(data) < header_size:
        return False
    ncmds = struct.unpack(endian + "I", data[16:20])[0]
    pos = header_size
    for _ in range(ncmds):
        if pos + 8 > len(data):
            return False
        cmd, cmdsize = struct.unpack(endian + "II", data[pos:pos + 8])
        if cmd == _LC_CODE_SIGNATURE:
            return True
        if cmdsize < 8:
            return False
        pos += cmdsize
    return False


# ── Finishing the .app bundle ────────────────────────────────────────────
def source_version() -> str:
    """Read `__version__` from memanga/__init__.py — the same string the app
    shows in its title bar — so Finder's "Get Info" matches the release."""
    init = Path(__file__).resolve().parent.parent / "memanga" / "__init__.py"
    try:
        for line in init.read_text(encoding="utf-8").splitlines():
            if line.startswith("__version__"):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    except OSError:
        pass
    return "0.0.0"


def default_min_macos(exe_header: bytes) -> str:
    """The LSMinimumSystemVersion for an executable starting with
    `exe_header`: its architecture's floor, else the higher one."""
    return MIN_MACOS.get(read_macho_arch(exe_header) or "", MIN_MACOS_FALLBACK)


def _check_min_macos(value: str) -> str:
    parts = value.split(".")
    if not (1 <= len(parts) <= 3 and all(p.isdigit() for p in parts)):
        raise ValueError(f"not a macOS version such as 14.0: {value!r}")
    return value


def _info_plist(app_name: str, version: str, has_icon: bool,
                min_macos: str = MIN_MACOS_FALLBACK) -> bytes:
    info = {
        "CFBundleName": app_name,
        "CFBundleDisplayName": app_name,
        # The launcher runs Contents/MacOS/<CFBundleExecutable>; it must
        # name the binary we drop in there or the app won't start.
        "CFBundleExecutable": app_name,
        "CFBundleIdentifier": BUNDLE_IDENTIFIER,
        "CFBundlePackageType": "APPL",
        "CFBundleInfoDictionaryVersion": "6.0",
        "CFBundleShortVersionString": version,
        "CFBundleVersion": version,
        "LSMinimumSystemVersion": min_macos,
        "NSHighResolutionCapable": True,
        "LSApplicationCategoryType": "public.app-category.utilities",
    }
    if has_icon:
        info["CFBundleIconFile"] = "icon.icns"
    return plistlib.dumps(info)


def finish_app_bundle(
    app,
    *,
    icon_path=None,
    version: str | None = None,
    min_macos: str | None = None,
) -> Path:
    """Write Info.plist, PkgInfo and the icon into `app`, the
    `<name>.app` PyInstaller built, and return it. Everything else in the
    bundle stays as it is, except that the launcher is made executable —
    that bit is the whole point of #163. `min_macos` is the
    LSMinimumSystemVersion; by default the floor of the launcher's
    architecture (MIN_MACOS). Sign the bundle after this."""
    app = Path(app)
    app_name = app.stem
    contents = app / "Contents"
    launcher = contents / "MacOS" / app_name
    if not launcher.is_file():
        raise FileNotFoundError(f"app launcher not found: {launcher}")
    if min_macos is None:
        with launcher.open("rb") as fh:
            min_macos = default_min_macos(fh.read(8))
    min_macos = _check_min_macos(min_macos)
    launcher.chmod(0o755)  # rwxr-xr-x — launchable

    icon = contents / "Resources" / "icon.icns"
    if icon_path and Path(icon_path).is_file():
        icon.parent.mkdir(exist_ok=True)
        shutil.copyfile(icon_path, icon)

    (contents / "Info.plist").write_bytes(
        _info_plist(app_name, version or source_version(), icon.is_file(), min_macos)
    )
    # Legacy 8-byte type/creator record. Modern macOS reads Info.plist, but
    # a well-formed bundle still carries it: 'APPL' type, '????' creator.
    (contents / "PkgInfo").write_bytes(b"APPL????")
    return app


# ── Zipping the bundle ──────────────────────────────────────────────────
# The release leg archives with `ditto` (canonical macOS tool). This
# portable zipper produces an equivalent archive for the unit tests and for
# any host without `ditto`. Two things must survive: the exec bit and the
# symbolic links between Frameworks and Resources. Both are stored in each
# entry's Unix mode; a link's content is its target.
_DIR_MODE = 0o755
_EXEC_MODE = 0o755
_DATA_MODE = 0o644


def _write_entry(zf, arcname, data, mode, *, is_dir=False, is_link=False):
    zi = zipfile.ZipInfo(arcname)
    type_bits = (stat.S_IFDIR if is_dir else stat.S_IFLNK if is_link
                 else stat.S_IFREG)
    # Unix permission bits live in the top 16 bits of external_attr, and
    # extractors only honour them when "version made by" says Unix (3).
    # Without this the unzipped binary is rw-r--r-- and the app can't
    # launch — exactly the #163 failure mode.
    zi.external_attr = ((type_bits | mode) & 0xFFFF) << 16
    zi.create_system = 3
    if is_dir:
        zi.external_attr |= 0x10  # MS-DOS directory attribute
        zf.writestr(zi, b"")
    else:
        zi.compress_type = zipfile.ZIP_DEFLATED
        zf.writestr(zi, data)


def zip_app_bundle(app_dir, zip_path, *, app_name: str = APP_NAME) -> Path:
    """Zip `<app_dir>` (a `*.app`) into `zip_path` with the bundle kept as the
    top-level `<app_name>.app/` folder, its Unix exec bits and its symbolic
    links preserved."""
    app_dir = Path(app_dir)
    zip_path = Path(zip_path)
    top = f"{app_name}.app"
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        _write_entry(zf, top + "/", b"", _DIR_MODE, is_dir=True)
        for path in sorted(app_dir.rglob("*")):
            rel = f"{top}/{path.relative_to(app_dir).as_posix()}"
            if path.is_symlink():
                _write_entry(zf, rel, os.readlink(path), _EXEC_MODE, is_link=True)
            elif path.is_dir():
                _write_entry(zf, rel + "/", b"", _DIR_MODE, is_dir=True)
            else:
                exec_bit = path.stat().st_mode & stat.S_IXUSR
                _write_entry(zf, rel, path.read_bytes(),
                             _EXEC_MODE if exec_bit else _DATA_MODE)
    return zip_path


# ── Validation (the release gate) ───────────────────────────────────────
def _check_arch(header: bytes, expected_arch: str | None) -> list[str]:
    arch = read_macho_arch(header)
    if arch is None:
        return ["MacOS/{0} is not a Mach-O binary — the app won't launch"
                .format(APP_NAME)]
    if expected_arch and arch != expected_arch:
        return [f"architecture is {arch!r}, expected {expected_arch!r}"]
    return []


def _check_plist(data: bytes | None, app_name: str) -> list[str]:
    if data is None:
        return [f"missing {app_name}.app/Contents/Info.plist"]
    try:
        info = plistlib.loads(data)
    except Exception:
        return [f"{app_name}.app/Contents/Info.plist is not a valid plist"]
    problems = []
    if info.get("CFBundleExecutable") != app_name:
        problems.append(
            "Info.plist CFBundleExecutable is "
            f"{info.get('CFBundleExecutable')!r}, expected {app_name!r}"
        )
    if info.get("CFBundlePackageType") != "APPL":
        problems.append("Info.plist CFBundlePackageType is not 'APPL'")
    return problems


def _check_signed_shape(exe_data: bytes | None, present, app_name: str, *,
                        require_signed: bool,
                        require_stapled: bool) -> list[str]:
    """`present(rel)` reports whether `<app_name>.app/<rel>` exists."""
    problems = []
    if require_signed:
        if not present(SIGNATURE_SEAL_REL):
            problems.append(f"missing {app_name}.app/{SIGNATURE_SEAL_REL} "
                            "— the bundle is not code-signed")
        if exe_data is not None and not has_code_signature(exe_data):
            problems.append(f"{app_name}.app/Contents/MacOS/{app_name} has "
                            "no embedded code signature")
    if require_stapled and not present(STAPLED_TICKET_REL):
        problems.append(f"missing {app_name}.app/{STAPLED_TICKET_REL} "
                        "— no notarization ticket is stapled")
    return problems


def _check_libraries(names) -> list[str]:
    """Problems with the native libraries of the bundle: `names` are the
    regular files (no links) under Contents/Frameworks. Without them the
    launcher starts and fails at once."""
    files = {name.rsplit("/", 1)[-1] for name in names}
    if not files:
        return [f"{FRAMEWORKS_REL} is missing or empty — the app has no libraries"]
    return [f"no {what} in {FRAMEWORKS_REL}" for what, patterns in REQUIRED_LIBRARIES
            if not any(fnmatch.fnmatchcase(name, p) for name in files for p in patterns)]


def _validate_dir(app: Path, app_name: str, expected_arch, *,
                  require_signed=False, require_stapled=False) -> list[str]:
    problems: list[str] = []
    exe = app / "Contents" / "MacOS" / app_name
    plist = app / "Contents" / "Info.plist"
    exe_data = None

    if not exe.is_file():
        problems.append(f"missing {app_name}.app/Contents/MacOS/{app_name}")
    else:
        if not (exe.stat().st_mode & stat.S_IXUSR):
            problems.append(
                f"{app_name}.app/Contents/MacOS/{app_name} is not executable")
        exe_data = exe.read_bytes()
        problems += _check_arch(exe_data[:8], expected_arch)

    problems += _check_plist(plist.read_bytes() if plist.is_file() else None,
                             app_name)
    frameworks = app / FRAMEWORKS_REL
    problems += _check_libraries(
        [p.relative_to(frameworks).as_posix() for p in frameworks.rglob("*")
         if p.is_file() and not p.is_symlink()])
    problems += _check_signed_shape(
        exe_data, lambda rel: (app / rel).is_file(), app_name,
        require_signed=require_signed, require_stapled=require_stapled)
    return problems


def _validate_zip(zip_path: Path, app_name: str, expected_arch, *,
                  require_signed=False, require_stapled=False) -> list[str]:
    exe_rel = f"{app_name}.app/Contents/MacOS/{app_name}"
    plist_rel = f"{app_name}.app/Contents/Info.plist"
    problems: list[str] = []
    exe_data = None
    with zipfile.ZipFile(zip_path) as zf:
        by_name = {zi.filename: zi for zi in zf.infolist()}

        if exe_rel not in by_name:
            problems.append(f"missing {exe_rel}")
        else:
            # Read the exec bit from the stored Unix mode, not from an
            # extraction — Python's zipfile drops permission bits on
            # extract, so checking the archive entry is what matters.
            mode = (by_name[exe_rel].external_attr >> 16) & 0o7777
            if not (mode & stat.S_IXUSR):
                problems.append(
                    f"{exe_rel} is not executable (mode {mode:04o})")
            exe_data = zf.read(exe_rel)
            problems += _check_arch(exe_data[:8], expected_arch)

        if plist_rel not in by_name:
            problems.append(f"missing {plist_rel}")
        else:
            problems += _check_plist(zf.read(plist_rel), app_name)
        problems += _check_libraries(
            [name for name, zi in by_name.items()
             if name.startswith(f"{app_name}.app/{FRAMEWORKS_REL}/")
             and not name.endswith("/")
             and not stat.S_ISLNK(zi.external_attr >> 16)])
    problems += _check_signed_shape(
        exe_data, lambda rel: f"{app_name}.app/{rel}" in by_name, app_name,
        require_signed=require_signed, require_stapled=require_stapled)
    return problems


def validate_app_bundle(path, *, app_name: str = APP_NAME,
                        expected_arch: str | None = None,
                        require_signed: bool = False,
                        require_stapled: bool = False) -> list[str]:
    """Return a list of problems (empty == a launchable app package) for a
    `.app` directory or a `.zip` archive of one. Checks the launcher binary
    exists with its exec bit, the Info.plist names it, the Python and Qt
    libraries are in Contents/Frameworks, and — when `expected_arch` is
    given — the launcher's Mach-O architecture matches.

    `require_signed` also demands the bundle's code signature seal and an
    embedded Mach-O signature on the launcher; `require_stapled` demands a
    stapled notarization ticket. These are shape checks only: whether
    Gatekeeper accepts the signature is proven by `codesign`/`spctl` on
    macOS."""
    path = Path(path)
    opts = dict(require_signed=require_signed,
                require_stapled=require_stapled)
    if path.is_dir():
        app = path if path.suffix == ".app" else path / f"{app_name}.app"
        if not app.is_dir():
            return [f"{path} contains no {app_name}.app"]
        return _validate_dir(app, app_name, expected_arch, **opts)
    if zipfile.is_zipfile(path):
        return _validate_zip(path, app_name, expected_arch, **opts)
    return [f"{path} is neither a {app_name}.app bundle nor a zip archive"]


# ── CLI ─────────────────────────────────────────────────────────────────
def _cmd_build(args) -> int:
    app = finish_app_bundle(args.app, icon_path=args.icon,
                            version=args.version, min_macos=args.min_macos)
    info = plistlib.loads((app / "Contents" / "Info.plist").read_bytes())
    print(f"finished {app} (LSMinimumSystemVersion {info['LSMinimumSystemVersion']})")
    if args.zip:
        zip_app_bundle(app, args.zip)
        print(f"zipped {args.zip}")
    return 0


def _cmd_zip(args) -> int:
    zip_app_bundle(args.app, args.out)
    print(f"zipped {args.out}")
    return 0


def _cmd_validate(args) -> int:
    problems = validate_app_bundle(args.path, expected_arch=args.arch,
                                   require_signed=args.require_signed,
                                   require_stapled=args.require_stapled)
    if problems:
        print(f"INVALID macOS app package: {args.path}")
        for p in problems:
            print(f"  - {p}")
        return 1
    suffix = f" ({args.arch})" if args.arch else ""
    if args.require_signed:
        suffix += ", signed"
    if args.require_stapled:
        suffix += ", stapled"
    print(f"OK: {args.path} is a launchable {APP_NAME}.app{suffix}")
    return 0


def _min_macos_arg(value: str) -> str:
    try:
        return _check_min_macos(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from None


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Package the MeManga release build as a macOS .app.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    b = sub.add_parser("build", help="write Info.plist, PkgInfo and the icon "
                                     "into the .app PyInstaller built")
    b.add_argument("--app", required=True, help="path to MeManga.app, changed in place")
    b.add_argument("--icon", help="optional .icns for Contents/Resources")
    b.add_argument("--version", help="override CFBundleShortVersionString")
    b.add_argument("--min-macos", type=_min_macos_arg,
                   help="LSMinimumSystemVersion, e.g. 14.0; default: the floor "
                        "of the launcher's architecture (arm64 14.0, "
                        "x86_64 13.5)")
    b.add_argument("--zip", help="also write a .zip of the built bundle here")
    b.set_defaults(func=_cmd_build)

    z = sub.add_parser("zip", help="zip an existing .app, preserving exec "
                                  "bits and links")
    z.add_argument("--app", required=True)
    z.add_argument("--out", required=True)
    z.set_defaults(func=_cmd_zip)

    v = sub.add_parser("validate", help="check a .app or .zip is launchable")
    v.add_argument("--path", required=True)
    v.add_argument("--arch", help="required Mach-O arch, e.g. x86_64 / arm64")
    v.add_argument("--require-signed", action="store_true",
                   help="require a code signature seal + embedded signature")
    v.add_argument("--require-stapled", action="store_true",
                   help="require a stapled notarization ticket")
    v.set_defaults(func=_cmd_validate)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
