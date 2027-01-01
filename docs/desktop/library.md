# Library and downloads

This page covers following series and downloading chapters in the desktop
app. The [reader](./reader) and the [settings](./settings) have their own
pages.

## Follow a series

There are two ways to add a series to your library.

- **Search.** Open **Search**, type a title and press Enter. MeManga asks
  every enabled source and lists the results. Choosing a result opens the
  add dialog with its details filled in.
- **Add manga.** In **Library**, choose **Add manga**. The dialog opens on
  **Find it for me**: type the series' name, and MeManga looks it up on the
  same enabled sources as **Search**. Choose one of the series it finds;
  MeManga then opens a few of the sites that list it and picks the one with
  the most chapters as primary. When a second site lists chapters too, it
  becomes the backup; otherwise there is none. **Choose the sources
  myself** switches to **Paste a link**
  with that pick filled in. To give the address yourself, choose **Paste a
  link** and paste the address of the series page on a supported source.

![The Library with the Resume reading card, the New chapters card and six sample series with their status and new-chapter counts](/media/app-library-1.0.0.png)

<small>The Library with sample series. Desktop app v1.0.0.</small>

With **Paste a link**, the add dialog asks for:

| Field | What it does |
|---|---|
| Source URL | The series page on the source. |
| Title | Optional. Without it, the title is taken from the address. |
| I'm currently on chapter | Optional. See [chapters you read elsewhere](#chapters-you-read-elsewhere). |
| Reading status | Reading, Plan to read or On hold. Set Completed or Dropped after adding, with the status picker on the series' page. |
| Add backup source | On at first; leave its address empty for no backup. A second site with the same series. See [Use a backup source](../guide/backup-sources). |
| Fallback delay (days) | How many days a new chapter found only on the backup waits for the main source before it is taken from the backup. |

### Which series are checked

A check of the whole library looks for new chapters only for series with
the status **Reading**. It runs from the check status in the title bar,
with F5 or Ctrl+R, or with **Check now** on the **New chapters** card,
which shows it when the card says **You are caught up**.
Series that are on hold, completed or dropped are skipped. **Check now** on
a series' own page, and **Check for updates** in its card menu in the
Library, always check that series, whatever its status.

## Auto and manual mode

Each series has a **Mode**, set on its page. A new series starts in
**Manual**.

| Mode | What happens after a check |
|---|---|
| Auto | New chapters are downloaded. |
| Manual | New chapters are listed, and you download the ones you want with the **Download** button on each row. |

In manual mode a check tells you how many new chapters are available and
leaves them for you to pick.

To download more than one chapter:

- **Download all** in a series' card menu in the Library downloads every
  chapter the source lists that is not saved yet or already waiting in
  **Downloads**, chapter 0 and chapters without a number included.
- **Download all N** on the **New chapters** card downloads only the new
  chapters, the ones after the last downloaded chapter, of every series
  that has some. It does not fetch older missing chapters or chapter 0.
- **Download from chapter…** on a series' page downloads the listed
  chapters from **From chapter** to **To chapter**, both included. **All
  unread**, **Latest 10** and **Everything** fill in both fields. Chapters
  already saved are skipped while **Skip chapters already on this device**
  is ticked, as it is at first. If downloading one again fails, the copy
  you had is kept.

![A series page with its status, reading progress, source, mode, reader layout, trackers and chapter list](/media/app-detail-1.0.0.png)

<small>The page of a sample series. Desktop app v1.0.0.</small>

## Chapters you read elsewhere

If you have already read part of a series somewhere else, enter the chapter
you are on in **I'm currently on chapter** when you add it. Every chapter
before that number is marked **Read elsewhere**. Those chapters are not
treated as new and are not downloaded by a check.

Leave the field empty to start from the beginning.

Choose **Edit** on the series' page to change or clear **I'm currently on
chapter**, which shows the number you gave when adding it. This updates
the **Read elsewhere** marks and where the next check starts looking for
new chapters; chapters you read or downloaded in MeManga keep their state.

## Trackers on a series' page

The **Trackers** card shows what MeManga last read from AniList and
MyAnimeList for the series. **Link** searches the tracker for the series,
and **Manage** on a linked tracker opens the series there or unlinks it.
Its **Sync now** reads every connected tracker for the whole library, as
**Sync now…** in **Settings → Trackers** does. A series imported without a
source shows **No source** in its **Sources** card; **Change** opens **Edit
series**, where **Find a source…** looks for one. See
[Sync with AniList or MyAnimeList](../guide/trackers#link-a-series).

## The chapter list

A series' page lists its chapters. Each row shows where the chapter stands:

| Row says | Meaning |
|---|---|
| New · not downloaded | Not on disk yet. **Download** fetches it. |
| Unread · on this device | On disk. **Read** opens it in the reader. |
| Reading · page N of M | The chapter you are reading, with the page you were on. |
| Read · on this device | You finished it in the reader. |
| Read elsewhere | Marked as read when adding the series, importing a tracker list or syncing with a tracker. If saved locally, says **Read elsewhere · on this device**. |
| Partial · N of M pages missing | Downloaded with some pages missing. **Retry** downloads it again. |
| Download failed | The last download failed. **Retry** downloads it again. |

A chapter you can read online says **reads online** in place of **not
downloaded**, and a read chapter that is not on disk says **Read · not on
this device**.

Chips above the list filter it by Downloaded, Partial, Not downloaded and
Unread, and the list can be sorted newest or oldest first.

Right-click a chapter, or press the Menu key or Shift+F10 on it, for **Mark
as read** or **Mark as unread**, and **Mark previous as read** when an
earlier chapter is unread. Each comes with **Undo**. The same menu has
**Read** or **Read online**, **Download**, **Retry download** and **Send to
Kindle again** where they apply. **Mark all read** above the list marks
every listed chapter read.

### Partial chapters

Sometimes a source fails to deliver a few pages of a chapter. By default
MeManga discards such a chapter. To keep it instead:

1. Open **Settings → Advanced → Downloads**.
2. Turn on **Allow partial chapters**.
3. Set **Max pages allowed to fail**, as a percentage of the chapter's pages.

A chapter that is missing more pages than this limit is still refused. A
chapter that was kept shows as partial in the list, with the number of
missing pages, and can be retried.

### Suspicious batches

A source sometimes reports chapters that do not exist, for example a sudden
jump of dozens of chapters. MeManga compares each batch of new chapters with
the series' usual pace. When a batch looks wrong:

- If the series has a backup source and it lists at least half of those
  chapters, the batch is accepted.
- Otherwise the batch is held back and a warning appears in
  **Notifications**. Chapters that were already known stay downloadable.

The desktop app has no button to accept a held batch. To accept it, use the
command line:

```sh
memanga check --force-suspicious
```

## Downloads

**Downloads** shows the chapters being downloaded, the ones waiting under
**Up next**, and below them **History**: saved and failed chapters, newest
first, with **Show** set to All or Failed.

- **Pause all** stops new downloads from starting. Downloads already running
  finish. While downloads are paused or stopped, it says **Resume all**.
- **Cancel all** cancels the queue. When only failed rows are left, **Clear
  failed** removes those rows; **Dismiss** removes one. The chapters stay
  recorded as failed.
- **Retry N failed** appears in **History** while chapters of your library
  are recorded as failed. It uses the main source when it lists the chapter,
  or a backup source with no waiting days when only a backup lists it.
  Failed chapters that no source lists keep their records, and MeManga says
  how many. Partial chapters are not included: use **Retry** on their row
  in the chapter list.
- **Open folder** opens your download folder.

When a site asks MeManga to wait, a notification says so, and a line
**SITE asked to wait · N chapters continue by themselves** appears, while
chapters from other sources go on. They are not recorded as failed. If the
site keeps asking, or asks for a long wait, the line says **Stopped · SITE
kept asking to wait · N waiting** instead. Press **Resume** on that line,
**Resume all**, or **Download all** again, once the wait is over.
**Resume all** never cuts short a wait the site asked for.

Closing MeManga while chapters are downloading or waiting asks first.
**Keep downloading** is the default. **Stop and close** drops the waiting
list: it is not kept for the next start, so use **Download all** again
later. Chapters already saved stay saved, and a chapter being saved is
finished and recorded first. A download that is still fetching pages stops
at once. If MeManga is also looking up chapters, closing can take a while,
because that cannot be interrupted.

## Notifications

**Notifications** keeps a history of what MeManga did: new chapters found,
finished downloads, chapters sent to Kindle, warnings and errors. Entries are
grouped by day and can be filtered by New chapters, Downloads and System.

Opening **Notifications** clears the unread count; the entries that were
unread stay marked while you are on the page, and **Mark all read** drops
that mark. **Clear all** deletes the history after asking.

## Settings

Themes, the download folder, file names, backups and more are described on
the [settings](./settings) page.

## Removing a series and failed sends {#what-is-different-in-the-development-version}

- **Remove** on a series' page keeps your read progress and download history
  unless you choose **Also delete progress and history**. Downloaded files
  stay in your download folder unless you choose **Also delete N downloaded
  chapters from this device**, which moves the series' folder to the
  system's trash.
- A chapter whose email to your Kindle failed says **Not sent to Kindle** on
  its row and can be sent again from there. See
  [Send chapters to a Kindle](../guide/kindle#when-a-chapter-does-not-arrive).
- Search can show why a source failed, with **Failure details**.
