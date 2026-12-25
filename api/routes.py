"""The JSON API behind the UI."""

import ctypes
import os
import re
import shutil
import socket
import string
import subprocess
import sys
import threading
import time
from ipaddress import ip_address
from urllib.parse import parse_qs, urlsplit

from flask import Blueprint, Response, jsonify, request

import config
from core import playlist_scan
from core.download_manager import NotFound
from core.engine_manager import EngineError
from core.ytdlp_args import ArgumentError, check_args, join_args
from core.ytdlp_job import Job, RunFailed, Stopped


class ApiError(Exception):
    """An answer other than success. ``field`` points at the offending input."""

    def __init__(self, message, status=400, field=None):
        super().__init__(message)
        self.status = status
        self.field = field


def create_api(manager, db, broadcaster):
    api = Blueprint('api', __name__)
    verified_args = set()

    # ---- safety ----------------------------------------------------------------
    @api.before_request
    def same_site_only():
        """Refuse requests other websites make through the user's browser.

        yt-dlp arguments can run programs, so only this app's own page may use the
        API: the address must be this machine's, and the request must come from it.
        """
        if not _is_own_host(request.host):
            raise ApiError('This address is not allowed. Open the app by its IP address or localhost.', 403)
        origin = request.headers.get('Origin')
        if origin and urlsplit(origin).netloc != request.host:
            raise ApiError('Requests from other websites are not allowed.', 403)
        if request.headers.get('Sec-Fetch-Site') == 'cross-site':
            raise ApiError('Requests from other websites are not allowed.', 403)

    @api.errorhandler(ApiError)
    def on_api_error(e):
        return jsonify({'error': str(e), 'field': e.field}), e.status

    @api.errorhandler(config.SettingError)
    def on_setting_error(e):
        return jsonify({'error': str(e), 'field': e.field}), 400

    @api.errorhandler(NotFound)
    def on_not_found(_):
        return jsonify({'error': 'That list no longer exists.', 'field': None}), 404

    def body():
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            raise ApiError('Expected a JSON object.')
        return data

    # ---- state -------------------------------------------------------------------
    def get_state():
        cfg = manager.config
        return {
            'downloads': manager.snapshot(), 'live': manager.live(), 'stats': manager.get_stats(),
            'engine': manager.engine.status(), 'cookies': config.cookies_status(cfg),
            'config': cfg, 'defaults': config.DEFAULTS, 'disk': _disk_usage(cfg['output_dir']),
            'now': time.time(),
        }

    api.get_state = get_state

    @api.get('/state')
    def state():
        return jsonify(get_state())

    @api.get('/stream')
    def stream():
        return Response(broadcaster.stream(get_state), mimetype='text/event-stream',
                        headers={'Cache-Control': 'no-cache', 'X-Accel-Buffering': 'no'})

    # ---- lists ---------------------------------------------------------------------
    def clean_args(text, field='args'):
        """Validate argument text, first here and then with yt-dlp itself."""
        try:
            tokens = check_args(text)
        except ArgumentError as e:
            raise ApiError(str(e), field=field) from None
        if tokens != check_args(config.DEFAULT_ARGS):
            manager.engine.wait_until_detected(30)  # right after the start it is still being looked for
            key = (manager.engine.version, tuple(tokens))
            if key not in verified_args:
                problem = manager.engine.verify_args(tokens)
                if problem:
                    raise ApiError(f'yt-dlp does not accept this: {problem}', field=field)
                if manager.engine.ready:
                    verified_args.add(key)
        return config.args_to_store(text, manager.config)

    def clean_fields(data):
        """Turn the fields of an add/edit form into database columns."""
        fields = {}
        if 'url' in data:
            fields['url'] = _clean_url(data['url'])
        if 'name' in data:
            fields['name'] = str(data['name'] or '').strip()[:200] or None
        if 'download_dir' in data:
            text = str(data['download_dir'] or '').strip()
            folder = config.clean_directory(text) if text else None
            # Matching the default means "follow the default".
            fields['download_dir'] = None if folder == config.resolve_path(manager.config['output_dir']) else folder
        for name, allowed in (('subfolder', ('auto', 'always', 'never')), ('archive', ('default', 'on', 'off'))):
            if name in data:
                if data[name] not in allowed:
                    raise ApiError(f'{name} must be one of: {", ".join(allowed)}', field=name)
                fields[name] = data[name]
        for name in ('recheck', 'skip'):
            if name in data:
                fields[name] = int(bool(data[name]))
        if 'max_retries' in data:
            try:
                fields['max_retries'] = int(data['max_retries'])
            except (TypeError, ValueError):
                fields['max_retries'] = -1
            if not 0 <= fields['max_retries'] <= 50:
                raise ApiError('Retries must be a whole number from 0 to 50.', field='max_retries')
        if 'args' in data:
            fields['args'] = clean_args(str(data['args'] or ''))
        return fields

    def refuse_duplicate(url, except_id=None):
        key = _url_key(url)
        for d in db.get_all_downloads():
            if d['id'] != except_id and _url_key(d['url']) == key:
                label = d['name'] or d['title'] or d['url']
                raise ApiError(f'This is already in the queue as "{label}".', 409, field='url')

    def one(download_id):
        item = next((d for d in manager.snapshot() if d['id'] == download_id), None)
        if item is None:
            raise NotFound(download_id)
        return item

    @api.get('/downloads')
    def list_downloads():
        return jsonify(manager.snapshot())

    @api.post('/downloads')
    def add_download():
        data = body()
        if not str(data.get('url') or '').strip():
            raise ApiError('Enter the address of a playlist, channel or video.', field='url')
        fields = clean_fields(data)
        refuse_duplicate(fields['url'])
        url, folder = fields.pop('url'), fields.pop('download_dir', None)
        download_id = manager.add_download(url, folder, top=bool(data.get('top')), **fields)
        return jsonify(one(download_id)), 201

    @api.get('/downloads/<int:download_id>')
    def get_download(download_id):
        return jsonify(one(download_id))

    @api.patch('/downloads/<int:download_id>')
    def update_download(download_id):
        data = body()
        one(download_id)
        action = data.pop('action', None)
        if action is not None:
            actions = {
                'pause': manager.pause, 'resume': manager.resume, 'retry': manager.recheck,
                'recheck': manager.recheck, 'run_now': manager.run_now,
                'skip': lambda i: manager.set_skip(i, True), 'unskip': lambda i: manager.set_skip(i, False),
                **{f'move_{w}': lambda i, w=w: manager.move(i, w) for w in ('up', 'down', 'top', 'bottom')},
            }
            if action == 'move_to' and isinstance(data.get('index'), int):
                manager.move(download_id, data['index'])
            elif action in actions:
                actions[action](download_id)
            else:
                raise ApiError(f'Unknown action: {action}')
        else:
            fields = clean_fields(data)
            if not fields:
                raise ApiError('Nothing to change.')
            if 'url' in fields:
                refuse_duplicate(fields['url'], except_id=download_id)
            skip = fields.pop('skip', None)
            manager.update_settings(download_id, **fields)
            if skip is not None:
                manager.set_skip(download_id, skip)
        return jsonify(one(download_id))

    @api.delete('/downloads/<int:download_id>')
    def delete_download(download_id):
        manager.remove_download(download_id)
        return jsonify({'message': 'Removed'})

    @api.get('/downloads/<int:download_id>/videos')
    def list_videos(download_id):
        one(download_id)
        videos = db.get_videos(download_id)
        for video in videos:
            video['missing'] = bool(video['filepath']) and not os.path.isfile(video['filepath'])
        return jsonify(videos)

    @api.get('/downloads/<int:download_id>/command')
    def show_command(download_id):
        """The exact yt-dlp command a list runs with."""
        entry = db.get_download(download_id)
        if not entry:
            raise NotFound(download_id)
        try:
            job = Job(config.effective_args(entry, manager.config), manager.config, manager.engine, _no_log)
        except RunFailed as e:
            raise ApiError(str(e), field='args') from None
        args = job.download_args(entry, job.archive_file(entry), instrumented=False)
        return jsonify({'command': 'yt-dlp ' + join_args(args)})

    @api.post('/downloads/<int:download_id>/open-folder')
    def open_folder(download_id):
        entry = db.get_download(download_id)
        if not entry:
            raise NotFound(download_id)
        if not _is_loopback(request.remote_addr):
            raise ApiError('Folders can only be opened on the computer the app runs on.', 403)
        folder = config.get_media_dir(entry, manager.config)
        while not os.path.isdir(folder):
            parent = os.path.dirname(folder)
            if parent == folder:
                raise ApiError('The folder does not exist yet.', 404)
            folder = parent
        _open_in_file_manager(folder)
        return jsonify({'path': folder})

    @api.post('/probe')
    def probe():
        """Look at an address without adding it: what is it, and how many videos?"""
        data = body()
        url = _clean_url(data.get('url'))
        try:
            job = Job(str(data.get('args') or ''), manager.config, manager.engine, _no_log,
                      proxy=manager.proxies.get_proxy())
        except RunFailed as e:
            raise ApiError(str(e), field='args') from None
        timer = threading.Timer(120, job.stop)
        timer.daemon = True
        timer.start()
        try:
            scan = playlist_scan.parse(job.fetch_listing(url))
        except Stopped:
            raise ApiError('The site took too long to answer.', 504, field='url') from None
        except (RunFailed, EngineError) as e:
            raise ApiError(str(e), 422, field='url') from None
        finally:
            timer.cancel()
        return jsonify({
            'title': scan.title, 'kind': scan.kind, 'count': len(scan.entries), 'sublists': len(scan.sublists),
            'duration': sum(e['duration'] or 0 for e in scan.entries),
            'sample': [e['title'] or e['video_key'] for e in scan.entries[:6]],
        })

    @api.post('/args/check')
    def args_check():
        clean_args(str(body().get('args') or ''))
        return jsonify({'ok': True})

    # ---- whole queue -----------------------------------------------------------------
    @api.post('/queue/hold')
    def hold():
        manager.set_held(True)
        return jsonify({'held': True})

    @api.post('/queue/release')
    def release():
        manager.set_held(False)
        return jsonify({'held': False})

    @api.post('/queue/recheck')
    def recheck_all():
        return jsonify({'queued': manager.recheck_all()})

    # ---- settings ----------------------------------------------------------------------
    @api.get('/config')
    def get_config():
        return jsonify(manager.config)

    @api.put('/config')
    def put_config():
        data = body()
        if 'default_args' in data:
            clean_args(str(data['default_args'] or ''), 'default_args')
        data.pop('queue_held', None)  # has its own switch, which also stops running lists
        config.save_config(data)
        manager.update_config(config.load_config())
        return jsonify({'config': manager.config, 'cookies': config.cookies_status(manager.config)})

    # ---- engine ---------------------------------------------------------------------------
    @api.get('/engine')
    def engine_status():
        return jsonify(manager.engine.status())

    @api.post('/engine/update')
    def engine_update():
        started = manager.engine.start_update()
        return jsonify({'started': started}), 202 if started else 409

    @api.post('/engine/cancel')
    def engine_cancel():
        return jsonify({'cancelled': manager.engine.cancel_update()})

    # ---- proxies ----------------------------------------------------------------------------
    @api.get('/proxy')
    def proxy_status():
        proxies = manager.proxies
        return jsonify({**proxies.status(), 'pool': proxies.list_pool(60), 'saved': proxies.list_favorites(60)})

    def in_background(work):
        threading.Thread(target=work, daemon=True).start()
        return jsonify({'started': True}), 202

    @api.post('/proxy/refresh')
    def proxy_refresh():
        return in_background(lambda: manager.proxies.refresh_pool(test=True))

    @api.post('/proxy/test')
    def proxy_test():
        return in_background(lambda: manager.proxies.health_check(sample=60))

    @api.post('/proxy/disengage')
    def proxy_disengage():
        manager.proxies.deactivate('switched off by hand')
        return jsonify(manager.proxies.status())

    # ---- logs ----------------------------------------------------------------------------------
    @api.get('/logs')
    def logs():
        return jsonify(broadcaster.get_recent(limit=request.args.get('limit', 200, type=int),
                                              download_id=request.args.get('download_id', type=int),
                                              channel=request.args.get('channel')))

    @api.delete('/logs')
    def clear_logs():
        broadcaster.clear()
        return jsonify({'message': 'Cleared'})

    # ---- folder browser ------------------------------------------------------------------------
    @api.get('/folders')
    def list_folders():
        """Sub-folders of a path, for choosing a download folder in the browser."""
        path = request.args.get('path') or manager.config['output_dir']
        path = config.resolve_path(path)
        while not os.path.isdir(path) and os.path.dirname(path) != path:
            path = os.path.dirname(path)
        try:
            names = [e.name for e in os.scandir(path) if not e.name.startswith(('.', '$')) and _is_dir(e)]
        except OSError as e:
            raise ApiError(f'Could not open {path}: {e.strerror}') from None
        parent = os.path.dirname(path)
        free = None
        try:
            free = shutil.disk_usage(path).free
        except OSError:
            pass
        return jsonify({
            'path': path, 'parent': parent if parent != path else None,
            'folders': sorted(names, key=str.lower), 'drives': _drives(), 'separator': os.sep,
            'home': os.path.expanduser('~'), 'default': manager.config['output_dir'],
            'writable': os.access(path, os.W_OK), 'free': free,
        })

    @api.post('/folders')
    def make_folder():
        data = body()
        name = str(data.get('name') or '').strip()
        if not name or name in ('.', '..') or any(c in name for c in '/\\:*?"<>|'):
            raise ApiError('That is not a valid folder name.', field='name')
        path = os.path.join(config.resolve_path(data.get('path') or manager.config['output_dir']), name)
        try:
            os.makedirs(path, exist_ok=True)
        except OSError as e:
            raise ApiError(f'Could not create {path}: {e.strerror}', field='name') from None
        return jsonify({'path': path}), 201

    return api


# ---- helpers -------------------------------------------------------------------------------------

def _no_log(*args, **kwargs):
    """For one-off jobs whose outcome goes straight back to the page."""


# Things yt-dlp accepts that aren't web addresses: "ytsearch10:some words", ":ytwatchlater".
_SEARCH = re.compile(r'[a-z]+search[a-z]*\d*:\s*\S', re.I)
_SHORTCUT = re.compile(r'\w*:[^\s/\\]\S*')


def _clean_url(text):
    url = str(text or '').strip()
    if not url:
        raise ApiError('Enter the address of a playlist, channel or video.', field='url')
    if _SEARCH.match(url):
        return url
    if any(c.isspace() for c in url):
        raise ApiError('An address can\'t contain spaces. Add one address at a time.', field='url')
    if url.startswith('-'):
        raise ApiError('That is an option, not an address.', field='url')
    if url.lower().startswith('file:'):
        raise ApiError('Local files can\'t be added.', field='url')
    if '://' in url:
        if not urlsplit(url).netloc:
            raise ApiError('That address is incomplete.', field='url')
        return url
    if '.' in url.split('/')[0]:
        return f'https://{url}'
    if _SHORTCUT.fullmatch(url):
        return url
    raise ApiError('That doesn\'t look like an address. Copy it from the address bar of your browser.', field='url')


def _url_key(url):
    """Identity of an address, ignoring the parts that don't change what it points to."""
    parts = urlsplit(url)
    host = parts.netloc.lower().removeprefix('www.').removeprefix('m.').removeprefix('music.')
    query = parse_qs(parts.query)
    if host.endswith('youtube.com') and 'list' in query:
        return 'youtube-list', query['list'][0]
    if host == 'youtu.be' or (host.endswith('youtube.com') and 'v' in query):
        return 'youtube-video', query['v'][0] if 'v' in query else parts.path.strip('/')
    query.pop('si', None)
    return host, parts.path.rstrip('/'), tuple(sorted((k, tuple(v)) for k, v in query.items()))


def _is_loopback(address):
    try:
        return ip_address(address).is_loopback
    except ValueError:
        return False


def _is_own_host(host):
    """True for localhost, an IP address, or this machine's own name (blocks DNS rebinding)."""
    name = (urlsplit(f'//{host}').hostname or '').lower()
    own = socket.gethostname().lower()
    if name in ('localhost', own, f'{own}.local', own.split('.')[0]) or name.endswith('.localhost'):
        return True
    try:
        ip_address(name)
        return True
    except ValueError:
        return name in os.environ.get('MDL_ALLOWED_HOSTS', '').lower().split(',')


def _disk_usage(folder):
    """Space on the drive the downloads go to, or None if it can't be read."""
    while not os.path.isdir(folder):
        parent = os.path.dirname(folder)
        if parent == folder:
            return None
        folder = parent
    try:
        usage = shutil.disk_usage(folder)
    except OSError:
        return None
    return {'free': usage.free, 'total': usage.total}


def _is_dir(entry):
    try:
        return entry.is_dir()
    except OSError:
        return False


def _drives():
    if os.name != 'nt':
        return []
    # Only asks which letters are in use; looking at each drive could take minutes
    # when a network drive is offline.
    in_use = ctypes.windll.kernel32.GetLogicalDrives()
    return [f'{letter}:\\' for n, letter in enumerate(string.ascii_uppercase) if in_use >> n & 1]


def _open_in_file_manager(folder):
    try:
        if os.name == 'nt':
            os.startfile(folder)
        else:
            subprocess.Popen(['open' if sys.platform == 'darwin' else 'xdg-open', folder],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError:
        raise ApiError(f'No file manager could be started. The folder is {folder}', 500) from None
