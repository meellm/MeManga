# Download and install

<script setup>
import { release } from '../.vitepress/release'
</script>

There are four ways to run MeManga. Pick the one that fits you.

| You want | Use | Status |
|---|---|---|
| The desktop app | [A release download](#desktop-app) | Available |
| The command line, for example on a server | [An install from source](#command-line-from-source) | Available |
| A container | [Docker](#docker) | Available |
| `pip`, `pipx` or `uv` from PyPI | [Package installs](#package-installs) | Available |

## Desktop app

<Badge type="tip" :text="'Release ' + release.tag" />

Download the file for your system from the
<a :href="release.url">{{ release.tag }} release page</a>.

<table>
  <thead>
    <tr><th scope="col">System</th><th scope="col">File</th></tr>
  </thead>
  <tbody>
    <tr v-for="asset in release.assets" :key="asset.file">
      <td>{{ asset.platform }}</td>
      <td><code>{{ asset.file }}</code></td>
    </tr>
  </tbody>
</table>

{{ release.tag }} has no desktop download for Linux on ARM, such as a
Raspberry Pi. Use the [command line](#command-line-from-source) or
[Docker](#docker) there. The development version adds Linux downloads for
ARM; see [Downloads in the development version](#development-version-downloads).

### Start the app {#start-it}

None of these files is an installer: you run the program straight from where
you unpacked it.

::: code-group

```text [Windows]
Unzip the download. It contains a folder. Run the program in it:

MeManga-windows-x64\MeManga.exe
```

```sh [macOS]
# Unzip the download. It contains MeManga.app.
unzip MeManga-macos-arm64.zip      # or MeManga-macos-x64.zip
open MeManga.app
```

```sh [Linux]
# The archive contains a folder with the program.
tar -xzf MeManga-linux-x64.tar.gz
./MeManga-linux-x64/MeManga
```

:::

On Linux, if the program does not start because the tool you extracted it
with dropped its permission to run, restore it with
`chmod +x MeManga-linux-x64/MeManga`.

::: warning macOS: the builds may not be signed
MeManga's macOS builds can be published without Apple signing or
notarization, so macOS may warn about the app or refuse to open it the first
time. [Troubleshooting](./troubleshooting#macos-says-the-app-cannot-be-opened)
shows how to open it.
:::

### Downloads in the development version {#development-version-downloads}

<Badge type="warning" text="Development version" />

These downloads are not in {{ release.tag }}. The development version builds
them, and they are on the release page from the next release on. The table
above stays the one for {{ release.tag }}.

| System | Files |
|---|---|
| Windows 10 version 1809 or later, x64 | `MeManga-windows-x64-setup.exe` (installer), `MeManga-windows-x64.zip` |
| macOS 14 or later, Apple silicon | `MeManga-macos-arm64.dmg` |
| macOS 13.5 or later, Intel | `MeManga-macos-x64.dmg` |
| Linux, x64 | `MeManga-linux-x64.tar.gz`, `MeManga-linux-x86_64.AppImage`, `MeManga-linux-amd64.deb`, `MeManga-linux-x86_64.flatpak` |
| Linux, ARM 64-bit | `MeManga-linux-arm64.tar.gz`, `MeManga-linux-aarch64.AppImage`, `MeManga-linux-arm64.deb`, `MeManga-linux-aarch64.flatpak` |

The `.tar.gz`, the AppImage and the `.deb` need glibc 2.31 or later, as in
Debian 11, Ubuntu 20.04 and newer. The Flatpak uses its own runtime. The
release page also has `SHA256SUMS`; see
[Check your download](#check-your-download).

Compared with {{ release.tag }}, the macOS download is a `.dmg` instead of a
`.zip`, and no download comes with a `THIRD_PARTY_NOTICES.txt`; see
[Third-party licenses](#third-party-licenses). The Windows downloads are not
signed. Without Apple notarization, the macOS app has only an ad-hoc
signature, not one with an Apple Developer ID. Windows and macOS may
therefore stop them the first time; see
[Troubleshooting](./troubleshooting#memanga-does-not-start).

- **Windows installer:** run `MeManga-windows-x64-setup.exe`. It installs
  MeManga for your user only, without administrator rights, in
  `%LOCALAPPDATA%\Programs\MeManga`, and adds it to the Start menu. A
  desktop shortcut is an option in the installer, off by default. A newer
  installer installs over the old version and keeps your settings.
- **Windows `.zip`:** unzip it and run `MeManga-windows-x64\MeManga.exe`, as
  for {{ release.tag }}.
- **macOS:** open the `.dmg` and drag **MeManga** to **Applications**.
- **Linux:** the commands below use the x64 file names. On ARM, use the
  `arm64` and `aarch64` files from the table.

::: code-group

```sh [.tar.gz]
tar -xzf MeManga-linux-x64.tar.gz
./MeManga-linux-x64/MeManga
```

```sh [AppImage]
chmod +x MeManga-linux-x86_64.AppImage
./MeManga-linux-x86_64.AppImage
```

```sh [.deb]
sudo apt install ./MeManga-linux-amd64.deb
memanga-desktop
```

```sh [Flatpak]
flatpak remote-add --user --if-not-exists flathub https://dl.flathub.org/repo/flathub.flatpakrepo
flatpak install --user --bundle MeManga-linux-x86_64.flatpak
flatpak run io.github.meellm.MeManga
```

:::

- The AppImage needs no `libfuse2`.
- The `.deb` installs the app in `/opt/MeManga`, the `memanga-desktop`
  command and an entry in the applications menu.
- The Flatpak takes its runtime, `org.freedesktop.Platform` 26.08, from
  Flathub; MeManga itself is not on Flathub, so it is not updated
  automatically. Install the file of a newer release the same way. The
  Flatpak is allowed to use the network, the display, the desktop's keyring
  for stored logins and, of your files, the Downloads folder, so keep the
  download folder inside it.

#### Check your download {#check-your-download}

`SHA256SUMS` lists the SHA-256 checksum of each download. Put it in the
folder with the files you downloaded, then:

::: code-group

```sh [Linux]
# Each file you downloaded must show OK.
sha256sum -c --ignore-missing SHA256SUMS
```

```sh [macOS]
# Compare the result with the line for this file in SHA256SUMS.
shasum -a 256 MeManga-macos-arm64.dmg
```

```powershell [Windows]
# Compare the result with the line for this file in SHA256SUMS;
# upper and lower case do not matter.
Get-FileHash .\MeManga-windows-x64-setup.exe -Algorithm SHA256
```

:::

Each download also has a build provenance attestation: a signed record of
the workflow run and the commit that built it. With the
[GitHub CLI](https://cli.github.com/), check it with
`gh attestation verify FILE -R meellm/MeManga`.

### First start: browser components

Some sources only work through a real browser, so MeManga uses its own
copies of Firefox and Chromium. The first time you start the app it asks to
download them. This is a large download; the app's own prompt estimates it
at about 250 MB.

If you skip it, MeManga opens right away. Sources that need a browser fail
until you install the components from **Settings → Advanced**.

### What changes after v0.4.4

If you are moving from v0.4.4, these things work differently:

- The Windows download is a `.zip` and the Linux archive holds a folder
  instead of a single file: `MeManga-windows-x64` with `MeManga.exe`, and
  `MeManga-linux-x64` with `MeManga`. Keep the `_internal` folder next to
  the program.
- The browser download can be skipped at first start and done later from
  **Settings → Advanced**.
- A new library asks once where downloads should go.
- Settings move to the usual folder for each system. See
  [where MeManga keeps its files](#where-memanga-keeps-its-files).

## Command line from source

<Badge type="warning" text="Development version" />

This installs the current development version from the repository. It can be
ahead of {{ release.tag }}.

You need Python 3.10 or newer and Git.

::: code-group

```sh [Linux and macOS]
git clone https://github.com/meellm/MeManga.git
cd MeManga
python3 -m venv .venv
source .venv/bin/activate
python -m pip install .
memanga setup
```

```powershell [Windows]
git clone https://github.com/meellm/MeManga.git
cd MeManga
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install .
memanga setup
```

:::

`memanga setup` prepares the first run. It is safe to run again at any time.

- It creates the config file and the download folder when they are missing.
  An existing config file is not changed.
- It checks that the Firefox and Chromium components are installed and start.
- It downloads missing components only after you agree on a terminal, or
  when you pass `--install-browsers`. With `--no-install-browsers` it never
  downloads them.
- It never runs `sudo` or a package manager. If system libraries are missing,
  it prints the command that installs them.

The `memanga` command is available while the virtual environment is active.

### Set up without questions

For a server or a script, `memanga setup` can run without asking anything:

```sh
memanga --config-dir /srv/memanga setup --install-browsers
```

- `--config-dir`, given before the command, puts the config file and the
  library data in that folder. Later commands use it only when they name it
  the same way, or when `MEMANGA_CONFIG_DIR` is set to it.
- The download folder is the one in that config file, `Downloads/MeManga`
  in the home folder by default. To use another, run
  `memanga --config-dir /srv/memanga config set delivery.download_dir PATH`
  and then run setup again.
- `--install-browsers` downloads missing browser components without asking.
  With `--no-install-browsers`, or without a terminal and without either
  option, nothing is downloaded and setup reports what is missing.
- When all browser components are present, setup starts each one once on
  an empty page to check that it runs, also with `--no-install-browsers`.
- It exits with `0` when everything is ready and `1` when a step still needs
  you; each step prints a line that says what to do.

### Desktop app from source

The default install is the command line only. To run the desktop app from
source, install the `gui` extra and start it:

```sh
python -m pip install ".[gui]"
memanga --gui
```

To build the desktop app yourself, see
[Build and release](../developer/build-release#build-the-desktop-app).

## Docker

A published image runs the command line in a container. It does not
include the desktop app. [Run MeManga in Docker](./docker) explains the
image, where your data is kept, and how to check on a schedule.

## Package installs

MeManga is on [PyPI](https://pypi.org/project/memanga/) as `memanga`. The
{{ release.tag }} package needs Python 3.11.5 or newer; the development
version needs Python 3.10 or newer. The default install is the command line
only.

::: code-group

```sh [pipx]
pipx install memanga
memanga setup
```

```sh [uv]
uv tool install memanga
memanga setup
```

```sh [pip]
# In a virtual environment.
python -m pip install memanga
memanga setup
```

:::

`memanga setup` prepares the first run, as described
[above](#command-line-from-source). For the desktop app, install the `gui`
extra, for example `pipx install "memanga[gui]"`, and start it with
`memanga --gui`.

## Third-party licenses

MeManga's own code is under the MIT license. The desktop downloads and the
Docker image also contain third-party software under its own licenses.
Among them, Qt, PySide6, Shiboken6 and img2pdf are used under the GNU LGPL.

The {{ release.tag }} downloads and the Docker image come with a
`THIRD_PARTY_NOTICES.txt` that reproduces those licenses, links the source
code of the LGPL components, and explains how to use a modified version of
them:

- on the release page, next to each {{ release.tag }} download;
- inside the {{ release.tag }} download: at the top of the Windows and
  Linux folders, and in `MeManga.app/Contents/Resources` on macOS;
- in the Docker image, in `/usr/share/doc/memanga/`.

<Badge type="warning" text="Development version" /> The [downloads of the development version](#development-version-downloads)
come with no notices file. For them, this section gives the same
information:

- **License texts:** the `packaging/licenses` folder of the
  [source](https://github.com/meellm/MeManga) at the release tag. The text
  of each release links it.
- **Source of the LGPL components**, for the versions pinned in
  `requirements/build.txt` at the release tag:
  - PySide6 and Shiboken6: the Qt for Python source archive of that version
    in <https://download.qt.io/official_releases/QtForPython/pyside6/>, and
    the tag `v` plus that version in
    <https://code.qt.io/cgit/pyside/pyside-setup.git>, which is its exact
    source;
  - Qt: the source of the Qt release in <https://download.qt.io/archive/qt/>
    that matches that version;
  - img2pdf: the release files of that version on
    [PyPI](https://pypi.org/project/img2pdf/).
- **MeManga's own source**, including the files the downloads are built from
  (`packaging/memanga-release.spec`, `build_app.py` and
  `requirements/build.txt`), at the release tag.

On Windows and Linux the app is a folder, so the LGPL components are
separate files under `_internal` that you can replace. In the development
version this holds for the Windows installer and `.zip`, the `.tar.gz` and
the `.deb`, which installs the folder in `/opt/MeManga`. The AppImage and
the Flatpak hold the same folder in a read-only image, so use the `.tar.gz`
of the same release to replace components.

On macOS the app is a single program file. To use a modified component,
build the app from the source at the release tag: install the pinned
packages with `pip install --no-deps -r requirements/build.txt`, install
the modified component in their place, then run
`python build_app.py --no-install`, which builds from the packages already
installed, and `python packaging/macos_app.py build --exe release/MeManga --dest release`.

Firefox and Chromium, which some sources need, are also third-party software
under their own licenses: the Docker image includes them, and the desktop app
and `memanga setup` download them only when you agree.

## Where MeManga keeps its files

MeManga keeps your settings and your library in `config.yaml`, and what it
has downloaded, what you have read and its history in `state.json`, both in
one config folder. [Data files and backups](../reference/state) explains
both files and their safety copies.

### In release v0.4.4

The config folder is `.config/memanga` in your user folder, on every system:

- Windows: `.config\memanga` in your user folder
- macOS and Linux: `~/.config/memanga`

Downloads go to `Downloads/MeManga` in your user folder unless you choose
another folder in the settings.

### From v0.5.0 {#in-the-development-version}

The config folder follows the convention of each system:

- Windows: `%APPDATA%\memanga`
- macOS: `~/Library/Application Support/memanga`
- Linux: `$XDG_CONFIG_HOME/memanga`, or `~/.config/memanga` when that
  variable is not set

The default download folder is still `Downloads/MeManga` in your user
folder.

You can also:

- print the config file location with `memanga config path`;
- use another config folder with `--config-dir DIR` before the command, or
  with the `MEMANGA_CONFIG_DIR` environment variable.

If your settings are still in `~/.config/memanga`, MeManga moves that folder
to the new location once, when it can do so safely.
Otherwise it keeps using the old folder.

<Badge type="warning" text="Development version" /> The Flatpak keeps its config folder in
`~/.var/app/io.github.meellm.MeManga/config/memanga` and its browser
components in `~/.var/app/io.github.meellm.MeManga/cache/ms-playwright`. It
has no access to `~/.config/memanga`, so it neither moves nor uses settings
from there. To keep them, close MeManga and copy the contents of that folder
into the Flatpak's config folder.
