"""Processes one list: scans it, then downloads whatever is missing."""

import os
import threading
import time

import config
from core import playlist_scan
from core.error_handler import classify, clean_message
from core.output_parser import parse_line, strip_ansi
from core.proxy_manager import mask_proxy
from core.ytdlp_job import Job, RunFailed, Stopped, list_failure_kind, remove_file

DATA_DIR = os.path.join(config.BASE_DIR, 'data')
# Different videos failing to connect in a row before the connection is blamed.
MAX_NETWORK_FAILURES = 3
# Nested lists (e.g. a channel's playlists page) followed per scan.
MAX_SUBLISTS = 100
# Errors that no other video would get past either.
BLOCKING = ('bot_check', 'rate_limit', 'proxy')
# Videos that are gone, left out by the settings or keep failing are asked for again
# after this many seconds. Lists are checked every few minutes; asking for each of
# these every time would soon get us blocked.
RETRY_AFTER = 24 * 3600


class DownloadWorker(threading.Thread):
    """One pass over one list.

    Whoever calls ``stop()`` owns the list's status from then on; the worker only
    writes a status when it reached an outcome by itself.
    """

    def __init__(self, download_id, cfg, engine, proxies, errors, db, log):
        super().__init__(daemon=True, name=f'list-{download_id}')
        self.download_id = download_id
        self.cfg = cfg
        self.engine = engine
        self.proxies = proxies
        self.errors = errors
        self.db = db
        self._log_callback = log
        # What is happening this second; replaced, never modified, so it can be
        # read from other threads.
        self.live = {'stage': 'scanning', 'started_at': time.time()}
        self._stop_event = threading.Event()
        self._job = None
        self._saved = 0
        self._unreachable = []  # videos of this run that failed to connect

    # ---- control -------------------------------------------------------------
    def stop(self):
        """End the run now, even in the middle of a pause between videos."""
        self._stop_event.set()
        if self._job:
            self._job.stop()

    @property
    def stopping(self):
        return self._stop_event.is_set()

    def run(self):
        try:
            self._run()
        except Stopped:
            pass
        except RunFailed as e:
            self._handle_failure(str(e), e.kind)
        except Exception as e:  # a bug or a disk problem: show it, don't lose the list
            self._handle_failure(f'{type(e).__name__}: {e}', 'other')

    # ---- the pass --------------------------------------------------------------
    def _run(self):
        entry = self._entry()
        self._job = Job(config.effective_args(entry, self.cfg), self.cfg, self.engine, self._log,
                        proxy=self.proxies.get_proxy())
        if self.stopping:
            raise Stopped
        self._log('info', f'Checking {entry["url"]}')
        if self._job.proxy:
            self._log('info', f'Using proxy {mask_proxy(self._job.proxy)}')

        settings, before = config.run_fingerprint(entry, self.cfg), entry['tried_with'] or ''
        self._trying_with = f'{settings} {config.surroundings_fingerprint(self.engine, self.cfg)}'
        if before != self._trying_with:
            # Asked for by hand, or the settings or yt-dlp changed: everything is worth another try.
            self.db.forget_retries(self.download_id)
        # The option to overwrite files means once, not at every check from now on.
        overwrite = self._job.overwrites and not before.startswith(settings)

        session_archive = os.path.join(DATA_DIR, f'session-{self.download_id}.txt')
        remove_file(session_archive)
        try:
            entry = self._scan(entry)
            self._archive = self._job.archive_file(entry, session_archive, overwrite)
            entry = self._match_existing(entry)
            if self._due() or overwrite:
                self._set_status('downloading')
                self._download(self._entry())
            elif not _have(entry) and (failed := [v for v in self._missing() if v['status'] == 'failed']):
                raise RunFailed(failed[-1]['error'], 'fatal')  # still as it was
        finally:
            remove_file(session_archive)
        self._finish()

    def _entry(self):
        entry = self.db.get_download(self.download_id)
        if not entry or self.stopping:
            raise Stopped
        return entry

    def _missing(self):
        return [v for v in self.db.get_videos(self.download_id)
                if v['listed'] and v['status'] in ('pending', 'failed')]

    def _due(self):
        """The missing videos that are worth asking for now."""
        now = self.db.now_iso()
        return [v for v in self._missing() if (v['retry_at'] or '') <= now]

    # ---- step 1: what is in the list ---------------------------------------------
    def _scan(self, entry):
        self._set_live(stage='scanning')
        scan = playlist_scan.parse(self._job.fetch_listing(entry['url']))
        if scan.sublists:
            self._scan_sublists(scan)

        if scan.entries:
            self.db.sync_videos(self.download_id, scan.entries)
        elif any(v['listed'] for v in self.db.get_videos(self.download_id)):
            # Never let an empty answer wipe what we know about the list.
            self._log('warning', 'The site returned an empty list; keeping the previous contents')
        else:
            self.db.update_download(self.download_id, title=scan.title, kind=scan.kind)
            raise RunFailed('The list is empty, or none of its videos are visible.', 'fatal')
        self.db.update_download(self.download_id, title=scan.title or entry['title'], kind=scan.kind)
        self.db.refresh_counts(self.download_id)
        return self._entry()

    def _scan_sublists(self, scan):
        chosen = scan.sublists[:MAX_SUBLISTS]
        if len(scan.sublists) > MAX_SUBLISTS:
            self._log('warning', f'{len(scan.sublists)} lists inside this one; '
                                 f'only the first {MAX_SUBLISTS} are counted')
        found = []
        for n, url in enumerate(chosen, 1):
            self._set_live(stage='scanning', item=n, items=len(chosen))
            try:
                found.append(playlist_scan.parse(self._job.fetch_listing(url)))
            except RunFailed as e:
                if e.kind in BLOCKING:
                    raise
                self._log('warning', f'Could not read {url}: {e}')
        playlist_scan.merge(scan, found)

    # ---- step 2: what do we have already --------------------------------------------
    def _match_existing(self, entry):
        """Mark videos we already have, by yt-dlp's archive and by title on disk."""
        videos = [v for v in self.db.get_videos(self.download_id) if v['listed']]
        archived_ids = playlist_scan.read_archive(self._archive) if self._archive else set()
        unknown_folder = config.overrides_output(entry, self.cfg)
        folders = {}

        def folder_of(video):
            if unknown_folder:
                return None
            title = video['folder']
            if title not in folders:
                folders[title] = config.get_media_dir(entry, self.cfg, playlist_title=title)
            return folders[title]

        found, unrecorded, updates = set(), [], []
        for video, path, by_title in playlist_scan.find_existing(videos, archived_ids, folder_of):
            found.add(video['id'])
            values = {} if video['status'] == 'done' else {'status': 'done', 'error': None}
            if path and path != video['filepath']:
                values.update(filepath=path, filesize=_size(path))
            if values:
                updates.append((video['id'], values))
            if by_title:
                unrecorded.append(video)
        for video in videos:
            if video['status'] == 'done' and video['id'] not in found:
                if video['filepath'] and os.path.isfile(video['filepath']):
                    unrecorded.append(video)
                else:
                    updates.append((video['id'], {'status': 'pending', 'filepath': None, 'filesize': None,
                                                  'retry_count': 0, 'retry_at': None}))
        self.db.update_videos(updates)

        # Tell yt-dlp about files it has no record of, so it skips them too.
        ids = [i for i in map(playlist_scan.archive_id, unrecorded) if i and i not in archived_ids]
        if ids and self._archive:
            os.makedirs(os.path.dirname(self._archive), exist_ok=True)
            playlist_scan.append_archive(self._archive, ids)
            self._log('info', f'{len(ids)} video(s) recognised by title in the download folder')

        self.db.refresh_counts(self.download_id)
        entry = self._entry()
        now = self.db.now_iso()
        later = sum((v['retry_at'] or '') > now for v in self.db.get_videos(self.download_id)
                    if v['listed'] and v['status'] != 'done')
        self._log('info', f'Found "{entry["title"]}": {entry["total_videos"]} video(s), {_have(entry)} already '
                          f'downloaded, {len(self._due())} to get' + (f', {later} left for later' if later else ''))
        return entry

    # ---- step 3: download what is missing ----------------------------------------------
    def _download(self, entry):
        self._videos = {v['video_key']: v for v in self.db.get_videos(self.download_id)}
        self._by_url = {v['url']: v for v in self._videos.values() if v['url']}
        self._current = None         # row of the video being worked on
        self._on_disk = False        # yt-dlp found its file already there
        self._failure = None         # RunFailed to raise once the process has ended
        self._errors = 0
        self._last_error = None      # leaving out videos that are gone
        self._stray_error = None     # one that isn't about a particular video
        self._saw_all = entry['kind'] == 'video'  # yt-dlp got to the end of the list
        self._max_retries = config.max_retries(entry)
        self._network_failures = 0
        self._last_progress = 0.0
        os.makedirs(config.base_dir(entry, self.cfg), exist_ok=True)
        self._set_live(stage='starting')

        code = self._job.spawn(self._job.download_args(entry, self._archive), self._follow)
        self.db.refresh_counts(self.download_id)
        if self._failure:
            raise self._failure
        self._judge(code)

    def _judge(self, code):
        """What yt-dlp's exit code means for the list."""
        if code == 2:
            raise RunFailed(clean_message(self._last_error or 'yt-dlp did not accept the arguments'), 'fatal')
        # 101 = ended by the user's own --max-downloads or --break-on-existing, 1 = with errors.
        if code not in (0, 1, 101) or (code == 1 and not self._errors):
            raise RunFailed(f'yt-dlp stopped with exit code {code}', 'other')

        saw_all = code == 0 or self._saw_all
        if saw_all and not self._stray_error:
            # Whatever is left now is left out by the settings (filters, --playlist-items, ...).
            later = self.db.now_iso(RETRY_AFTER)
            self.db.update_videos([(v['id'], {'retry_at': later}) for v in self._missing() if v['status'] == 'pending'])
        if saw_all or code == 101:
            self.db.update_download(self.download_id, tried_with=self._trying_with)

        # Videos that are gone don't make the list a failure, even if that is all of them.
        message = None
        if not saw_all and self._stray_error:
            message = self._stray_error
        elif code == 1 and self._last_error and self._missing() and not _have(self._entry()):
            message = self._last_error
        if message:
            raise RunFailed(clean_message(message), list_failure_kind(message))

    def _follow(self, process):
        for line in process.lines():
            if self.stopping:
                break  # what a dying process prints says nothing about the videos
            event, data = parse_line(strip_ansi(line))
            handler = getattr(self, f'_on_{event}', None)
            if handler:
                handler(data)
            elif line.strip():
                self._log('debug', line)
            if self._failure:
                process.stop()
                break
        return process.wait()

    def _on_item(self, data):
        self._current = None
        self._saw_all = False
        self._set_live(stage='checking', item=data[0], items=data[1])
        self._log('debug', f'[download] Downloading item {data[0]} of {data[1]}')

    def _on_list_end(self, line):
        """The end of the list, or of one inside it; then another item follows."""
        self._saw_all = True
        self._log('debug', line)

    def _on_opening(self, url):
        """yt-dlp is about to look up an address: usually the next video."""
        self._log('debug', f'Extracting URL: {url}')
        self._current = self._by_url.get(url)
        if self._current:
            self._set_live(stage='checking', title=self._current['title'], video_key=self._current['video_key'],
                           item=self.live.get('item'), items=self.live.get('items'))

    def _on_before(self, info):
        """yt-dlp has picked a video and is about to download it."""
        self._on_disk = False
        self._current = self._find_video(info)
        if info.get('title') and not self._current['title']:
            self._update_current(title=info['title'])
        self._set_live(stage='starting', title=info.get('title'), video_key=self._current['video_key'],
                       item=self.live.get('item'), items=self.live.get('items'))
        self._log('info', f'[download] {info.get("title")}')

    def _on_sleep(self, seconds):
        self._set_live(keep=True, stage='sleeping', sleep_until=time.time() + seconds, sleep_total=seconds)
        self._log('info', f'[download] Sleeping {seconds:.0f} seconds ...')

    def _on_progress(self, p):
        if self._on_disk and p.get('downloaded_bytes') is None:
            return  # yt-dlp reports a file it found complete as "finished"
        now = time.monotonic()
        finished = p.get('status') == 'finished'
        if not finished and now - self._last_progress < 0.25:
            return
        self._last_progress = now
        self._on_disk = False
        info = p['info']
        has_video, has_audio = (info.get(k) not in (None, 'none') for k in ('vcodec', 'acodec'))
        stage = 'audio' if has_audio and not has_video else 'video' if has_video and not has_audio else 'media'
        total = p.get('total_bytes') or p.get('total_bytes_estimate') or 0
        done = p.get('downloaded_bytes') or 0
        percent = 100.0 if finished else min(done / total * 100, 100) if total else None
        if percent is not None and stage == self.live['stage']:
            percent = max(percent, self.live.get('percent') or 0)  # size estimates wobble
        title = info.get('title')
        self._set_live(keep=True, stage=stage, title=title, percent=percent, done=done, total=total,
                       speed=None if finished else p.get('speed'), eta=None if finished else p.get('eta'))
        shown = f'{percent:.1f}%' if percent is not None else f'{done / 1048576:.2f}MiB'
        size = f' of {total / 1048576:.2f}MiB' if total else ''
        speed = f' at {p["speed"] / 1048576:.2f}MiB/s' if p.get('speed') else ''
        self._log('debug', f'[download] {title} ({stage}): {shown}{size}{speed}',
                  key=f'dl-{self.download_id}-{info.get("id")}-{stage}')

    def _on_processing(self, step):
        if step == 'MoveFiles':
            return
        self._on_disk = False
        self._set_live(keep=True, stage='merging' if step == 'Merger' else 'processing')
        self._log('debug', '[Merger] Joining video and audio' if step == 'Merger' else f'[{step}]')

    def _on_on_disk(self, _):
        self._on_disk = True

    def _on_saved(self, info):
        self._current = self._find_video(info)
        path = info.get('filepath')
        now = self.db.now_iso()
        fresh = not self._on_disk
        if fresh and not self._saved:
            # "New" means saved during the latest pass that saved anything.
            self.db.clear_new(self.download_id)
        values = {'status': 'done', 'is_new': int(fresh), 'error': None, 'filepath': path, 'filesize': _size(path),
                  'title': self._current['title'] or info.get('title'),
                  'duration': self._current['duration'] or info.get('duration')}
        if fresh:
            values['downloaded_at'] = now
        self._update_current(**values)
        self._network_failures = 0
        if fresh:
            self._saved += 1
            self.db.update_download(self.download_id, last_download_at=now)
            if self._job.proxy:
                self.proxies.report_success(self._job.proxy)
        self.db.refresh_counts(self.download_id)
        self._log('success', f'Saved: {info.get("title")}' if fresh else f'Already in the folder: {info.get("title")}')
        self._current = None
        self._set_live(stage='checking', item=self.live.get('item'), items=self.live.get('items'))

    def _on_archived(self, video_key):
        video = self._videos.get(video_key)
        if video and video['status'] != 'done':
            self._current = video
            self._update_current(status='done', error=None)
            self._current = None
            self.db.refresh_counts(self.download_id)

    def _on_warning(self, message):
        self._log('warning', message)

    def _on_error(self, data):
        """One video failed, or the whole run did."""
        message, kind = clean_message(data['message']), classify(data['message'])
        self._errors += 1
        if kind != 'unavailable':
            self._last_error = data['message']
        self._log('error', message)
        if kind in BLOCKING:
            self._failure = RunFailed(message, kind)
            return
        video = self._videos.get(data['video_id']) or self._current
        if not video:
            self._stray_error = data['message']
            return
        self._current = video
        gone, tries = kind == 'unavailable', video['retry_count'] + 1
        self._update_current(status='unavailable' if gone else 'failed', error=message, retry_count=tries,
                             retry_at=self.db.now_iso(RETRY_AFTER) if gone or tries > self._max_retries else None)
        self._current = None
        self.db.refresh_counts(self.download_id)
        if kind == 'network':
            self._unreachable.append(video)
            self._network_failures += 1
            if self._network_failures >= MAX_NETWORK_FAILURES:
                self._failure = RunFailed(message, kind)

    def _find_video(self, info):
        """The row for a video yt-dlp is talking about; added if the scan missed it."""
        key = str(info.get('id') or info.get('webpage_url') or info.get('title'))
        # Some feeds only reveal IDs once a video is opened, hence the fallbacks.
        video = self._videos.get(key) or self._by_url.get(info.get('webpage_url')) or self._current
        if video is None:
            position = max((v['position'] for v in self._videos.values()), default=0) + 1
            self.db.insert_video(self.download_id, video_key=key, position=position, title=info.get('title'),
                                 extractor=info.get('extractor_key'), url=info.get('webpage_url'),
                                 duration=info.get('duration'))
            video = next(v for v in self.db.get_videos(self.download_id) if v['video_key'] == key)
            self._videos[key] = video
        return video

    def _update_current(self, **values):
        self._current.update(values)
        self.db.update_video(self._current['id'], **values)

    # ---- outcomes -----------------------------------------------------------------------
    def _finish(self):
        entry = self._entry()
        reason = None
        if entry['unavailable_videos'] and entry['unavailable_videos'] == entry['total_videos']:
            # Nothing can be downloaded; the last video's reason usually stands for all.
            reason = next((v['error'] for v in reversed(self.db.get_videos(self.download_id)) if v['error']), None)
        self._set_status('completed', error_message=reason, last_run_at=self.db.now_iso(),
                         retry_count=0, proxy_rotations=0, retry_at=None)
        summary = f'{self._saved} new, {_have(entry) - self._saved} already had'
        if entry['failed_videos']:
            summary += f', {entry["failed_videos"]} failed'
        if entry['unavailable_videos']:
            summary += f', {entry["unavailable_videos"]} unavailable'
        self._log('success', f'Finished "{entry["name"] or entry["title"]}": {summary}')

    def _handle_failure(self, message, kind):
        if self.stopping:
            return
        if kind == 'network':
            # The connection is to blame, so this try doesn't count against the videos.
            self.db.update_videos([(v['id'], {'retry_count': v['retry_count'] - 1, 'retry_at': None})
                                   for v in self._unreachable])
        job, switched = self._job, False
        if job and kind in (*BLOCKING, 'network') and not job.brings_own_proxy:
            # A flagged address or a dead proxy is worthless from here on.
            switched = self.proxies.trigger(kind.replace('_', ' '), failed_proxy=job.proxy,
                                            hard=kind in ('bot_check', 'proxy')) is not None
        if not self.stopping:
            self.errors.handle(self.download_id, message, kind, proxy_switched=switched,
                               progressed=self._saved > 0)

    # ---- plumbing --------------------------------------------------------------------------
    def _set_status(self, status, **extra):
        if not self.stopping:
            self.db.set_status(self.download_id, status, **extra)

    def _set_live(self, keep=False, **values):
        """Replace the live details or, with ``keep``, update them."""
        base = dict(self.live) if keep else {'started_at': self.live['started_at']}
        if values['stage'] != 'sleeping':
            base.pop('sleep_until', None)
            base.pop('sleep_total', None)
        if values['stage'] in ('sleeping', 'merging', 'processing'):
            for name in ('percent', 'done', 'total', 'speed', 'eta'):
                base.pop(name, None)
        self.live = {**base, **values}

    def _log(self, level, message, key=None):
        self._log_callback(self.download_id, level, message, key=key)


def _have(entry):
    """How many of the list's videos are downloaded."""
    return (entry['completed_videos'] or 0) + (entry['archived_videos'] or 0)


def _size(path):
    try:
        return os.path.getsize(path)
    except (OSError, TypeError):
        return None
