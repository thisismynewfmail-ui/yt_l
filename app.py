"""Media Downloader: keeps local archives of playlists, channels and videos.

Run ``python app.py`` and open http://localhost:8080. Environment variables:
  PORT               port to listen on (default 8080)
  HOST               address to listen on (default: this computer only; 0.0.0.0 makes
                     the app reachable from your network)
  MDL_ALLOWED_HOSTS  extra host names, comma separated, if you use a custom one
"""

import logging
import os
import shutil
import signal
import socket
import sys
import threading

from flask import Flask, abort, send_file
from werkzeug.serving import make_server
from werkzeug.utils import safe_join

import config
from api.routes import create_api
from api.sse import LogBroadcaster, StatePublisher
from core.download_manager import DownloadManager
from core.output_parser import strip_ansi
from core.scheduler import DownloadScheduler
from models import db

STATIC_DIR = os.path.join(config.BASE_DIR, 'static')
# Stated here because Python would ask the Windows registry, where other programs
# often leave ".js" as plain text, and browsers refuse to run scripts sent as that.
FILE_TYPES = {
    '.html': 'text/html', '.css': 'text/css', '.js': 'text/javascript',
    '.svg': 'image/svg+xml', '.woff2': 'font/woff2', '.txt': 'text/plain',
}


def create_app(start=True):
    """Build the web app; ``start=False`` leaves the queue and engine idle (tests)."""
    db.init_db()
    broadcaster = LogBroadcaster()
    for row in reversed(db.get_recent_logs(300)):
        broadcaster.log(row['download_id'], row['level'], strip_ansi(row['message']),
                        timestamp=row['created_at'])

    console = Console()

    def log(download_id, level, message, key=None, channel='queue'):
        broadcaster.log(download_id, level, message, key=key, channel=channel)
        if channel == 'engine' or level in ('warning', 'error'):
            console.show(message, progress=key is not None)

    manager = DownloadManager(db, config.load_config(), log_callback=log)
    api = create_api(manager, db, broadcaster)
    publisher = StatePublisher(broadcaster, db, manager, api.get_state)
    manager.on_change = publisher.mark_dirty

    app = Flask(__name__, static_folder=None)
    app.register_blueprint(api, url_prefix='/api')

    @app.get('/')
    @app.get('/<path:name>')
    def interface(name='index.html'):
        """The page and everything it loads.

        Browsers ask every time whether their copy is still current, so an update shows
        up without a forced reload. The file's type is part of that question: a copy
        that was once sent with the wrong type must not be used again.
        """
        path = safe_join(STATIC_DIR, name)
        kind = FILE_TYPES.get(os.path.splitext(name)[1].lower())
        if not path or not kind or not os.path.isfile(path):
            abort(404)
        info = os.stat(path)
        return send_file(path, mimetype=kind, etag=f'{info.st_mtime_ns:x}-{info.st_size:x}-{kind}', max_age=0)

    app.manager = manager
    if start:
        publisher.start()
        manager.start()
        DownloadScheduler(manager).start()
    return app


class Console:
    """The terminal the app was started from. Progress lines update in place."""

    def __init__(self):
        self._lock = threading.Lock()
        self._unfinished = False  # the cursor is still on a progress line

    def show(self, message, progress=False):
        if not sys.stdout or (progress and not sys.stdout.isatty()):
            return
        with self._lock:
            if progress:
                width = shutil.get_terminal_size().columns - 1
                text = '\r' + message[:width].ljust(width)
            else:
                text = ('\n' if self._unfinished else '') + message + '\n'
            self._unfinished = progress
            try:
                print(text, end='', flush=True)
            except UnicodeEncodeError:  # consoles limited to a legacy code page
                print(text.encode('ascii', 'replace').decode(), end='', flush=True)
            except OSError:  # the terminal was closed
                pass


def claim_port(host, port):
    """Open the address(es) to listen on; raises OSError if that isn't possible.

    By default these are both meanings of "localhost". Browsers try the IPv6 one first,
    and Windows takes its time to refuse, which would delay everything on the page.
    """
    sockets = []
    for name in [host] if host else ['127.0.0.1', '::1']:
        try:
            # Unlike most servers, this does not share the port on Windows.
            sockets.append(socket.create_server(
                (name, port), family=socket.AF_INET6 if ':' in name else socket.AF_INET, backlog=128,
                dualstack_ipv6=name == '::' and socket.has_dualstack_ipv6()))
        except OSError:
            if not sockets:
                raise
    return sockets


def main():
    host, port = os.environ.get('HOST', ''), int(os.environ.get('PORT', 8080))
    # Before anything else: if the port is taken, this may be a second copy of the app,
    # and two must never work on the same queue.
    try:
        sockets = claim_port(host, port)
    except OSError as e:
        reason = str(e.strerror or e).partition(' (while attempting')[0]
        sys.exit(f'Port {port} can\'t be used: {reason}\n'
                 f'If {config.APP_NAME} is already running, open http://localhost:{port} in your browser. '
                 f'Otherwise choose another port with the PORT variable.')
    app = create_app()
    servers = [make_server(s.getsockname()[0], port, app, threaded=True, fd=s.fileno()) for s in sockets]
    logging.getLogger('werkzeug').setLevel(logging.WARNING)
    # With only one address open, "localhost" could lead to another program.
    name = 'localhost' if host in ('0.0.0.0', '::') or len(servers) == 2 else host or '127.0.0.1'
    print(f'{config.APP_NAME} {config.APP_VERSION} is running. '
          f'Open http://{f"[{name}]" if ":" in name else name}:{port} in your browser.\n'
          f'Press Ctrl+C to stop.', flush=True)
    # A closed terminal or a polite kill ends the app normally, so downloads are stopped too.
    for signal_name in ('SIGTERM', 'SIGHUP', 'SIGBREAK'):
        number = getattr(signal, signal_name, None)
        if number and signal.getsignal(number) != signal.SIG_IGN:  # as nohup asks for
            signal.signal(number, lambda *_: sys.exit(0))
    for server in servers[1:]:
        threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        servers[0].serve_forever()
    finally:
        app.manager.shutdown()


if __name__ == '__main__':
    main()
