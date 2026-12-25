"""Media Downloader: keeps local archives of playlists, channels and videos.

Run ``python app.py`` and open http://localhost:8080. Environment variables:
  PORT               port to listen on (default 8080)
  HOST               address to listen on (default 127.0.0.1, this computer only;
                     0.0.0.0 makes the app reachable from your network)
  MDL_ALLOWED_HOSTS  extra host names, comma separated, if you use a custom one
"""

import logging
import os
import signal
import sys

from flask import Flask, send_from_directory

import config
from api.routes import create_api
from api.sse import LogBroadcaster, StatePublisher
from core.download_manager import DownloadManager
from core.output_parser import strip_ansi
from core.scheduler import DownloadScheduler
from models import db

STATIC_DIR = os.path.join(config.BASE_DIR, 'static')


def create_app(start=True):
    """Build the web app; ``start=False`` leaves the queue and engine idle (tests)."""
    db.init_db()
    broadcaster = LogBroadcaster()
    for row in reversed(db.get_recent_logs(300)):
        broadcaster.log(row['download_id'], row['level'], strip_ansi(row['message']),
                        timestamp=row['created_at'])

    def log(download_id, level, message, key=None, channel='queue'):
        broadcaster.log(download_id, level, message, key=key, channel=channel)
        if key is None and (channel == 'engine' or level in ('warning', 'error')):
            _print(message)

    manager = DownloadManager(db, config.load_config(), log_callback=log)
    api = create_api(manager, db, broadcaster)
    publisher = StatePublisher(broadcaster, db, manager, api.get_state)
    manager.on_change = publisher.mark_dirty

    app = Flask(__name__, static_folder=STATIC_DIR, static_url_path='')
    # Always revalidate, so an updated UI shows up without a forced reload.
    app.config['SEND_FILE_MAX_AGE_DEFAULT'] = 0
    app.register_blueprint(api, url_prefix='/api')

    @app.get('/')
    def index():
        return send_from_directory(STATIC_DIR, 'index.html')

    app.manager = manager
    if start:
        publisher.start()
        manager.start()
        DownloadScheduler(manager).start()
    return app


def _print(message):
    try:
        print(message, flush=True)
    except UnicodeEncodeError:  # consoles limited to a legacy code page
        print(message.encode('ascii', 'replace').decode(), flush=True)


def main():
    app = create_app()
    host = os.environ.get('HOST', '127.0.0.1')
    port = int(os.environ.get('PORT', 8080))
    logging.getLogger('werkzeug').setLevel(logging.WARNING)
    print(f'{config.APP_NAME} {config.APP_VERSION} is running. Open http://localhost:{port} in your browser.\n'
          f'Press Ctrl+C to stop.', flush=True)
    # Turn a polite kill into a normal exit, so downloads are stopped cleanly too.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    try:
        app.run(host=host, port=port, debug=False, threaded=True)
    except KeyboardInterrupt:
        pass
    finally:
        app.manager.shutdown()


if __name__ == '__main__':
    main()
