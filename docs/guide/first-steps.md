# First steps

This page takes you from a fresh install to a working setup, without
downloading any chapters. If MeManga is not installed yet, start with
[Download and install](./install).

## Desktop app

1. Start MeManga. The first time, it asks where downloads should go, then
   asks to download the
   [browser components](./install#first-start-browser-components) it needs
   for some sources.
2. The window opens on **Library**, which is empty at first. Later starts
   bring the window back at its last size and place, maximised if it was.
   On Wayland the system places it, so only the size and the maximised
   state come back. <Badge type="info" text="Not in v0.6.0" />
3. The tabs at the top of the window open the main areas, and the bell
   next to **Add manga** opens **Notifications**. In v0.6.0 they are all in
   the sidebar.

| Area | What it is for |
|---|---|
| Library | The series you follow |
| Search | Find a series across the enabled sources |
| Downloads | Chapters being downloaded |
| Sources | The sites MeManga can read |
| Settings | Download folder, output format, email delivery and more |
| Notifications (the bell) | Messages from MeManga |

To follow a series, use **Add manga** in the Library, or find it with
**Search**.

The desktop app is described in three pages:
[Library and downloads](../desktop/library), [Reader](../desktop/reader) and
[Settings](../desktop/settings).

## Command line

The commands in this section need the `memanga` command.
[Download and install](./install) covers the ways to get it.

### Check the installation

None of these commands downloads chapters.

| Command | What it does |
|---|---|
| `memanga --version` | Shows the installed version |
| `memanga setup` | Creates a missing config file and folders, and checks the browser components |
| `memanga doctor` | Runs local health checks |
| `memanga config path` | Shows where the config file is |
| `memanga status` | Shows the current status and configuration |
| `memanga sources` | Lists the sources MeManga knows |

`memanga doctor` exits with 0 when no check fails and 1 when one does, so a
script can test it.

### Follow a series

::: warning Replace the placeholders before running
`TITLE` and `URL` below are placeholders, not working values. Replace `TITLE`
with the name you want to give the series and `URL` with the address of its
page on a source that MeManga supports. `memanga sources` lists them.
:::

```sh
memanga add -t "TITLE" -u "URL"
```

To be asked for the details one at a time instead, run `memanga add -i` in a
terminal.

### See what a check would do

```sh
memanga check --dry-run
```

A dry run lists the chapters MeManga would download. It does not download
them and it does not change your library. It still connects to the source
sites to look for chapters, so it needs a network connection.

When you are ready to download, run `memanga check` without `--dry-run`.
What you download, and from where, is your decision and your
responsibility.

### View your library or remove a series {#look-at-your-library-or-undo}

List the series you follow:

```sh
memanga list
```

Stop following one. Replace `TITLE` with its name first:

```sh
memanga remove "TITLE"
```

`memanga remove` asks before it removes anything. It keeps downloaded files
unless you tell it otherwise.

### The interactive menu

Running `memanga` with no command, or `memanga tui`, opens a menu in the
terminal. It groups everyday tasks under Library, Chapters, Setup and
Backup: type the number or letter of an entry. Enter alone only shows the
menu again. Each entry asks its questions, then runs the matching `memanga`
command. In **Check for new chapters** and **Import library**, the default
choice is a preview, which downloads or changes nothing. At a question the menu asks, `b`
goes back. At the main menu, `?` shows help and `q` quits.

While the menu is open, scheduled checks, the desktop app and most other
`memanga` commands cannot start; read-only commands such as `memanga list`
still work. The menu needs a real terminal, so use the commands above in
scripts.

## Where your files are {#where-things-went}

Your settings, library and downloads are in the folders listed under
[where MeManga keeps its files](./install#where-memanga-keeps-its-files).

## Where to go next {#next}

- [Library and downloads](../desktop/library), [Reader](../desktop/reader)
  and [Settings](../desktop/settings) describe the desktop app.
- [Use the command line](./cli) goes from search to downloaded chapters.
- [Send chapters to a Kindle](./kindle) sets up email delivery.
- More pages are on the way. Until then, the [docs overview](./) lists where
  to read about everything else.
