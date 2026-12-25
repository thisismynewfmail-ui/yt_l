"""Title-based detection of already-downloaded videos.

When a playlist is removed from the queue its downloaded files are intentionally
kept on disk (see ``DownloadManager.remove_download``). If the same playlist
is added again we want to recognise the videos that are already present so they
are not downloaded a second time -- even when yt-dlp's ID archive
(``.archive.txt``) has been lost, disabled, or the item was re-added under a
fresh queue row with no archive history.

The only durable signal we can rely on in that case is the *title*, which yt-dlp
uses to name the file on disk. Matching is therefore done on a normalised form
of the title: the same normaliser is applied to the candidate title and to the
on-disk filename, so cosmetic differences in how yt-dlp rewrote path-unsafe
characters (e.g. ``/`` -> ``⧸``, ``:`` -> ``：``) never cause a false
"not downloaded". This module deliberately does not depend on yt-dlp internals
so the detection is self-contained and easy to test.
"""

import os
import unicodedata

# Container/media extensions a finished download can have. Sidecar files
# (``.part``/``.ytdl`` temp files, the ``.archive.txt`` log, ``.info.json``,
# thumbnails, ...) are deliberately excluded so a half-finished download or a
# metadata-only file is never mistaken for a completed video.
MEDIA_EXTS = {
    '.mp4', '.mkv', '.webm', '.m4a', '.mp3', '.opus', '.flac', '.aac', '.ogg',
    '.oga', '.wav', '.avi', '.mov', '.flv', '.ts', '.m4v', '.3gp', '.wmv',
    '.mpg', '.mpeg', '.vob', '.f4v', '.mka', '.weba',
}


def normalize_title(title):
    """Reduce a title to a comparison key.

    Lower-cases, and keeps only letters and digits of any script (with their
    accents and vowel signs), so that ``"AC/DC: Live!"`` and the files yt-dlp may
    write for it (``"AC⧸DC： Live!.mp4"``, ``"AC_DC_-_Live.mp4"``) all reduce to
    ``"ac dc live"``, while "Episode 1" and "Episode 2" stay distinct.
    """
    text = unicodedata.normalize('NFKC', str(title or '')).lower()
    return ' '.join(''.join(c if _is_kept(c) else ' ' for c in text).split())


def _is_kept(char):
    # Variation selectors only say how the symbol before them is drawn.
    return char.isalnum() or (unicodedata.category(char)[0] == 'M' and not '\ufe00' <= char <= '\ufe0f')


# How yt-dlp spells characters that can't appear in a file name.
_LOOKALIKES = {'/': '\u29f8', '\\': '\u29f9', **{c: chr(ord(c) + 0xfee0) for c in '"*:<>?|'}}


def sanitize_segment(name):
    """Name a folder the way yt-dlp does, for when it doesn't exist yet."""
    name = ''.join(_LOOKALIKES.get(c, c) for c in str(name or '') if ord(c) >= 32 and ord(c) != 127)
    return name.strip().rstrip('.') or ''


def find_folder(parent, title):
    """Path of the playlist folder for *title* inside *parent*.

    Prefers a folder that already exists under any spelling of the title that
    normalises the same way, since sanitising differs by platform and version.
    """
    exact = sanitize_segment(title)
    if not exact:
        return None
    path = os.path.join(parent, exact)
    if os.path.isdir(path):
        return path
    wanted = normalize_title(title)
    try:
        with os.scandir(parent) as entries:
            for entry in entries:
                if entry.is_dir() and wanted and normalize_title(entry.name) == wanted:
                    return entry.path
    except OSError:
        pass
    return path


def scan_titles(directory):
    """Return ``{normalised title: file path}`` for finished media files that
    live directly in *directory*.

    A missing or unreadable directory yields an empty dict, so callers can treat
    "nothing downloaded yet" uniformly. The scan is shallow on purpose: each
    playlist has its own folder, so scanning that folder avoids matching a
    same-titled video that belongs to a different playlist.
    """
    titles = {}
    if not directory or not os.path.isdir(directory):
        return titles
    try:
        names = os.listdir(directory)
    except OSError:
        return titles
    for name in names:
        root, ext = os.path.splitext(name)
        if ext.lower() not in MEDIA_EXTS:
            continue
        path = os.path.join(directory, name)
        if not os.path.isfile(path):
            continue
        key = normalize_title(root)
        if key:
            titles.setdefault(key, path)
    return titles


def find_file(title, scanned_titles, video_id=None):
    """Path of the file for *title* among the results of :func:`scan_titles`, or None.

    With a *video_id*, names made of both (a file name template such as
    ``%(title)s [%(id)s].%(ext)s``) are recognised too.
    """
    if not normalize_title(title):
        return None
    names = [title, f'{title} {video_id}', f'{video_id} {title}'] if video_id else [title]
    return next((scanned_titles[key] for key in map(normalize_title, names) if key in scanned_titles), None)
