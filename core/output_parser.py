"""Turns yt-dlp's console output into events.

The worker asks yt-dlp to print machine-readable lines (see ``INSTRUMENTATION``)
next to its normal output; both are recognised here.
"""

import json
import re

_FIELDS_BEFORE = 'id,title,playlist_title,playlist_index,n_entries,duration,extractor_key,webpage_url'
_FIELDS_SAVED = 'id,title,filepath,duration,extractor_key,webpage_url'

# Appended after the user's arguments so the app can always follow along.
INSTRUMENTATION = [
    '--no-quiet', '--progress', '--newline', '--color', 'never', '--encoding', 'utf-8',
    '--progress-template',
    'download:[MDL:P]%(progress.{status,downloaded_bytes,total_bytes,total_bytes_estimate,speed,eta})j'
    ' %(info.{id,title,vcodec,acodec})j',
    '--print', f'before_dl:[MDL:B]%(.{{{_FIELDS_BEFORE}}})j',
    '--print', f'after_move:[MDL:D]%(.{{{_FIELDS_SAVED}}})j',
]

_ANSI = re.compile(r'\x1b\[[0-9;]*[A-Za-z]')
_SLEEP = re.compile(r'^\[[^\]]+\] Sleeping ([\d.]+) seconds')
_OPENING = re.compile(r'^\[[^\]]+\] Extracting URL: (\S+)$')
_ITEM = re.compile(r'^\[download\] Downloading item (\d+) of (\d+)')
_DESTINATION = '[download] Destination: '
_LIST_END = '[download] Finished downloading playlist: '
_ARCHIVED = re.compile(r'^\[download\] (?:(\S+): )?.*has already been recorded in the archive')
_ON_DISK = re.compile(r'^\[download\] .*has already been downloaded$')
_ERROR = re.compile(r'^(?:ERROR: |(?:\S*yt[-_]dlp\S*|__main__\.py): error: )(.*)')
_ERROR_VIDEO = re.compile(r'^\[[^\]]+\] ([^\s:]+): ')
_PROCESS = re.compile(r'^\[(Merger|ExtractAudio|VideoConvertor|VideoRemuxer|Metadata|EmbedSubtitle|'
                      r'EmbedThumbnail|ThumbnailsConvertor|SponsorBlock|ModifyChapters|SplitChapters|'
                      r'Fixup\w*|MoveFiles|Exec)\]')

_decoder = json.JSONDecoder()


def strip_ansi(text):
    return _ANSI.sub('', text)


def parse_line(line):
    """Return ``(event, data)`` for one line of output.

    Events: opening, item, before, sleep, progress, processing, saved, archived,
    on_disk, destination, list_end, error, warning, text.
    """
    if line.startswith('[MDL:'):
        tag, payload = line[5], line[7:]
        try:
            data, end = _decoder.raw_decode(payload)
            if tag == 'P':
                info, _ = _decoder.raw_decode(payload, end + 1)
                return 'progress', {**data, 'info': info}
            return ('before' if tag == 'B' else 'saved'), data
        except (ValueError, IndexError):
            return 'text', line
    if m := _SLEEP.match(line):
        return 'sleep', float(m[1])
    if m := _OPENING.match(line):
        return 'opening', m[1]
    if m := _ITEM.match(line):
        return 'item', (int(m[1]), int(m[2]))
    if m := _ARCHIVED.match(line):
        return 'archived', m[1]
    if _ON_DISK.match(line):
        return 'on_disk', None
    if line.startswith(_DESTINATION):
        return 'destination', line[len(_DESTINATION):]
    if line.startswith(_LIST_END):
        return 'list_end', line
    if m := _ERROR.match(line):
        video = _ERROR_VIDEO.match(m[1])
        return 'error', {'message': m[1], 'video_id': video[1] if video else None}
    if line.startswith('WARNING: '):
        return 'warning', line[9:]
    if m := _PROCESS.match(line):
        return 'processing', m[1]
    return 'text', line
