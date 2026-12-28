# Sync with AniList or MyAnimeList

MeManga can connect to your AniList or MyAnimeList account, import your
lists into the library, and keep your reading progress there in step with
the chapters you finish here. Both work in the desktop app and on the
command line.

## Get a client ID of your own

MeManga has no built-in client ID. You register a client with each tracker
you want to use, and give MeManga only its client ID. MeManga never asks for
your tracker password or a client secret.

**AniList**

1. Create a client at <https://anilist.co/settings/developer>.
2. Set its Redirect URL to `https://anilist.co/api/v2/oauth/pin`.
3. Copy its client ID. It is a number.

**MyAnimeList**

1. Create an ID at <https://myanimelist.net/apiconfig>.
2. Choose the App Type **other**. It has no client secret, and the type
   cannot be changed later.
3. Set the App Redirect URL to `http://localhost:38917/oauth/callback`, or
   to the address in [`trackers.mal.redirect_uri`](../reference/config#trackers-mal-redirect-uri)
   if you changed it.
4. Copy its Client ID.

Enter the ID as **AniList client ID** or **MyAnimeList client ID** under
**Advanced** in **Settings → Trackers** and choose **Save settings**, or set
it on the command line:

```sh
memanga config set trackers.anilist.client_id ID
memanga config set trackers.mal.client_id ID
```

**Settings → Trackers** also lists these steps under **How to get a client ID**.

## Connect

In the desktop app, choose **Connect** next to the tracker under
**Accounts** in **Settings → Trackers**. When no client ID is saved yet, it
first asks for one and shows how to get it.
On the command line, run `memanga tracker connect anilist` or
`memanga tracker connect mal`.

- **AniList:** approve MeManga in the browser, then paste the token the page
  shows. If the page shows an error instead, paste the whole address from the
  address bar. On the command line, `--token-file FILE` reads it from a file,
  or from standard input with `-`. Use it when the copied token wraps over
  several lines.
- **MyAnimeList:** approve MeManga, and the browser comes back to MeManga on
  this computer. If it cannot, paste the whole address the browser ends on.
  The page will not load. On a machine without a browser, use
  `memanga tracker connect mal --paste`.

The sign-in is kept in the system keyring. When there is no usable keyring,
it is kept in `tracker_tokens.json` in the config folder, which only you can
read. It is never written to `config.yaml`, `state.json`, their backups or
an export. **Settings → Trackers** shows where it is kept and, for AniList,
when it expires. Reconnect before that date. MyAnimeList renews the sign-in
by itself.

To use another account in the app, choose **Disconnect**, then **Connect**
and sign in with the other account. When a tracker needs a new sign-in,
**Reconnect** is offered instead; signing in there with a different account
asks first, and **Switch account** rebuilds the saved sync details for that
tracker and drops its waiting updates. On the command line,
`memanga tracker connect` asks the same while another account is connected,
and `--yes` answers for you.

The `memanga tracker` commands, except `memanga tracker status`, cannot run
while the desktop app is open. Close the app first.

## Import your lists

**Import…** in **Settings → Trackers**, or
`memanga tracker import` on the command line, reads your whole list on each
connected tracker. It shows what would be added before anything is added,
and it never sends anything to a tracker.

| Status on the tracker | Status in MeManga |
|---|---|
| Reading, Re-reading | Reading |
| Planning | Plan to read |
| Paused | On hold |
| Completed | Completed |
| Dropped | Plan to read, with auto-download off |

- **New series** are added without a source, in manual mode. Nothing is
  downloaded, checked or emailed. The **Trackers** card on the series' page
  shows their chapter on the tracker; no chapter is shown as downloaded.
- **A source** can be chosen in a row's editor (the pencil button): **Find a
  source** searches for it, or paste the address of the series on a supported
  source and choose **Use address**. **Remove source** takes it away again.
  Leaving it as **None** adds the series without one.
- **Auto-download** can be turned on for a row you are reading, once it has a
  source and progress of at least 1 on the tracker. The next library check then
  downloads every chapter after that number that the source lists. If the
  source numbers its chapters differently from the tracker, more chapters
  than you expect count as new.
- **Series already in the library** show **Not changed**. They keep their
  source, status and download mode. The import links them and refreshes their
  tracker details only.

On the command line, `memanga tracker import --dry-run` shows the preview
only. To choose sources or auto-download there, write the plan to a file,
edit it, and apply it within 24 hours:

```sh
memanga tracker import --plan-out FILE
memanga tracker import --apply FILE
```

`memanga tracker import --help` and the
[command reference](../reference/cli#memanga-tracker-import) describe the
other options.

## Series without a source

A series without a source shows **No source** in the **Sources** card
on its page. Choose **Change** there to open **Edit series**. Then paste the
address of the series on a supported source, or use **Find a source…** to
search for one, and choose **Save changes**. Choosing a source does not
change the mode and does not start a check.

When you switch such a series to **Auto** in the app, MeManga first records
that only chapters after the tracker's progress are new. With no progress
and no earlier download, Auto downloads every chapter the source lists.
`memanga edit --mode auto` does not record that starting point.

A first batch that looks too large is held back and reported in
**Notifications**. You accept it on the command line, not in the app. See
[when a check holds chapters back](./cli#when-a-check-holds-chapters-back).

## Link a series

The **Trackers** card on a series' page shows what MeManga last read from
each tracker. Opening the page asks no tracker.

- **Link** searches the tracker for the series' title and lists the entries
  it finds, with their kind and chapter count. Choose **Link** on the right
  one. The search needs a connected tracker; if it is not connected, the
  dialog connects it first.
- **Enter the id or page address instead**, or **Link by id or address
  instead** while connecting, takes the tracker's id or the address of its
  manga page, such as `https://anilist.co/manga/ID` or
  `https://myanimelist.net/manga/ID`. This needs no connection.
- **Manage** on a linked tracker has **Open on AniList** or **Open on
  MyAnimeList**, **Sync now** and **Unlink**. **Sync now** reads every
  connected tracker for the whole library, as described under
  [Sync now](#sync-now). **Unlink** removes the link; the entry stays on
  your tracker list. While the tracker is connected, the dialog then
  searches it for the series' title again, as **Link** does.

The search sends the series' title to the tracker, as described under
[Network connections](../reference/network#trackers). On MyAnimeList it
needs at least 3 characters; for a shorter title nothing is found, so enter
the id or address. Adult entries are listed too, without a mark.

Linking by id or address sends nothing. Unlink removes only the link kept
by MeManga. In the app, while the tracker is connected, the title search
follows it, with your sign-in. `memanga tracker unlink` and unlinking while
the tracker is not connected make no tracker request. Linking and unlinking
do not change the status, mode or source. An id you enter is not checked
when you link, so a
wrong one shows at the next sync. Replacing a link drops what was stored
for the old one, including an update that was waiting.

On the command line:

```sh
memanga tracker link "TITLE" anilist ID_OR_URL
memanga tracker unlink "TITLE" anilist
```

## How progress is sent

Only a chapter marked as read counts: one you finish in the reader, or one
you mark with `memanga read`. Opening a chapter, the reader's place in it,
and downloads are never sent. Progress is the highest chapter read, here or
elsewhere.

**Send finished chapters to connected trackers** in **Settings → Trackers**
(`trackers.auto_sync`) is on by default. Each chapter you mark as read makes
a waiting update. While the setting is on, waiting updates are sent by
themselves. While it is off, they wait until you turn it on or sync.
Imported progress alone, or progress that is only ahead here, starts no
automatic send. An update sends your highest chapter read for the series,
which can include imported progress. Updates may appear in your public
activity on the tracker.

### Sync now

**Sync now…** in **Settings → Trackers** reads the whole library on each
connected tracker. Nothing is sent or changed until you choose **Apply**.

- **Raise the progress here** lists series where a tracker is further.
- **Send to the trackers** lists updates where this computer is further.
- **Held: each needs its own tick** lists updates that need your consent one
  by one: a last chapter on AniList, adding a series again to a list it was
  removed from, marking a dropped series as Reading, and progress for a
  series being re-read there. Nothing selects them all, and a tick is not
  remembered.
- **Read again** reads the trackers again and clears your choices.
- A read older than 15 minutes is refused, and so is one followed by a change
  to a connection, the library or your progress here. Read again.
- **Stop** ends the sync after the current series. It undoes nothing: what
  was sent or raised stays. Ordinary updates and series to add again go out
  later by themselves, while automatic sending is on. A held last chapter, a
  re-read update and a Reading status must be ticked again in a new sync.

The series page has no sync of its own. On the command line,
`memanga tracker sync` shows the same preview and asks before it changes
anything. `memanga tracker sync "TITLE"` syncs one series. The
[command reference](../reference/cli#memanga-tracker-sync) lists the options.

## What MeManga sends

MeManga sends the chapter number. With it, it sends the status Reading when
you resume a series or add one. It never sends Completed, scores, notes,
tags, volumes, dates or re-read counts.

::: warning The last chapter of a series
- **MyAnimeList:** the last chapter is sent like any other. MeManga does not
  mark the series Completed there. Do that yourself on MyAnimeList.
- **AniList:** when its last chapter arrives, AniList marks the series
  Completed and sets your volumes read to the full count, replacing the
  number you have. MeManga therefore holds that chapter until you confirm
  it: tick it in Sync now, or answer its own question in
  `memanga tracker sync` on a terminal. With `--yes` it is skipped, also with
  `--include-held`, unless you add `--complete-and-set-volumes`.
- AniList often has no chapter count for a running series. Then nothing can
  be held, and if AniList completes the series by itself, MeManga reports it
  afterwards.
:::

A re-read entry that is at its last chapter is never written, on either
tracker. A tracker can also change fields by itself.

## Disconnect

**Disconnect** in **Settings → Trackers**, or
`memanga tracker disconnect anilist`, removes the sign-in from this
computer. The saved sync details are removed from `state.json`. Its backup
copy, `state.json.bak`, keeps them and the account name until the next save.

If the system keyring is locked or cannot be opened, MeManga still
disconnects and names the entries that may keep the old sign-in, so you
can unlock the keyring and delete them. The same applies when connecting
another account.

Series links stay unless you tick **Also remove the links of N series** in
the app, or add `--forget-links` on the command line.
Nothing is sent to the tracker: to revoke MeManga's access, remove it in your
account settings there.

## See also

- [Settings](../desktop/settings#trackers) and the
  [settings reference](../reference/config#trackers)
- [Network connections](../reference/network#trackers)
- [Data files and backups](../reference/state#files-in-the-config-folder)
