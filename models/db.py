"""SQLite persistence for lists, their videos, logs and settings.

Every thread gets its own connection (WAL mode), so the API, dispatcher and
download workers never share a handle. ``revision`` is bumped on every write to
the list/video tables; the event stream watches it to know when to push a fresh
snapshot to the UI.
"""

import itertools
import os
import sqlite3
import threading
from datetime import datetime, timedelta, timezone

# Allow overriding the database location (used for tests so the real app.db is
# never touched). Falls back to the bundled data/app.db.
DB_PATH = os.environ.get(
    'YTDLP_DB_PATH',
    os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'data', 'app.db')
)

# Rows kept in log_entries; older lines are pruned so the file can't grow forever.
MAX_LOG_ROWS = 20000
_PRUNE_EVERY = 500

_local = threading.local()
_revision = itertools.count(1)
_revision_lock = threading.Lock()
revision = 0
_log_writes = itertools.count(1)

SCHEMA = """
CREATE TABLE IF NOT EXISTS downloads (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    url TEXT NOT NULL,
    title TEXT DEFAULT NULL,
    download_dir TEXT DEFAULT NULL,
    status TEXT NOT NULL DEFAULT 'queued',
    retry_count INTEGER DEFAULT 0,
    max_retries INTEGER DEFAULT 3,
    total_videos INTEGER DEFAULT 0,
    completed_videos INTEGER DEFAULT 0,
    failed_videos INTEGER DEFAULT 0,
    archived_videos INTEGER DEFAULT 0,
    recheck_count INTEGER DEFAULT 0,
    proxy_rotations INTEGER DEFAULT 0,
    current_video TEXT DEFAULT NULL,
    current_speed REAL DEFAULT NULL,
    current_eta INTEGER DEFAULT NULL,
    error_message TEXT DEFAULT NULL,
    last_checked_at TIMESTAMP DEFAULT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_downloads_status ON downloads(status);

CREATE TABLE IF NOT EXISTS videos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    download_id INTEGER NOT NULL,
    position INTEGER NOT NULL DEFAULT 0,
    video_key TEXT NOT NULL,
    extractor TEXT DEFAULT NULL,
    title TEXT DEFAULT NULL,
    url TEXT DEFAULT NULL,
    duration REAL DEFAULT NULL,
    folder TEXT DEFAULT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    is_new INTEGER NOT NULL DEFAULT 0,
    listed INTEGER NOT NULL DEFAULT 1,
    filepath TEXT DEFAULT NULL,
    filesize INTEGER DEFAULT NULL,
    downloaded_at TIMESTAMP DEFAULT NULL,
    error TEXT DEFAULT NULL,
    UNIQUE (download_id, video_key)
);

CREATE INDEX IF NOT EXISTS idx_videos_download ON videos(download_id, position);

CREATE TABLE IF NOT EXISTS log_entries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    download_id INTEGER DEFAULT NULL,
    level TEXT NOT NULL DEFAULT 'info',
    message TEXT NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_log_created ON log_entries(created_at);

CREATE TABLE IF NOT EXISTS app_config (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""

# Columns added later (table -> name -> definition). Applied to pre-existing
# databases with ALTER TABLE, so upgrades never drop data.
_MIGRATION_COLUMNS = {
    'downloads': {
        'archived_videos': 'INTEGER DEFAULT 0',
        'recheck_count': 'INTEGER DEFAULT 0',
        'last_checked_at': 'TIMESTAMP DEFAULT NULL',
        # How many times we rotated to a fresh proxy trying to get this item past a
        # block. Separate from retry_count so rotations don't burn the retry budget.
        'proxy_rotations': 'INTEGER DEFAULT 0',
        # --- v3 -----------------------------------------------------------------
        'name': 'TEXT DEFAULT NULL',               # user's own label; NULL = site title
        'kind': 'TEXT DEFAULT NULL',               # playlist | channel | video
        'args': 'TEXT DEFAULT NULL',               # NULL = follow the default arguments
        'skip': 'INTEGER NOT NULL DEFAULT 0',      # 1 = passed over until toggled back on
        'position': 'INTEGER DEFAULT NULL',        # queue order
        'subfolder': "TEXT NOT NULL DEFAULT 'auto'",   # auto | always | never
        'archive': "TEXT NOT NULL DEFAULT 'default'",  # default | on | off
        'recheck': 'INTEGER NOT NULL DEFAULT 1',   # include in automatic re-checks
        'unavailable_videos': 'INTEGER DEFAULT 0',
        'last_run_at': 'TIMESTAMP DEFAULT NULL',       # last finished pass over the list
        'last_download_at': 'TIMESTAMP DEFAULT NULL',  # last time a new file was saved
        'retry_at': 'TIMESTAMP DEFAULT NULL',          # when a cooling-down list re-queues
        # Fingerprints of what the last pass over the whole list ran with. NULL = there was
        # none, or it is to be checked by hand: everything missing gets another try.
        'tried_with': 'TEXT DEFAULT NULL',
        # The same for a pass that has begun but isn't over yet, so that it can go on.
        'pass_with': 'TEXT DEFAULT NULL',
        'pass_saved': 'INTEGER NOT NULL DEFAULT 0',    # videos it has downloaded so far
        'writing_to': 'TEXT DEFAULT NULL',             # the file yt-dlp is working on right now
        # How often in a row the site refused to answer. While such a list waits, it
        # keeps its turn and ``current_video`` says what it goes on with.
        'timeouts': 'INTEGER NOT NULL DEFAULT 0',
    },
    'videos': {
        # gone, is_upcoming, is_live, ...: why the site's list says it can't be had (yet)
        'listed_as': 'TEXT DEFAULT NULL',
        'retry_count': 'INTEGER NOT NULL DEFAULT 0',   # tries that failed
        'retry_at': 'TIMESTAMP DEFAULT NULL',          # automatic checks don't ask for it before
    },
}


def now_iso(plus=0):
    """The current UTC time, ``plus`` seconds from now, as ISO-8601 with an explicit Z."""
    return (datetime.now(timezone.utc) + timedelta(seconds=plus)).strftime('%Y-%m-%dT%H:%M:%SZ')


def _bump():
    global revision
    with _revision_lock:
        revision = next(_revision)


class _Connection(sqlite3.Connection):
    """Belongs to one thread, and is closed when that thread ends."""

    def __del__(self):
        self.close()


def get_conn():
    conn = getattr(_local, 'conn', None)
    if conn is None:
        os.makedirs(os.path.dirname(os.path.abspath(DB_PATH)), exist_ok=True)
        conn = sqlite3.connect(DB_PATH, check_same_thread=False, timeout=30, factory=_Connection)
        conn.row_factory = sqlite3.Row
        conn.execute('PRAGMA journal_mode=WAL')
        conn.execute('PRAGMA synchronous=NORMAL')
        _local.conn = conn
    return conn


def _migrate(conn):
    had = {}
    for table, columns in _MIGRATION_COLUMNS.items():
        had[table] = {row['name'] for row in conn.execute(f'PRAGMA table_info({table})')}
        for col, ddl in columns.items():
            if col not in had[table]:
                conn.execute(f'ALTER TABLE {table} ADD COLUMN {col} {ddl}')
    existing = had['downloads']
    if 'position' not in existing:
        conn.execute('UPDATE downloads SET position = id WHERE position IS NULL')
    if 'last_run_at' not in existing:
        conn.execute('UPDATE downloads SET last_run_at = last_checked_at')
    if 'last_download_at' not in existing:
        # Best available evidence for rows written by older versions.
        conn.execute('UPDATE downloads SET last_download_at = updated_at WHERE completed_videos > 0')


def init_db():
    conn = get_conn()
    conn.executescript(SCHEMA)
    _migrate(conn)
    conn.commit()
    _prune_logs(conn)
    _bump()


# ---- lists --------------------------------------------------------------

def add_download(url, download_dir=None, **fields):
    conn = get_conn()
    columns = {'url': url, 'download_dir': download_dir, 'created_at': now_iso(),
               'updated_at': now_iso(), **fields}
    if columns.get('position') is None:
        columns['position'] = conn.execute(
            'SELECT COALESCE(MAX(position), 0) + 1 FROM downloads').fetchone()[0]
    names = ', '.join(columns)
    marks = ', '.join('?' for _ in columns)
    cur = conn.execute(f'INSERT INTO downloads ({names}) VALUES ({marks})', list(columns.values()))
    conn.commit()
    _bump()
    return cur.lastrowid


def get_download(download_id):
    row = get_conn().execute('SELECT * FROM downloads WHERE id = ?', (download_id,)).fetchone()
    return dict(row) if row else None


def get_all_downloads():
    """Every list in queue order, with aggregates over its video rows."""
    rows = get_conn().execute("""
        SELECT d.*,
               COALESCE(v.listed_total, 0) AS v_total,
               COALESCE(v.done, 0)         AS v_done,
               COALESCE(v.preserved, 0)    AS v_preserved,
               COALESCE(v.bytes, 0)        AS size_bytes,
               COALESCE(v.seconds, 0)      AS duration_seconds
        FROM downloads d
        LEFT JOIN (
            SELECT download_id,
                   SUM(listed) AS listed_total,
                   SUM(CASE WHEN listed = 1 AND status = 'done' THEN 1 ELSE 0 END) AS done,
                   SUM(CASE WHEN listed = 0 AND status = 'done' THEN 1 ELSE 0 END) AS preserved,
                   SUM(CASE WHEN status = 'done' THEN COALESCE(filesize, 0) ELSE 0 END) AS bytes,
                   SUM(CASE WHEN listed = 1 THEN COALESCE(duration, 0) ELSE 0 END) AS seconds
            FROM videos GROUP BY download_id
        ) v ON v.download_id = d.id
        ORDER BY d.position ASC, d.id ASC
    """).fetchall()
    return [dict(r) for r in rows]


def update_download(download_id, **kwargs):
    if not kwargs:
        return
    kwargs['updated_at'] = now_iso()
    sets = ', '.join(f'{k} = ?' for k in kwargs)
    conn = get_conn()
    conn.execute(f'UPDATE downloads SET {sets} WHERE id = ?', [*kwargs.values(), download_id])
    conn.commit()
    _bump()


def reset_progress_counters(download_id, **extra):
    """Zero the counters that describe a single pass; ``extra`` sets other
    columns (status, retry_count, ...) in the same write."""
    update_download(download_id, completed_videos=0, failed_videos=0, archived_videos=0,
                    current_video=None, current_speed=None, current_eta=None, **extra)


def delete_download(download_id):
    conn = get_conn()
    conn.execute('DELETE FROM downloads WHERE id = ?', (download_id,))
    conn.execute('DELETE FROM videos WHERE download_id = ?', (download_id,))
    conn.execute('DELETE FROM log_entries WHERE download_id = ?', (download_id,))
    conn.commit()
    _bump()


def set_status(download_id, status, **extra):
    update_download(download_id, status=status, **extra)


def get_downloads_by_status(status):
    rows = get_conn().execute(
        'SELECT * FROM downloads WHERE status = ? ORDER BY position ASC, id ASC', (status,)).fetchall()
    return [dict(r) for r in rows]


def get_timed_out():
    """Lists that wait because a site didn't answer, and go on where they were."""
    return [d for d in get_downloads_by_status('rate_limited') if d['timeouts'] and not d['skip']]


def move_retry(download_id, seconds):
    """Move the end of a list's wait by ``seconds``."""
    conn = get_conn()
    conn.execute("UPDATE downloads SET retry_at = strftime('%Y-%m-%dT%H:%M:%SZ', retry_at, ?) WHERE id = ?",
                 (f'{seconds:+d} seconds', download_id))
    conn.commit()
    _bump()


def next_runnable():
    """Queued lists that are not being skipped, in queue order."""
    return [d for d in get_downloads_by_status('queued') if not d['skip']]


def reorder(ordered_ids):
    """Persist a complete queue order."""
    conn = get_conn()
    conn.executemany('UPDATE downloads SET position = ? WHERE id = ?',
                     [(i, did) for i, did in enumerate(ordered_ids, 1)])
    conn.commit()
    _bump()


# ---- videos -------------------------------------------------------------

def get_videos(download_id):
    rows = get_conn().execute(
        'SELECT * FROM videos WHERE download_id = ? ORDER BY listed DESC, position ASC, id ASC',
        (download_id,)).fetchall()
    return [dict(r) for r in rows]


def sync_videos(download_id, entries):
    """Merge a fresh scan of the playlist into the video table.

    ``entries`` are dicts with video_key/position/title/url/... Existing rows keep
    their downloaded state. Videos that vanished from the playlist are dropped
    unless we already archived them, in which case they are kept as unlisted.

    A video that didn't work out starts over as "pending", unless it is to be left
    alone for a while (``retry_at``) and the site lists it the same way as before.
    """
    conn = get_conn()
    same = 'videos.listed_as IS excluded.listed_as'
    keep = f"(videos.status = 'done' OR (videos.retry_at > :now AND {same}))"
    keys = set()
    for e in entries:
        if e['video_key'] in keys:
            continue
        keys.add(e['video_key'])
        conn.execute(f"""
            INSERT INTO videos (download_id, position, video_key, extractor, title, url, duration, folder, status,
                                listed_as)
            VALUES (:download_id, :position, :video_key, :extractor, :title, :url, :duration, :folder, :status,
                    :listed_as)
            ON CONFLICT (download_id, video_key) DO UPDATE SET
                position = excluded.position, listed = 1,
                extractor = COALESCE(excluded.extractor, extractor),
                title = COALESCE(excluded.title, title),
                url = COALESCE(excluded.url, url),
                duration = COALESCE(excluded.duration, duration),
                folder = COALESCE(excluded.folder, folder),
                error = CASE WHEN {keep} THEN videos.error ELSE NULL END,
                status = CASE WHEN {keep} THEN videos.status ELSE excluded.status END,
                retry_at = CASE WHEN {keep} THEN videos.retry_at ELSE NULL END,
                retry_count = CASE WHEN {same} THEN videos.retry_count ELSE 0 END,
                listed_as = excluded.listed_as
        """, {'download_id': download_id, 'extractor': None, 'title': None, 'url': None, 'duration': None,
              'folder': None, 'status': 'pending', 'listed_as': None, **e, 'now': now_iso()})
    for row in conn.execute('SELECT id, video_key, status FROM videos WHERE download_id = ?',
                            (download_id,)).fetchall():
        if row['video_key'] in keys:
            continue
        if row['status'] == 'done':
            conn.execute('UPDATE videos SET listed = 0 WHERE id = ?', (row['id'],))
        else:
            conn.execute('DELETE FROM videos WHERE id = ?', (row['id'],))
    conn.commit()
    _bump()


def forget_retries(download_id):
    """Give every video of a list another chance at the next scan."""
    conn = get_conn()
    conn.execute('UPDATE videos SET retry_count = 0, retry_at = NULL WHERE download_id = ?', (download_id,))
    conn.commit()


def clear_new(download_id):
    conn = get_conn()
    conn.execute('UPDATE videos SET is_new = 0 WHERE download_id = ?', (download_id,))
    conn.commit()


def update_video(video_row_id, **kwargs):
    if not kwargs:
        return
    sets = ', '.join(f'{k} = ?' for k in kwargs)
    conn = get_conn()
    conn.execute(f'UPDATE videos SET {sets} WHERE id = ?', [*kwargs.values(), video_row_id])
    conn.commit()
    _bump()


def update_videos(rows):
    """Bulk version of update_video: an iterable of (row_id, {column: value})."""
    conn = get_conn()
    for row_id, values in rows:
        sets = ', '.join(f'{k} = ?' for k in values)
        conn.execute(f'UPDATE videos SET {sets} WHERE id = ?', [*values.values(), row_id])
    conn.commit()
    _bump()


def insert_video(download_id, **fields):
    conn = get_conn()
    fields = {'download_id': download_id, **fields}
    names = ', '.join(fields)
    marks = ', '.join('?' for _ in fields)
    cur = conn.execute(f'INSERT OR IGNORE INTO videos ({names}) VALUES ({marks})', list(fields.values()))
    conn.commit()
    _bump()
    return cur.lastrowid


def refresh_counts(download_id):
    """Recompute a list's counters from its video rows (the source of truth)."""
    conn = get_conn()
    row = conn.execute("""
        SELECT SUM(listed) AS total,
               SUM(CASE WHEN status = 'done' AND is_new = 1 AND listed = 1 THEN 1 ELSE 0 END) AS fresh,
               SUM(CASE WHEN status = 'done' AND is_new = 0 AND listed = 1 THEN 1 ELSE 0 END) AS kept,
               SUM(CASE WHEN status = 'failed' AND listed = 1 THEN 1 ELSE 0 END) AS failed,
               SUM(CASE WHEN status = 'unavailable' AND listed = 1 THEN 1 ELSE 0 END) AS unavailable
        FROM videos WHERE download_id = ?
    """, (download_id,)).fetchone()
    if row['total'] is None:
        return
    update_download(download_id, total_videos=row['total'], completed_videos=row['fresh'],
                    archived_videos=row['kept'], failed_videos=row['failed'],
                    unavailable_videos=row['unavailable'])


# ---- logs ---------------------------------------------------------------

def add_log(download_id, level, message):
    conn = get_conn()
    conn.execute('INSERT INTO log_entries (download_id, level, message, created_at) VALUES (?, ?, ?, ?)',
                 (download_id, level, message, now_iso()))
    if next(_log_writes) % _PRUNE_EVERY == 0:
        _prune_logs(conn)
    conn.commit()


def _prune_logs(conn):
    conn.execute('DELETE FROM log_entries WHERE id <= (SELECT MAX(id) FROM log_entries) - ?',
                 (MAX_LOG_ROWS,))
    conn.commit()


def get_recent_logs(limit=200, download_id=None):
    where, args = ('WHERE download_id = ? ', [download_id]) if download_id else ('', [])
    rows = get_conn().execute(
        f'SELECT * FROM log_entries {where}ORDER BY id DESC LIMIT ?', [*args, limit]).fetchall()
    return [dict(r) for r in rows]


# ---- settings -----------------------------------------------------------

def get_config(key, default=None):
    row = get_conn().execute('SELECT value FROM app_config WHERE key = ?', (key,)).fetchone()
    return row['value'] if row else default


def set_config(key, value):
    conn = get_conn()
    conn.execute('INSERT OR REPLACE INTO app_config (key, value) VALUES (?, ?)', (key, str(value)))
    conn.commit()
    _bump()


def get_all_config():
    return {r['key']: r['value'] for r in get_conn().execute('SELECT * FROM app_config')}


# ---- totals -------------------------------------------------------------

def get_stats():
    """Queue-wide totals. Skipped lists are counted apart from their status."""
    conn = get_conn()
    stats = dict(conn.execute("""
        SELECT
            COUNT(*) AS total,
            SUM(skip) AS skipped,
            SUM(CASE WHEN skip = 0 AND status = 'queued' THEN 1 ELSE 0 END) AS queued,
            SUM(CASE WHEN status = 'downloading' THEN 1 ELSE 0 END) AS downloading,
            SUM(CASE WHEN status = 'extracting' THEN 1 ELSE 0 END) AS extracting,
            SUM(CASE WHEN skip = 0 AND status = 'paused' THEN 1 ELSE 0 END) AS paused,
            SUM(CASE WHEN skip = 0 AND status = 'completed' THEN 1 ELSE 0 END) AS completed,
            SUM(CASE WHEN skip = 0 AND status = 'failed' THEN 1 ELSE 0 END) AS failed,
            SUM(CASE WHEN skip = 0 AND status = 'rate_limited' THEN 1 ELSE 0 END) AS rate_limited,
            SUM(completed_videos) AS total_completed_videos,
            SUM(failed_videos) AS total_failed_videos,
            SUM(archived_videos) AS total_archived_videos,
            SUM(total_videos) AS total_videos_all,
            SUM(recheck_count) AS total_rechecks
        FROM downloads
    """).fetchone())
    stats.update(dict(conn.execute("""
        SELECT COUNT(*) AS files, SUM(COALESCE(filesize, 0)) AS bytes FROM videos WHERE status = 'done'
    """).fetchone()))
    # SUM over an empty table yields NULL; normalise to 0 for the UI.
    return {k: v or 0 for k, v in stats.items()}
