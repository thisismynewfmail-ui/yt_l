# Media Downloader

Keeps local archives of playlists, channels and videos. It runs [yt-dlp](https://github.com/yt-dlp/yt-dlp) for you, one list after
the other, remembers what is already downloaded and keeps checking for new videos. The interface is modelled on the
inventory and heads-up display of *System Shock 2* and runs in your browser.

![The queue with a download in progress and its files](docs/queue.webp)

## Start

You need Python 3.10 or newer.

```bash
pip install -r requirements.txt
```

```bash
python app.py
```

Then open <http://localhost:8080>. On the first start the app fetches the programs it needs (yt-dlp, deno and ffmpeg,
about 260 MB on Windows) into `bin/`; downloads begin as soon as they are there. On Linux and macOS some of them have to
come from your package manager, and the ENGINE page says which.

## Lists

**ADD LIST** (or `N`) takes the address of a playlist, a channel or a single video. SCAN shows what is behind the address
before you add it. The window has everything a list can be told: name, download folder, download settings, subfolder,
archive, retries, automatic checks, and whether to start it first or add it skipped.

![Adding a list](docs/add-list.webp)

Every list has a cell in the queue. It shows how many of its videos are downloaded, when something was last downloaded,
when it was last checked, and what is new, missing, failed or no longer available, how much space it takes and where the
files are. The list being downloaded glows, with a beam running around it and the current step, progress, speed and
remaining time inside.

| In the cell | |
| --- | --- |
| **SKIP** | The list is passed over until you switch it back on. A running list stops at once. |
| **Download settings** | The yt-dlp arguments of this list, filled in with the defaults. APPLY gives the list its own, DEFAULTS makes it follow the general ones again. |
| **RUN NOW** | Goes first. The list that was running continues afterwards. |
| **PAUSE / CHECK** | Stop a list, or look for new videos right away and try everything that is missing again. |
| **FILES** | Every video with its state, size and errors. |
| **CONFIG** | Address, name, folder, subfolder, archive, retries, automatic checks, and the exact command that is run. |
| The number | Click it to show the list in the inventory, drag it to change the order. |

When everything is finished, the app looks for new videos every five minutes; the interval is on the SETTINGS page. Such a
check only reads the list. Videos that are gone, keep failing or are left out by the download settings are asked for again
once a day, or right away when you press CHECK, change the download settings or update yt-dlp.

Removing a list never deletes files. Add it again later and the videos already in its folder are recognised.

## Download settings

Lists use these arguments unless they have their own. Change them for all lists on the SETTINGS page.

```
--sleep-interval 240 --max-sleep-interval 620 -f bestvideo[height<=720][ext=mp4][vcodec^=avc]+bestaudio[ext=m4a]/bestvideo[height<=720]+bestaudio
```

yt-dlp pauses before every *file*. This format fetches video and audio separately, so expect two pauses per video. Any
yt-dlp option can be used, except the few that can't work here (such as those that only print information). Mistakes are
pointed out when you press APPLY.

Playlists and channels get a folder of their own inside the download folder; single videos go straight into it. The file
`.archive.txt` there lists what has been downloaded, so files you move or delete are not fetched again.

## Timeouts

When a site says "too many requests" or stops answering, the app stops at once and waits. The time is the **Timeout wait** on
the SETTINGS page, in seconds (300 unless you change it; APPLY also changes a pause that has already begun). Then it goes on
with **the same video**, and if the site still refuses, it waits again, as often as it takes. Nothing is skipped: the next
video only gets its turn once this one is done, a file that was half finished is continued, and no other list starts in the
meantime. The cell shows which video is up next and the time left; RUN NOW goes on right away. If a site wants you to prove
that you are not a bot and no proxy gets past that, the app waits in the same way.

*Retries after an error* in a list's CONFIG is for other errors, such as a video that is broken.

## Cookies

For videos that need you to be signed in, export your cookies as a `cookies.txt` file (Netscape format), enter its location
on the SETTINGS page and press **APPLY**. The file is checked and from then on passed to yt-dlp as `--cookies <file>`. A name
without a folder, such as `2026-cook-wwwyoutubecom_cookies.txt`, is looked up in the app's own folder. CLEAR stops using it.

Whoever has this file can use your account, so git ignores `*cookies*.txt` here.

## Engine

Sites change often. If downloads start failing, press **UPDATE** on the ENGINE page (or `U`). It checks yt-dlp, aria2c, wget2,
deno and ffmpeg, downloads newer versions from their official GitHub releases, verifies their checksums and only replaces a
program once the new one is known to run. Downloads in progress are not interrupted.

```
[media-downloader] Checking installed version of deno
[media-downloader] Found version: 2.9.9
[media-downloader] Newest Version Is 2.9.10, Updating
[media-downloader] Start Downloading deno ... ...
```

## Proxies

On **AUTO** the app connects directly. When a site blocks it, it switches to a proxy for a while: one from your own list, or
a public one if you have none. "Too many requests" and timeouts are waited out instead, unless you have a list of your own.
Public proxies are run by strangers, so they are not used while cookies are applied unless you allow it. **OFF** never uses a
proxy, **ALWAYS** always does.

## Good to know

- Only this computer can open the app. yt-dlp options can run programs, so think twice before changing `HOST`.
- Keys: `N` add, `1`-`5` pages, `H` hold the queue, `C` check all, `U` update, `M` map, `/` find, `[` `]` inventory pages,
  `?` help, `Esc` close.
- Lists, settings and the log are kept in `data/app.db`.
- Environment variables: `PORT` (8080), `HOST` (this computer only; 0.0.0.0 opens the app to your network),
  `MDL_ALLOWED_HOSTS` (extra host names, comma separated), `MDL_BIN_DIR` (where the programs are), `YTDLP_DB_PATH` (the
  database). In PowerShell, `$env:PORT = 8081` before `python app.py` changes the port.

## For developers

| | |
| --- | --- |
| `app.py`, `config.py` | Start, settings and their validation, paths |
| `core/` | Queue (`download_manager`), one pass over a list (`download_worker`), yt-dlp commands and output, engine updates, proxies |
| `api/` | JSON API and the live event stream |
| `models/db.py` | SQLite storage |
| `static/` | The interface: plain HTML, CSS and JavaScript modules, no build step |

```bash
python -m unittest
```

The tests use a stand-in for yt-dlp and no network. With `pip install yt-dlp` they also run the real one against a local server.

The fonts in `static/fonts/` are under the SIL Open Font License (see `LICENSES.txt` there). *System Shock 2* belongs to its
owners; no material from the game is included.
