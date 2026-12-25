"""Interprets the JSON yt-dlp prints for a flat (listing only) scan."""

import re

from core import local_library

_CHANNEL_URL = re.compile(r'youtube\.com/(?:@|channel/|c/|user/)', re.I)
# What YouTube calls entries whose video is gone.
_GONE_TITLES = ('[private video]', '[deleted video]')
# What a list can say about a video that can't be had, or not in full. Once it says
# something else, the video is worth another try.
_OBSTACLES = ('gone', 'is_upcoming', 'is_live', 'private', 'needs_auth', 'subscriber_only', 'premium_only')


class Scan:
    """What a list contains right now."""

    def __init__(self, title, kind, entries, sublists=()):
        self.title = title
        self.kind = kind            # playlist | channel | video
        self.entries = entries      # dicts ready for db.sync_videos
        self.sublists = list(sublists)  # addresses of nested lists still to be scanned


def parse(info, folder=None):
    """Build a Scan from yt-dlp's ``-J`` output."""
    if info.get('_type') not in ('playlist', 'multi_video'):
        return Scan(info.get('title'), 'video', [_entry(info, 1, None)])

    title = info.get('title') or info.get('id')
    entries, sublists, nested = [], [], False

    def walk(playlist, folder):
        nonlocal nested
        for item in playlist.get('entries') or []:
            if not item:
                continue
            if item.get('entries') is not None:
                # A channel lists its Videos / Shorts / Live tabs as nested playlists.
                nested = True
                walk(item, item.get('title') or folder)
            elif item.get('_type') in ('url', 'url_transparent') and item.get('ie_key') == 'YoutubeTab':
                nested = True
                sublists.append(item.get('url'))
            else:
                entries.append(_entry(item, len(entries) + 1, folder))

    walk(info, folder or title)
    is_channel = nested or bool(_CHANNEL_URL.search(info.get('webpage_url') or ''))
    return Scan(title, 'channel' if is_channel else 'playlist', entries, [u for u in sublists if u])


def merge(scan, sub_scans):
    """Add the videos of scanned sub-lists to their parent."""
    for sub in sub_scans:
        for entry in sub.entries:
            scan.entries.append({**entry, 'position': len(scan.entries) + 1,
                                 'folder': entry['folder'] or sub.title})
    scan.sublists = []
    return scan


def _entry(item, position, folder):
    title = item.get('title')
    gone = (title or '').lower() in _GONE_TITLES
    states = ['gone' if gone else None, item.get('live_status'), item.get('availability')]
    return {
        'position': position,
        'video_key': str(item.get('id') or item.get('url') or title or f'#{position}'),
        'extractor': item.get('extractor_key') or item.get('ie_key'),
        'title': title,
        'url': item.get('webpage_url') or item.get('url'),
        'duration': item.get('duration'),
        'folder': folder,
        'status': 'unavailable' if gone else 'pending',
        'listed_as': next((s for s in states if s in _OBSTACLES), None),
    }


# ---- what is already downloaded -------------------------------------------

def archive_id(video):
    """The line yt-dlp writes to its archive for a video, or None if unknown."""
    if not video.get('extractor') or video['video_key'].startswith('#'):
        return None
    return f"{video['extractor'].lower()} {video['video_key']}"


def read_archive(path):
    try:
        with open(path, encoding='utf-8') as f:
            return {line.strip() for line in f if line.strip()}
    except (OSError, UnicodeDecodeError):
        return set()


def append_archive(path, ids):
    with open(path, 'a', encoding='utf-8') as f:
        f.writelines(f'{line}\n' for line in ids)


def find_existing(videos, archived_ids, folder_of):
    """Work out which videos are already downloaded.

    A video counts as downloaded if yt-dlp's archive lists its ID, or if a media
    file with its title is in the folder it would be saved to. ``folder_of(video)``
    names that folder, or returns None when it can't be known.

    Yields ``(video, path or None, by_title)``.
    """
    scanned = {}
    for video in videos:
        folder = folder_of(video)
        if folder is not None and folder not in scanned:
            scanned[folder] = local_library.scan_titles(folder)
        path = local_library.find_file(video.get('title'), scanned.get(folder) or {}, video['video_key'])
        if archive_id(video) in archived_ids:
            yield video, path, False
        elif path:
            yield video, path, True
