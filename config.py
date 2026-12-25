"""Application settings: defaults, validation, and where files are written."""

import hashlib
import os
import re

from core import local_library
from core.proxy_manager import split_proxies
from core.ytdlp_args import ArgumentError, check_args, has_option, normalize_args, split_args
from models import db

APP_NAME = 'Media Downloader'
APP_VERSION = '3.1.0'
BASE_DIR = os.path.dirname(os.path.abspath(__file__))

DEFAULT_ARGS = (
    '--sleep-interval 240 --max-sleep-interval 620 '
    '-f bestvideo[height<=720][ext=mp4][vcodec^=avc]+bestaudio[ext=m4a]/bestvideo[height<=720]+bestaudio'
)

DEFAULTS = {
    # Arguments every list uses unless it has its own.
    'default_args': DEFAULT_ARGS,
    # Netscape cookies.txt, passed to yt-dlp as --cookies. Blank = no cookies.
    'cookies_file': '',
    'output_dir': os.path.join(BASE_DIR, 'downloads'),
    'filename_template': '%(title)s.%(ext)s',
    'archive_enabled': 'true',
    'max_concurrent': '1',
    # When a site refuses to answer ("too many requests", a timeout), wait this many
    # seconds and go on with the same video, as often as it takes.
    'timeout_wait': '300',
    # Once every list is finished, go over them all again after this many seconds.
    'auto_recheck': 'true',
    'restart_delay': '300',
    # Set by the "hold" switch: nothing starts while it is on.
    'queue_held': 'false',
    'scheduled_restart_enabled': 'false',
    'scheduled_restart_hour': '3',
    'scheduled_restart_minute': '0',
    'engine_auto_install': 'true',
    'engine_update_on_start': 'false',
    # Proxy system. mode: off | auto | always.
    # 'auto' downloads directly, engages a proxy when a rate limit, bot-check or
    # connection failure is hit, and switches off again after proxy_active_seconds.
    'proxy_mode': 'auto',
    'proxy_active_seconds': '600',
    # Optional explicit list (newline/comma separated, scheme://[user:pass@]host:port).
    # Blank = source a pool of public proxies.
    'proxy_list': '',
    # Signing in through strangers' proxies can get an account locked, so public
    # proxies are not used while cookies are applied unless this is turned on.
    'proxy_with_cookies': 'false',
}

# What shapes a list's run: its own settings, and the general ones.
RUN_SETTINGS = ('args', 'download_dir', 'subfolder', 'archive')
GLOBAL_RUN_SETTINGS = ('cookies_file', 'output_dir', 'filename_template', 'archive_enabled')

_BOOLEANS = ('archive_enabled', 'auto_recheck', 'queue_held', 'scheduled_restart_enabled',
             'engine_auto_install', 'engine_update_on_start', 'proxy_with_cookies')
_NUMBERS = {  # key: (label, minimum, maximum)
    'max_concurrent': ('Simultaneous lists', 1, 10),
    'timeout_wait': ('Timeout wait', 1, 86400),
    'restart_delay': ('Re-check interval', 60, 604800),
    'scheduled_restart_hour': ('Hour', 0, 23),
    'scheduled_restart_minute': ('Minute', 0, 59),
    'proxy_active_seconds': ('Proxy switch-off time', 1, 86400),
}


class SettingError(ValueError):
    """A setting was rejected; ``field`` names it, the message is for the user."""

    def __init__(self, field, message):
        super().__init__(message)
        self.field = field


def is_true(value):
    return str(value).lower() == 'true'


def load_config():
    config = dict(DEFAULTS)
    config.update({k: v for k, v in db.get_all_config().items() if k in DEFAULTS})
    if os.name != 'nt' and re.match(r'^[A-Za-z]:[\\/]', config['output_dir']):
        # Settings saved on Windows, now running elsewhere.
        config['output_dir'] = DEFAULTS['output_dir']
    return config


def save_config(values):
    """Validate everything first, then store; returns the cleaned values."""
    clean = {key: _clean_setting(key, value) for key, value in values.items()}
    for key, value in clean.items():
        db.set_config(key, value)
    return clean


def _clean_setting(key, value):
    if key not in DEFAULTS:
        raise SettingError(key, f'Unknown setting: {key}')
    if key in _BOOLEANS:
        return 'true' if is_true(value) else 'false'
    text = str(value if value is not None else '').strip()
    if key in _NUMBERS:
        label, low, high = _NUMBERS[key]
        if not re.fullmatch(r'\d+', text) or not low <= int(text) <= high:
            raise SettingError(key, f'{label} must be a whole number from {low} to {high}.')
        return str(int(text))
    if key == 'default_args':
        text = normalize_args(text)
        try:
            check_args(text)
        except ArgumentError as e:
            raise SettingError(key, str(e)) from None
        return text
    if key == 'output_dir':
        return clean_directory(text or DEFAULTS['output_dir'], key)
    if key == 'cookies_file':
        return check_cookies_file(text)['path'] if text else ''
    if key == 'filename_template':
        text = text or DEFAULTS['filename_template']
        if '%(ext)s' not in text:
            raise SettingError(key, 'The file name must contain %(ext)s.')
        if '%(title' not in text and '%(id' not in text:
            raise SettingError(key, 'The file name must contain %(title)s or %(id)s, '
                                    'or every video would overwrite the last.')
        return text
    if key == 'proxy_list':
        proxies, wrong = split_proxies(text)
        if wrong:
            raise SettingError(key, f'"{wrong[0]}" is not a proxy address. Write scheme://host:port, '
                                    'for example socks5://127.0.0.1:1080 or http://user:password@host:8080.')
        return '\n'.join(proxies)
    if key == 'proxy_mode' and text not in ('off', 'auto', 'always'):
        raise SettingError(key, 'Proxy mode must be off, auto or always.')
    return text


# ---- paths --------------------------------------------------------------

def resolve_path(path):
    """Absolute form of a path typed by the user; relative ones start at the app folder."""
    path = os.path.expandvars(os.path.expanduser(str(path).strip().strip('"')))
    if re.fullmatch(r'[A-Za-z]:', path):
        path += os.sep  # Windows would take "D:" for the folder it was last in on that drive
    return os.path.normpath(os.path.join(BASE_DIR, path))


def clean_directory(path, field='download_dir'):
    """Validate a download folder (it is created on first use if missing)."""
    full = resolve_path(path)
    if os.path.exists(full) and not os.path.isdir(full):
        raise SettingError(field, f'{full} is a file, not a folder.')
    probe = full
    while not os.path.isdir(probe):
        parent = os.path.dirname(probe)
        if parent == probe:
            raise SettingError(field, f'{full} is on a drive that does not exist.')
        probe = parent
    if not os.access(probe, os.W_OK):
        raise SettingError(field, f'No permission to write in {probe}.')
    return full


def check_cookies_file(path):
    """Validate a cookies.txt; returns its path and how many cookies it holds.

    Applies yt-dlp's own rules, so a file it would refuse is caught when it is
    entered rather than when every download fails.
    """
    field = 'cookies_file'
    full = resolve_path(path)
    if os.path.isdir(full):
        raise SettingError(field, f'{full} is a folder. Enter the cookies .txt file inside it.')
    if not os.path.isfile(full):
        raise SettingError(field, f'File not found: {full}')
    try:
        with open(full, encoding='utf-8') as f:
            lines = f.read().splitlines()
    except (OSError, UnicodeDecodeError) as e:
        raise SettingError(field, f'Could not read {full}: {e}') from None
    if lines and lines[0].startswith('\ufeff'):
        raise SettingError(field, 'yt-dlp can\'t read this file because it starts with a byte order mark. '
                                  'Save it again with the encoding "UTF-8", not "UTF-8 with BOM".')
    if lines and lines[0].lstrip()[:1] in ('[', '{'):
        raise SettingError(field, 'This is a JSON export. yt-dlp needs the Netscape cookies.txt format.')
    if not lines or not re.match(r'#( Netscape)? HTTP Cookie File', lines[0]):
        raise SettingError(field, 'Not a cookies.txt file: the first line must be '
                                  '"# Netscape HTTP Cookie File".')
    count = youtube = 0
    for line in lines:
        line = line.removeprefix('#HttpOnly_')
        if line.startswith('#') or len(line.split('\t')) != 7:
            continue
        count += 1
        youtube += 'youtube.com' in line.split('\t')[0]
    if not count:
        raise SettingError(field, 'This cookies.txt file contains no cookies.')
    return {'path': full, 'count': count, 'youtube': youtube}


def cookies_status(cfg):
    """State of the applied cookies file, for the UI and the command builder."""
    path = cfg.get('cookies_file') or ''
    if not path:
        return {'state': 'off', 'path': ''}
    try:
        return {'state': 'loaded', **check_cookies_file(path)}
    except SettingError as e:
        return {'state': 'error', 'path': path, 'error': str(e)}


# ---- per-list settings ----------------------------------------------------

def effective_args(entry, cfg):
    """The argument text a list runs with: its own, or the default."""
    own = entry.get('args')
    return own if own is not None else cfg.get('default_args', DEFAULT_ARGS)


def args_to_store(text, cfg):
    """What to save for a list's arguments. Text equal to the default is stored
    as None so the list keeps following later changes to the default."""
    text = normalize_args(text)
    if split_args(text) == split_args(cfg.get('default_args', DEFAULT_ARGS)):
        return None
    return text


def run_fingerprint(entry, cfg):
    """A text that is different whenever a list would be run in a different way."""
    own = {**entry, 'args': effective_args(entry, cfg)}
    return _digest([own[k] for k in ('url', *RUN_SETTINGS)] + [cfg.get(k) for k in GLOBAL_RUN_SETTINGS])


def surroundings_fingerprint(engine, cfg):
    """The same for everything else that can make a difference to the site or for yt-dlp."""
    return _digest([engine.installed, cfg.get('proxy_mode'), cfg.get('proxy_list')])


def _digest(values):
    return hashlib.sha256(repr(values).encode()).hexdigest()


def max_retries(entry):
    """How often something that fails is tried again soon."""
    limit = entry.get('max_retries')
    return 3 if limit is None else limit


def archive_enabled(entry, cfg):
    mode = entry.get('archive') or 'default'
    return is_true(cfg.get('archive_enabled', 'true')) if mode == 'default' else mode == 'on'


def base_dir(entry, cfg):
    return entry.get('download_dir') or cfg.get('output_dir') or DEFAULTS['output_dir']


def uses_playlist_subfolder(entry):
    """Whether this list's videos go into a folder named after the playlist.

    On 'auto', multi-video lists get their own folder while single videos land
    directly in the download folder. One helper, so the path yt-dlp writes to and
    the path scanned for existing videos can never disagree.
    """
    mode = entry.get('subfolder') or 'auto'
    if mode != 'auto':
        return mode == 'always'
    if entry.get('kind'):  # known once the list has been scanned
        return entry['kind'] != 'video'
    return (entry.get('total_videos') or 0) > 1 or (entry.get('url') or '').endswith('/')


def output_template(entry, cfg):
    """The -o template for a list."""
    parts = [base_dir(entry, cfg).replace('%', '%%')]
    if uses_playlist_subfolder(entry):
        # Single videos forced into a folder have no playlist to name it after.
        parts.append('%(playlist_title,title)s')
    parts.append(cfg.get('filename_template') or DEFAULTS['filename_template'])
    return os.path.join(*parts)


def get_media_dir(entry, cfg, playlist_title=None):
    """Folder this list's videos are in: the one to scan for existing downloads."""
    output_dir = base_dir(entry, cfg)
    if uses_playlist_subfolder(entry):
        title = playlist_title or entry.get('title') or ''
        folder = local_library.find_folder(output_dir, title)
        if folder:
            return folder
    return output_dir


def archive_path(entry, cfg):
    return os.path.join(base_dir(entry, cfg), '.archive.txt')


def overrides_output(entry, cfg):
    """True if the list's own arguments decide where files go."""
    return has_option(split_args(effective_args(entry, cfg)), '-o', '--output', '-P', '--paths')
