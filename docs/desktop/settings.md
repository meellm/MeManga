# Settings

This page covers the settings of the desktop app that you are most likely to
change. Open the **Settings** tab at the top of the window. Changes apply
when you choose **Save settings**, except the theme, which switches at once.

While there are unsaved changes, the **Settings** tab shows a dot, and the
bar with **Save settings**, **Discard** and **Reset to defaults** stays in
view at the bottom of the page when you scroll. Closing MeManga
first asks about them: **Keep MeManga open** goes back to Settings, **Close
without saving** drops them. **Reset to defaults** asks before it resets,
and keeps your library, your download folder, your accounts and your blocked
groups. <Badge type="info" text="Not in v0.6.0" />

![The General settings with theme cards, delivery mode, download folder, output format, concurrent downloads and file naming](/media/settings-general.png)

<small>The General settings in the development version. The download folder is a sample value, not the default. [File names](#file-names) explains the `{date}` chip.</small>

## Theme

**Settings → General → Appearance** offers a dark and a light theme.

## Download folder and output format

**Settings → General** sets where chapters are saved and in which format.
Each series gets its own subfolder.

PDF and EPUB suit e-readers and can be sent to a Kindle. CBZ, ZIP and image
folders are kept on your computer only.

## Concurrent downloads

**Concurrent downloads** sets how many chapters download at the same time,
from 1 to 8. At most 2 of them come from the same source, to limit the load
on it. A higher number makes it more likely that a source limits you.

## File names

**File naming** takes a template for the file name of each chapter. The
default is `{title} - Chapter {chapter}`. Saved file names can use `{title}`,
`{chapter}` and `{source}`, and a preview under the field shows the name
they produce.

The field also offers a `{date}` chip, and the preview fills in the date, but
the saved file name keeps the literal text `{date}`. Leave it out of your
template.

## Storage and cover cache

Covers are stored on disk so the Library opens quickly.
**Clear cache** in **Settings → Advanced → Data** removes them; they are
downloaded again when needed. **Open logs folder** opens the folder with
MeManga's log files; [Troubleshooting](../guide/troubleshooting#log-files)
says what is in them.

## Back up and restore your library

**Library backup** in **Settings → Advanced → Data** saves your library to
a JSON file and reads it back: each series with the chapters downloaded and
read and where you stopped reading. Your settings and the app's history are
not in the file.

| Button | What it does |
|---|---|
| Export | Writes your series and their state to a file. |
| Import (merge) | Adds what is in the file to your current library. |
| Import (replace) | Replaces your current library with the file. |

The command line reads and writes the same file with `memanga export` and
`memanga import`. [Export and import](../reference/state#export-and-import)
describes the file and how a merge combines it with your library.

## Kindle delivery

Sending chapters to a Kindle is set up under **Settings → Kindle & email**:
**Deliver chapters** and **Send to Kindle for** under **Delivery**, your
addresses and app password, and the **Mail server** settings (**Server**,
**Port**, **Encryption**, **Timeout** and **Largest email**).
[Send chapters to a Kindle](../guide/kindle) explains it step by step.

## Trackers

**Settings → Trackers** connects AniList and MyAnimeList with a client ID of
your own, and has **Send finished chapters to connected trackers**,
**Sync now…** and **Import…**.
[Sync with AniList or MyAnimeList](../guide/trackers) explains each step.

## Run a command after each download

**Run a command after each chapter download** in **Settings → Advanced →
Downloads** runs a command of your own after each chapter is saved.
[Run a command after each download](../guide/post-processing) explains it
with an example.

## Network and privacy

**Settings → Advanced → Checking** turns the connection check, the
MangaDex cover search and the chapter counts in search on or off.
[Network connections](../reference/network) lists every connection the
app makes and what each setting changes.

## Reader and partial chapters

**Settings → Reader** has the reader's defaults (**Layout**, **Reading
direction**, **Fit**, **First page alone in spreads**, **Strip width** and
**Page gap**) and, under **Behaviour**, **Reader background**, **Read online
without downloading**, **Click the page edges to turn pages**, **Prefetch
the next chapter while reading** and **Remove a chapter from this device
after reading it**.

Some settings are described where they are used:

- [Read online](./reader#read-online),
  [prefetch](./reader#prefetch-the-next-chapter) and
  [remove after reading](./reader#remove-chapters-after-reading), on the
  reader page.
- [Partial chapters](./library#partial-chapters), on the library page.

## Cover cache limit and version details {#what-is-different-in-the-development-version}

- The cover cache has a size limit that you can change.
- **Settings → About** can copy version details for a bug report.
- **Show details** under **Diagnostics** in **Settings → About** shows them,
  including the **Playwright** version and, in a downloaded app, a **Build**
  row with its commit and build date. <Badge type="info" text="Not in v0.6.0" />
