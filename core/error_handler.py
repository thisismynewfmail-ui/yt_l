"""Classifies yt-dlp errors and decides what a failed run does next."""

import re

import config

# Signals that mean the *IP or session* is being throttled/flagged. Matched
# against a lower-cased message with typographic apostrophes flattened.
BOT_CHECK_SIGNALS = (
    'not a bot', 'unusual traffic', 'automated queries', "verify you're human",
    'verify you are human', 'captcha',
)
RATE_LIMIT_SIGNALS = (
    'http error 429', 'too many requests', 'rate limit', 'rate-limit', 'ratelimit',
    'please slow down', 'you are downloading too fast', 'http error 503', 'ip is likely being blocked',
)
# The site doesn't answer at all.
TIMEOUT_SIGNALS = (
    'timed out', 'timeouterror', 'http error 408', 'http error 504', 'http error 522', 'http error 524',
)
PROXY_SIGNALS = (
    'unable to connect to proxy', 'cannot connect to proxy', 'tunnel connection failed',
    'your proxy appears', 'proxyerror', 'wrong_version_number', 'socks server',
)
NETWORK_SIGNALS = (
    'http error 403', 'http error 5', 'connection reset', 'connection refused',
    'connection aborted', 'temporary failure in name resolution',
    'name or service not known', 'getaddrinfo failed', 'network is unreachable',
    'unable to connect', 'remote end closed connection', 'incompleteread',
)
# The video itself can't be had (right now, or without signing in). Nothing to
# do with the connection, so these never trigger retries or proxies.
UNAVAILABLE_SIGNALS = (
    'private video', 'video is private', 'video unavailable', 'video is unavailable',
    'video is not available', 'video has been removed', 'no longer available', 'account has been terminated',
    'members-only', 'members only', "channel's members", 'join this channel', 'confirm your age', 'age-restricted',
    'inappropriate for some users', 'in your country', 'from your location', 'copyright',
    'requires payment', 'purchase', 'premieres in', 'live event will begin', 'this live event has ended',
    'drm protected', 'http error 404', 'http error 410',
)
# The list can never work as entered; retrying is pointless.
FATAL_SIGNALS = (
    'unsupported url', 'is not a valid url', 'playlist does not exist', 'channel does not exist',
    'no suitable extractor', 'no such option', 'invalid format specification', 'failed to load cookies',
    'requested format is not available',
)

# The site doesn't let us through at the moment. That passes, so these are waited out
# (the "timeout wait" setting) for as long as it takes and never end in failure.
TIMEOUTS = ('rate_limit', 'timeout', 'bot_check')
# Cool-down after connection trouble when there is no fresh proxy to switch to.
BACKOFF_SCHEDULE = (300, 900, 1800)
# Pause before retrying on a fresh proxy: that IP isn't subject to the limit.
PROXY_SWITCH_DELAY = 20
# Fresh proxies to try before giving up on a list. Free proxies are flaky, so
# this is generous and tracked apart from the wait-it-out budget.
MAX_PROXY_ROTATIONS = 12
# Delay before retrying after an ordinary error.
RETRY_DELAY = 15


def classify(message):
    """Return bot_check | rate_limit | proxy | timeout | network | unavailable | fatal | other."""
    low = str(message).lower().replace('\u2019', "'")
    # Order matters: YouTube words its rate limit as "Video unavailable ... rate-limited".
    for kind, signals in (('bot_check', BOT_CHECK_SIGNALS), ('rate_limit', RATE_LIMIT_SIGNALS),
                          ('unavailable', UNAVAILABLE_SIGNALS), ('fatal', FATAL_SIGNALS),
                          ('proxy', PROXY_SIGNALS), ('timeout', TIMEOUT_SIGNALS), ('network', NETWORK_SIGNALS)):
        if any(s in low for s in signals):
            return kind
    return 'other'


def clean_message(message):
    """Trim yt-dlp's bug-report boilerplate off an error."""
    text = re.sub(r'^(?:ERROR:\s*)?(?:\[download\] Got error: )?', '', str(message).strip())
    text = re.split(r'\s*(?:;|\.)\s*please report this issue on|\s*\(caused by ', text, maxsplit=1)[0]
    return text.strip()


class ErrorHandler:
    """Turns a failed run into the list's next state.

    Cool-downs are stored as a ``retry_at`` time on the list and picked up by the
    dispatcher, so they survive a restart of the app.
    """

    def __init__(self, db, log, timeout_wait):
        self.db = db
        self._log = log
        self._timeout_wait = timeout_wait  # returns the current setting, in seconds

    def handle(self, download_id, message, kind, proxy_switched=False, progressed=False, video=None):
        """``proxy_switched``: already moved to a fresh proxy, so retry soon.
        ``progressed``: videos were saved this run, so the retry budget resets.
        ``video``: the title of the video it happened with, which is up next again."""
        entry = self.db.get_download(download_id)
        if not entry:
            return
        if kind == 'fatal':
            return self._fail(download_id, message)
        rotation = (0 if progressed else entry.get('proxy_rotations') or 0) + 1
        if kind in TIMEOUTS:
            return self._wait(entry, message, video, progressed,
                              rotation if proxy_switched and rotation <= MAX_PROXY_ROTATIONS else 0)
        if proxy_switched:
            if rotation > MAX_PROXY_ROTATIONS:
                return self._fail(download_id, f'Tried {MAX_PROXY_ROTATIONS} proxies, still blocked: {message}')
            return self._cool_down(
                download_id, message, PROXY_SWITCH_DELAY, f'proxy {rotation} of {MAX_PROXY_ROTATIONS}',
                proxy_rotations=rotation, retry_count=0)

        attempt = (0 if progressed else entry.get('retry_count') or 0) + 1
        limit = config.max_retries(entry)
        if attempt > limit:
            return self._fail(download_id, message)
        connection = kind in ('proxy', 'network')
        delay = BACKOFF_SCHEDULE[min(attempt, len(BACKOFF_SCHEDULE)) - 1] if connection else RETRY_DELAY
        self._cool_down(download_id, message, delay, f'attempt {attempt} of {limit}', retry_count=attempt)

    def _wait(self, entry, message, video, progressed, rotation):
        """Pause, then go on with the same video. ``rotation``: which fresh proxy is up next, if any."""
        timeouts = (0 if progressed else entry['timeouts']) + 1
        delay = PROXY_SWITCH_DELAY if rotation else self._timeout_wait()
        self.db.set_status(entry['id'], 'rate_limited', error_message=message, retry_at=self.db.now_iso(delay),
                           timeouts=timeouts, proxy_rotations=rotation, current_video=video)
        self._log(entry['id'], 'warning',
                  f'{message} -- waiting {delay} seconds, then continuing ' + (f'with "{video}"' if video else 'here')
                  + (f' (proxy {rotation} of {MAX_PROXY_ROTATIONS})' if rotation else '')
                  + (f' (timeout {timeouts} in a row)' if timeouts > 1 else ''))

    def _fail(self, download_id, message):
        self.db.set_status(download_id, 'failed', error_message=message, retry_at=None)
        self._log(download_id, 'error', f'Failed: {message}')

    def _cool_down(self, download_id, message, delay, note, **fields):
        self.db.set_status(download_id, 'rate_limited', error_message=message,
                           retry_at=self.db.now_iso(delay), **fields)
        self._log(download_id, 'warning', f'{message} -- trying again in {delay}s ({note})')
