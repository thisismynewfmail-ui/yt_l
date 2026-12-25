"""Runs the queue: decides what downloads next and carries out the UI's commands."""

import os
import threading
import time

import config
from core import local_library
from core.download_worker import DownloadWorker, run_archive
from core.engine_manager import EngineManager
from core.error_handler import ErrorHandler
from core.proxy_manager import ProxyManager
from core.ytdlp_job import remove_file

RUNNING = ('extracting', 'downloading')
FINISHED = ('completed', 'failed')


class NotFound(LookupError):
    """There is no list with that id."""


class DownloadManager:
    def __init__(self, db, cfg, log_callback=None):
        self.db = db
        self.config = cfg
        self.log_callback = log_callback
        self.on_change = lambda: None  # told about changes that don't touch the database
        self.engine = EngineManager(config.APP_NAME, config.APP_VERSION, log=self._emit, on_change=self._engine_changed)
        self.proxies = ProxyManager(config=cfg, log_callback=self._emit)
        self.errors = ErrorHandler(db, self._log, lambda: int(self.config['timeout_wait']))
        self._workers = {}
        # Serialises commands (pause, skip, remove, ...) with starting new work.
        self._lock = threading.RLock()
        self._wake = threading.Event()
        self._running = False
        self._idle_since = None
        self._waiting_for_engine = False

    # ---- lifecycle -----------------------------------------------------------
    def start(self):
        if self._running:
            return
        self._running = True
        self._recover_interrupted()
        self.engine.start(auto_install=config.is_true(self.config.get('engine_auto_install')),
                          update=config.is_true(self.config.get('engine_update_on_start')))
        threading.Thread(target=self._dispatch_loop, daemon=True, name='dispatcher').start()

    def shutdown(self):
        """Stop everything; interrupted lists carry on at the next start."""
        self._running = False
        self._wake.set()
        for download_id in list(self._workers):
            self._stop_worker(download_id)
        self.engine.cancel_update()
        self.proxies.stop()

    def update_config(self, cfg):
        """Apply freshly saved settings. Lists they matter to start over if they are
        running: with long pauses between videos, a run can otherwise go on for days."""
        with self._lock:
            before, self.config = self.config, cfg
            self.proxies.configure(cfg)
            affects_all = any(before.get(k) != cfg.get(k) for k in config.GLOBAL_RUN_SETTINGS)
            new_defaults = before.get('default_args') != cfg.get('default_args')
            for download_id in list(self._workers):
                if affects_all or (new_defaults and self._get(download_id)['args'] is None):
                    self._restart_worker(download_id)
            change = int(cfg['timeout_wait']) - int(before['timeout_wait'])
            for entry in self.db.get_timed_out() if change else ():
                if not entry['proxy_rotations']:  # those only wait a few seconds
                    self.db.move_retry(entry['id'], change)
        self._wake.set()

    def _recover_interrupted(self):
        interrupted = [d for d in self.db.get_all_downloads() if d['status'] in RUNNING]
        for entry in interrupted:
            self.db.set_status(entry['id'], 'queued')
        for entry in self.db.get_downloads_by_status('rate_limited'):
            if not entry['retry_at']:  # written by a version that kept timers in memory
                self.db.set_status(entry['id'], 'queued')
        if interrupted:
            self._log(None, 'info', f'Resuming {len(interrupted)} list(s) interrupted by the last shutdown')

    def _engine_changed(self):
        self._wake.set()
        self.on_change()

    # ---- dispatching -----------------------------------------------------------
    def _dispatch_loop(self):
        self.engine.wait_until_detected()
        last_error = None
        while self._running:
            try:
                self.tick()
                last_error = None
            except Exception as e:  # keep the queue alive, but say what happened (once)
                if str(e) != last_error:
                    last_error = str(e)
                    self._log(None, 'error', f'Queue problem: {type(e).__name__}: {e}')
            self._wake.wait(1)
            self._wake.clear()

    def tick(self):
        """One round of queue-keeping."""
        with self._lock:
            for download_id in [i for i, w in self._workers.items() if not w.is_alive()]:
                entry = self.db.get_download(download_id)
                if entry and entry['status'] in RUNNING:  # it could not even save its outcome
                    self.db.set_status(download_id, 'failed', error_message='Stopped unexpectedly (see the log)')
                del self._workers[download_id]
                self.on_change()
            self._end_cooldowns()
            if self.held:
                self._idle_since = None
                return
            waiting = self.db.next_runnable()
            timed_out = [d for d in self.db.get_timed_out() if d['id'] not in self._workers]
            over = [d for d in timed_out if (d['retry_at'] or '') <= self.db.now_iso()]
            if (waiting or over) and not self.engine.ready:
                if not self._waiting_for_engine:
                    self._waiting_for_engine = True
                    self._log(None, 'warning', 'Downloads start as soon as yt-dlp is installed (see the ENGINE panel)')
                return
            self._waiting_for_engine = False
            # A list that waits for the site to answer again keeps its turn. Starting another
            # one meanwhile would only prolong it, and the first would have to queue again.
            for entry in over:
                self._start_worker(entry['id'], resume=bool(entry['pass_with']))
            free = int(self.config.get('max_concurrent', 1)) - len(self._workers) - (len(timed_out) - len(over))
            for entry in [d for d in waiting if d['id'] not in self._workers][:max(free, 0)]:
                self._start_worker(entry['id'])
            self._recheck_when_idle()

    def _end_cooldowns(self):
        now = self.db.now_iso()
        for entry in self.db.get_downloads_by_status('rate_limited'):
            if not entry['skip'] and not entry['timeouts'] and (entry['retry_at'] or '') <= now:
                self.db.set_status(entry['id'], 'queued', error_message=None, retry_at=None)
                self._log(entry['id'], 'info', 'Cool-down over, back in the queue')

    def _start_worker(self, download_id, resume=False):
        worker = DownloadWorker(download_id, dict(self.config), self.engine, self.proxies, self.errors,
                                self.db, self._log, resume=resume)
        self._workers[download_id] = worker
        self.db.set_status(download_id, 'downloading' if resume else 'extracting', error_message=None, retry_at=None)
        worker.start()

    def _stop_worker(self, download_id, status='queued'):
        """End a list's run, wait for it, and leave the list with ``status``.

        Returns True if that cut a run short; a list that had just finished by
        itself keeps the outcome it reached.
        """
        worker = self._workers.pop(download_id, None)
        if worker:
            worker.stop()
            worker.join(20)
        entry = self.db.get_download(download_id)
        if entry and entry['status'] in RUNNING:
            self.db.set_status(download_id, status)
            return True
        return False

    def _restart_worker(self, download_id):
        if self._stop_worker(download_id):
            self._log(download_id, 'info', 'Settings changed: starting over with the new ones (nothing is lost)')
            self._start_worker(download_id)

    # ---- automatic re-checks ------------------------------------------------------
    def _recheck_when_idle(self):
        """Once nothing is left to do, count down and go over every list again."""
        lists = [d for d in self.db.get_all_downloads() if not d['skip']]
        candidates = [d for d in lists if d['status'] in FINISHED and d['recheck'] and _can_change(d)]
        busy = self._workers or any(d['status'] in ('queued', 'rate_limited', *RUNNING) for d in lists)
        if busy or not candidates or not config.is_true(self.config.get('auto_recheck')):
            self._idle_since = None
            return
        delay = int(self.config.get('restart_delay', 300))
        if self._idle_since is None:
            self._idle_since = time.time()
            self._log(None, 'info', f'Nothing left to do. Checking all lists again in {_duration(delay)}')
            self.on_change()
        elif time.time() - self._idle_since >= delay:
            self._requeue(candidates, retry=False)

    @property
    def next_recheck_at(self):
        """Epoch seconds of the next automatic re-check, or None if none is counting down."""
        if self._idle_since is None:
            return None
        return self._idle_since + int(self.config.get('restart_delay', 300))

    def _requeue(self, entries, retry=True):
        for entry in entries:
            self._queue_fresh(entry['id'], again=True, retry=retry)
        self._idle_since = None
        if entries:
            self._log(None, 'info', f'Checking {len(entries)} list(s) for new videos')
        return len(entries)

    def recheck_all(self, automatic=False):
        """Go over every finished list now. Returns how many were queued. ``automatic``
        leaves out those that are only to be checked by hand or have nothing new to offer."""
        with self._lock:
            return self._requeue([d for d in self.db.get_all_downloads() if d['status'] in FINISHED and not d['skip']
                                  and (not automatic or (d['recheck'] and _can_change(d)))])

    # ---- commands for one list ------------------------------------------------------
    def _get(self, download_id):
        entry = self.db.get_download(download_id)
        if not entry:
            raise NotFound(download_id)
        return entry

    def add_download(self, url, download_dir=None, top=False, **fields):
        with self._lock:
            download_id = self.db.add_download(url, download_dir, **fields)
            if top:
                self.move(download_id, 'top')
            self._idle_since = None
        self._log(download_id, 'info', f'Added {url}')
        self._wake.set()
        return download_id

    def update_settings(self, download_id, **fields):
        """Change a list's settings. A running list starts over with them."""
        with self._lock:
            entry = self._get(download_id)
            if 'url' in fields and fields['url'] != entry['url']:
                # A different address is a different list: what we knew no longer applies.
                self._stop_worker(download_id)
                self.db.sync_videos(download_id, [])
                fields.update(title=None, kind=None, total_videos=0, status='queued',
                              error_message=None, retry_at=None)
                self.db.reset_progress_counters(download_id)
            self.db.update_download(download_id, **fields)
            if download_id in self._workers and any(fields.get(k, entry[k]) != entry[k] for k in config.RUN_SETTINGS):
                self._restart_worker(download_id)
        self._wake.set()

    def pause(self, download_id):
        with self._lock:
            self._get(download_id)
            stopped = self._stop_worker(download_id, 'paused')
            if stopped or self._get(download_id)['status'] in ('queued', 'rate_limited'):
                self.db.set_status(download_id, 'paused', retry_at=None)
                self._log(download_id, 'info', 'Paused')
        self._wake.set()

    def resume(self, download_id):
        with self._lock:
            entry = self._get(download_id)
            if entry['status'] == 'paused':  # goes on where it was
                self.db.set_status(download_id, 'queued', retry_count=0, proxy_rotations=0, timeouts=0,
                                   error_message=None, retry_at=None)
            elif entry['status'] in ('failed', 'rate_limited'):
                self._queue_fresh(download_id)
            else:
                return
            self._log(download_id, 'info', 'Back in the queue')
        self._wake.set()

    def recheck(self, download_id):
        """Run a list again from the top (also used to retry a failed one)."""
        with self._lock:
            entry = self._get(download_id)
            self._stop_worker(download_id)
            self._queue_fresh(download_id, again=entry['status'] in FINISHED)
            self._log(download_id, 'info', 'Queued for another check')

    def run_now(self, download_id):
        """Put a list first and start it, sending a running one back to the queue if needed."""
        with self._lock:
            entry = self._get(download_id)
            self.move(download_id, 'top')
            if entry['skip']:
                self.db.update_download(download_id, skip=0)
            if entry['status'] == 'rate_limited' and entry['timeouts']:
                self.db.update_download(download_id, retry_at=self.db.now_iso())  # wait no longer
                if self.held:
                    self.set_held(False)
            elif entry['status'] not in RUNNING:
                self._stop_worker(download_id)  # one that just finished may still be winding down
                self._queue_fresh(download_id)
                if self.held:
                    self.set_held(False)
                timed_out = [d['id'] for d in self.db.get_timed_out()]
                if len({*self._workers, *timed_out}) >= int(self.config.get('max_concurrent', 1)):
                    order = [d['id'] for d in self.db.get_all_downloads()]
                    yielding = max(timed_out or self._workers, key=order.index)
                    self._stop_worker(yielding)
                    if yielding in timed_out:
                        self.db.set_status(yielding, 'queued', error_message=None, retry_at=None)
                    self._log(yielding, 'info', 'Made way for another list; continues afterwards')
            self._log(download_id, 'info', 'Moved to the front')
        self._wake.set()

    def set_skip(self, download_id, skip):
        """Skipped lists are passed over until switched back on."""
        with self._lock:
            entry = self._get(download_id)
            if bool(entry['skip']) == bool(skip):
                return
            self.db.update_download(download_id, skip=int(bool(skip)))
            if skip:
                self._stop_worker(download_id)
                entry = self._get(download_id)
                if entry['status'] == 'rate_limited' and entry['timeouts']:  # gives up its turn
                    self.db.set_status(download_id, 'queued', error_message=None, retry_at=None)
            self._idle_since = None
            self._log(download_id, 'info', 'Skipped until switched back on' if skip else 'No longer skipped')
        self._wake.set()

    def remove_download(self, download_id):
        """Forget a list. Its downloaded files and the archive stay on disk, so adding
        the same list again picks up where it left off."""
        with self._lock:
            entry = self._get(download_id)
            self._stop_worker(download_id)
            self.db.delete_download(download_id)
            remove_file(run_archive(download_id))
            self._log(None, 'info', f'Removed "{entry["name"] or entry["title"] or entry["url"]}" '
                                    f'(downloaded files were kept)')
        self._wake.set()

    def move(self, download_id, where):
        """Change queue order; ``where`` is up, down, top, bottom or a zero-based index."""
        with self._lock:
            self._get(download_id)
            order = [d['id'] for d in self.db.get_all_downloads()]
            at = order.index(download_id)
            order.pop(at)
            target = {'up': at - 1, 'down': at + 1, 'top': 0, 'bottom': len(order)}.get(where, where)
            order.insert(min(max(int(target), 0), len(order)), download_id)
            self.db.reorder(order)

    def _queue_fresh(self, download_id, again=False, retry=True):
        """Back into the queue with a clean slate. ``again`` counts it as another check.
        ``retry`` also tries the videos again that didn't work out a short while ago."""
        fields = dict(status='queued', retry_count=0, proxy_rotations=0, timeouts=0, pass_with=None,
                      error_message=None, retry_at=None)
        if retry:
            fields['tried_with'] = None
        if again:
            fields['recheck_count'] = (self._get(download_id)['recheck_count'] or 0) + 1
        self.db.update_download(download_id, **fields)
        self._idle_since = None
        self._wake.set()

    # ---- commands for the whole queue -------------------------------------------------
    @property
    def held(self):
        return config.is_true(self.config.get('queue_held'))

    def set_held(self, held):
        """Hold or release the whole queue. Holding stops running lists at once."""
        with self._lock:
            if self.held == bool(held):
                return
            value = 'true' if held else 'false'
            self.db.set_config('queue_held', value)
            self.config = {**self.config, 'queue_held': value}
            if held:
                for download_id in list(self._workers):
                    self._stop_worker(download_id)
            self._log(None, 'info', 'Queue on hold' if held else 'Queue released')
        self._wake.set()
        self.on_change()

    # ---- what the UI shows --------------------------------------------------------------
    def snapshot(self):
        """Every list, described for the UI, in queue order."""
        rank = 0
        out = []
        for entry in self.db.get_all_downloads():
            item = self.describe(entry)
            if entry['status'] == 'queued' and not entry['skip']:
                rank += 1
                item['queue_rank'] = rank
            out.append(item)
        return out

    def describe(self, entry):
        cfg = self.config
        scanned = entry.get('v_total', 0) > 0
        done = entry['v_done'] if scanned else (entry['completed_videos'] or 0) + (entry['archived_videos'] or 0)
        folder = config.base_dir(entry, cfg)
        if config.uses_playlist_subfolder(entry) and entry['kind'] != 'channel' and entry['title']:
            folder = os.path.join(folder, local_library.sanitize_segment(entry['title']))
        return {
            'id': entry['id'], 'url': entry['url'], 'name': entry['name'], 'title': entry['title'],
            'label': entry['name'] or entry['title'] or entry['url'], 'kind': entry['kind'],
            'status': entry['status'], 'skip': bool(entry['skip']), 'queue_rank': None,
            'args': config.effective_args(entry, cfg), 'args_custom': entry['args'] is not None,
            'download_dir': entry['download_dir'], 'folder': folder, 'subfolder': entry['subfolder'],
            'archive': entry['archive'], 'recheck': bool(entry['recheck']), 'max_retries': entry['max_retries'],
            'total': entry['v_total'] if scanned else entry['total_videos'] or 0,
            'done': done, 'new': entry['completed_videos'] or 0, 'failed': entry['failed_videos'] or 0,
            'unavailable': entry['unavailable_videos'] or 0, 'preserved': entry.get('v_preserved', 0),
            'size_bytes': entry.get('size_bytes', 0), 'duration_seconds': entry.get('duration_seconds', 0),
            'last_run_at': entry['last_run_at'], 'last_download_at': entry['last_download_at'],
            'created_at': entry['created_at'], 'recheck_count': entry['recheck_count'] or 0,
            'retry_at': entry['retry_at'] if entry['status'] == 'rate_limited' else None,
            'timeouts': entry['timeouts'] if entry['status'] == 'rate_limited' else 0,
            'continues_with': entry['current_video'] if entry['status'] == 'rate_limited' else None,
            'error': entry['error_message'],
        }

    def live(self):
        """Second-by-second details of running lists, by id."""
        return {download_id: worker.live for download_id, worker in list(self._workers.items())
                if worker.is_alive()}

    def get_stats(self):
        return {**self.db.get_stats(), 'held': self.held, 'next_recheck_at': self.next_recheck_at,
                'engine_ready': self.engine.ready, 'proxy': self.proxies.status()}

    # ---- logging ----------------------------------------------------------------------------
    def _log(self, download_id, level, message, key=None):
        """Log a line and remember it across restarts (progress lines excepted)."""
        if key is None and level != 'debug':
            self.db.add_log(download_id, level, message)
        self._emit(download_id, level, message, key=key)

    def _emit(self, download_id, level, message, key=None, channel='queue'):
        if self.log_callback:
            self.log_callback(download_id, level, message, key=key, channel=channel)


def _can_change(entry):
    """Lists can get new videos at any time, but a single video that is downloaded is done."""
    return entry['kind'] != 'video' or entry['v_done'] < entry['v_total']


def _duration(seconds):
    if seconds % 60 or seconds < 60:
        return f'{seconds} seconds'
    minutes = seconds // 60
    return f'{minutes} minute{"s" if minutes != 1 else ""}'

