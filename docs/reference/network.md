# Network connections

The connections MeManga makes, when it makes them, what they carry, and
how to turn off the ones that are optional. Your library, history,
settings and logs are kept in the [config folder](./state#files-in-the-config-folder);
the email password is kept as described under
[where the password is stored](../guide/kindle#where-the-password-is-stored).

In the desktop app, the settings named in bold below are in **Settings →
Advanced → Checking** unless the section names another place. Each is also
a key of the [settings reference](./config).

## Sources and their image servers

**When:** whenever you search, add a series, check for new chapters,
download, read a chapter online or read ahead in the reader, in the desktop
app and on the command line, including scheduled checks.

**What:** requests for the pages, chapter lists and images of the series,
sent to the sources you use and to the servers their images and covers come
from. Sources that need a browser load their pages in the browser
components.

**Control:**
- Search asks only the sources switched on in **Sources**; see the
  [list of sources](./sources).
- Checks and downloads use the sources of each series in your library,
  including [backup sources](../guide/backup-sources).
- Reading online: **Read online without downloading** in **Settings →
  Reader** (`reader.read_online`), on by default. While it is off, a
  chapter that is not downloaded is not opened from its source.

### MangaDex image reports

**When:** while chapter images are downloaded from MangaDex, including
chapters the reader downloads ahead of time, for images that come from a
MangaDex@Home server rather than from mangadex.org. Each attempt to fetch
an image is reported, so an image that is tried again is reported again.

**What:** a short report to `api.mangadex.network` with the image address,
whether it loaded, whether it was cached, its size and how long it took.
The MangaDex API asks clients to send these reports. MeManga's requests to
MangaDex name MeManga and its version in their User-Agent.

**Control:** none of its own. It happens only while chapter images are
downloaded from MangaDex.

## Source health

**When:** in the desktop app, only when you choose **Recheck all** on the
**Sources** page, or **Recheck** in the **More actions** menu of a source
there.

**What:** a `HEAD` request to the home page of each source your library
uses, or of the one source, following any redirects. MeManga keeps whether
it worked (any answer below HTTP 500 counts), when, how long it took and,
when it failed, the error text.

**Control:** nothing is sent unless you choose one of these.

## Scraper updates

**When:** only when you choose **Check for updates** under **Scraper
updates**, on the **Sources** page or in **Settings → Advanced →
Scrapers**.

**What:** one request to `api.github.com` for the latest MeManga release.
It names the client as MeManga and sends no account, library or settings
details. **Update now** opens that release's page in your browser.

**Control:** there is no automatic check; nothing is sent unless you choose
**Check for updates**.

## MangaDex cover search

**When:** in the desktop app, for a series without a cover, or whose cover
no longer loads. This runs when a series is added, when you change the
title or address of a series without a cover, about 5 seconds after the
app starts, and when the app is back online. At start and when back
online, series whose lookup found nothing before are skipped.

**What:** the title of the series, sent to the MangaDex API
(`api.mangadex.org`), and then the cover image from `uploads.mangadex.org`
when a matching title is found.

**Control:** **Find missing covers on MangaDex**
(`gui.mangadex_cover_fallback`), on by default. While it is off, or while
MangaDex is switched off in **Sources**, MeManga makes no new cover lookups
on MangaDex. This setting does not change search: a search still asks
MangaDex while it is switched on in **Sources**. Covers it found there
earlier are still loaded from their saved address, and series that use
MangaDex as a source still download from it.

## Chapter counts in search results

**When:** after a search, once for each result.

**What:** the chapter list of the result from its source: at least one
request, more for long lists, and failed requests are tried again.

**Control:**
- Desktop app: **Show chapter counts in search results**
  (`gui.search_chapter_counts`), on by default.
- Command line: `memanga search --no-chips` skips the counts.

## Connection check

**When:** while the desktop app runs: every 30 seconds while it is online,
and every 5 seconds while it is offline.

**What:** it opens a TCP connection and closes it again. Opening it sends
the usual connection handshake; no request or other data follows. The hosts
are tried in this order, with 3 seconds each:

| Host | Port |
|---|---|
| `1.1.1.1` | 53 |
| `cloudflare.com` | 443 |
| `github.com` | 443 |

The first host that answers ends the check: a connection that opens, or
one that is refused or blocked by a local rule, counts as online. Only when
every host times out, cannot be reached or cannot be looked up does the app
count as offline. Looking up the two host names uses your system's usual
name resolution. While the app is offline it pauses searches, checks and
downloads.

**Control:**
- **Check the internet connection** (`gui.network_check`), on by default.
  When it is off, no check is made and the app treats itself as online.
- `gui.network_check_hosts` replaces the hosts above with your own list of
  `host:port` entries. When none of them is valid, no check is made.

## Automatic checks

**When:** while the desktop app runs: about 3 seconds after it starts and
soon after it is back online, if the last check is older than
`gui.auto_check_interval` (3600 seconds by default), and again each time
that interval has passed.

**What:** a check for new chapters, as described under
[Sources and their image servers](#sources-and-their-image-servers).

**Control:** `gui.auto_check`, on by default:

```sh
memanga config set gui.auto_check false
```

## Browser components

**When:**
- when you agree to the download the desktop app offers at its first start;
- when you choose **Install browser components** in **Settings → Advanced**;
- when `memanga setup` asks on a terminal and you agree, or when you run
  `memanga setup --install-browsers`, which downloads them without asking.
  Without a terminal and without that option, `memanga setup` downloads
  nothing.

**What:** Firefox and Chromium builds for Playwright, downloaded from
Playwright's servers.

**Control:** you choose when to download them. See
[Browser components](../guide/troubleshooting#browser-components).

## Trackers

Only when you have connected AniList or MyAnimeList. See
[Sync with AniList or MyAnimeList](../guide/trackers).

**When and what:**
- **Connecting:** your browser opens the tracker's sign-in page
  (`anilist.co` or `myanimelist.net`). For MyAnimeList, MeManga listens on
  its redirect address on this computer only, `localhost:38917` by default,
  until the sign-in ends, and then gets the sign-in from `myanimelist.net`.
  MeManga then reads your account name from `graphql.anilist.co` or
  `api.myanimelist.net`. It renews a MyAnimeList sign-in at
  `myanimelist.net` by itself.
- **Link on a series' page:** while the tracker is connected, MeManga
  searches it for the series' title, also right after you unlink a series
  there. The title, shortened to 200
  characters for AniList and 64 for MyAnimeList, is sent with your sign-in
  to `graphql.anilist.co` or `api.myanimelist.net`. Adult entries are not
  left out; MyAnimeList is asked for them with `nsfw=true`. A title shorter
  than 3 characters is not sent to MyAnimeList. The covers of the entries
  found are loaded from the addresses the tracker gives.
- **Import, Sync now and `memanga tracker sync`:** your lists, or the
  entries of linked series, are read from `graphql.anilist.co` or
  `api.myanimelist.net`. A sync then sends the chapter numbers and statuses
  you confirmed.
- **Automatic updates:** a chapter you mark as read in the reader or with
  `memanga read` makes a waiting update for the trackers the series is linked
  to. While automatic sending is on, waiting updates are sent right then,
  and also when the desktop app starts, on its retry timer, after a library
  check, after connecting in the desktop app, when the app is back online,
  when you turn automatic sending on in Settings, and after a `memanga check`
  that is not a dry run. Imported progress alone starts no automatic send. An update sends
  your highest chapter read for the series, which can include imported
  progress. Updates may appear in your public activity there.
- **Covers of imported series:** the desktop app loads the cover from the
  address the tracker gave, when it has no saved copy. With EPUB output, a
  download also fetches it for the book cover, in the app and on the command
  line.
- **Open on AniList** or **Open on MyAnimeList**, under **Manage** on a
  series' page, opens the tracker's page in your browser.

**Link by id or address instead**, `memanga tracker link`,
`memanga tracker unlink`, `memanga tracker status` and `memanga doctor` make
no tracker request. Unlink in the app makes none while the tracker is not
connected.

**Control:** **Send finished chapters to connected trackers** in
**Settings → Trackers** (`trackers.auto_sync`), on by default. While it is
off, updates wait until you sync. Disconnecting a tracker stops its sign-in
and its list and update requests. Covers of imported series can still load
from their saved addresses.

## Email to a Kindle

**When and what:**
- **Sending a chapter:** when email delivery is set up, after a chapter is
  downloaded and when a chapter is sent again. MeManga signs in to the mail
  server you entered and sends the chapter file to your Kindle address.
- **Check login** in **Settings → Kindle & email**: signs in to the mail
  server and sends nothing.
- **Send test PDF** in **Settings → Kindle & email**: signs in and sends a
  small test document to your Kindle address.
- `memanga doctor --smtp`: signs in to the mail server and sends nothing,
  when a sender address and password are set.

**Control:** the delivery mode and the per-series Kindle switch. See
[Send chapters to a Kindle](../guide/kindle).
