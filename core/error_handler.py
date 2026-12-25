"""Classifies yt-dlp errors and decides what a failed run does next."""

import re
from datetime import datetime, timedelta, timezone

# Signals that mean the *IP or session* is being throttled/flagged. Matched
# against a lower-cased message with typographic apostrophes flattened.
BOT_CHECK_SIGNALS = (
    'not a bot', 'unusual traffic', 'automated queries', "verify you're human",
    'verify you are human', 'captcha',
)
RATE_LIMIT_SIGNALS = (
    'http error 429', 'too many requests', 'rate limit', 'rate-limit', 'ratelimit',
    'please slow down', 'you are downloading too fast',
)
PROXY_SIGNALS = (
    'unable to connect to proxy', 'cannot connect to proxy', 'tunnel connection failed',
    'your proxy appears', 'proxyerror', 'wrong_version_number', 'socks server',
)
NETWORK_SIGNALS = (
    'http error 403', 'http error 5', 'connection reset', 'connection refused',
    'connection aborted', 'timed out', 'temporary failure in name resolution',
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

# Cool-down used when there is no fresh proxy to switch to.
BACKOFF_SCHEDULE = (300, 900, 1800)
# Pause before retrying on a fresh proxy: that IP isn't subject to the limit.
PROXY_SWITCH_DELAY = 20
# Fresh proxies to try before giving up on a list. Free proxies are flaky, so
# this is generous and tracked apart from the wait-it-out budget.
MAX_PROXY_ROTATIONS = 12
# Delay before retrying after an ordinary error.
RETRY_DELAY = 15


def classify(message):
    """Return bot_check | rate_limit | proxy | network | unavailable | fatal | other."""
    low = str(message).lower().replace('\u2019', "'")
    # Order matters: YouTube words its rate limit as "Video unavailable ... rate-limited".
    for kind, signals in (('bot_check', BOT_CHECK_SIGNALS), ('rate_limit', RATE_LIMIT_SIGNALS),
                          ('unavailable', UNAVAILABLE_SIGNALS), ('fatal', FATAL_SIGNALS),
                          ('proxy', PROXY_SIGNALS), ('network', NETWORK_SIGNALS)):
        if any(s in low for s in signals):
            return kind
    return 'other'


def clean_message(message):
    """Trim yt-dlp's bug-report boilerplate off an error."""
    text = re.sub(r'^ERROR:\s*', '', str(message).strip())
    text = re.split(r'\s*(?:;|\.)\s*please report this issue on|\s*\(caused by ', text, maxsplit=1)[0]
    return text.strip()


class ErrorHandler:
    """Turns a failed run into the list's next state.

    Cool-downs are stored as a ``retry_at`` time on the list and picked up by the
    dispatcher, so they survive a restart of the app.
    """

    def __init__(self, db, log):
        self.db = db
        self._log = log

    def handle(self, download_id, message, kind, proxy_switched=False, progressed=False):
        """``proxy_switched``: already moved to a fresh proxy, so retry soon.
        ``progressed``: videos were saved this run, so the retry budget resets."""
        entry = self.db.get_download(download_id)
        if not entry:
            return
        if kind == 'fatal':
            return self._fail(download_id, message)
        if proxy_switched:
            rotation = (0 if progressed else entry.get('proxy_rotations') or 0) + 1
            if rotation > MAX_PROXY_ROTATIONS:
                return self._fail(download_id, f'Tried {MAX_PROXY_ROTATIONS} proxies, still blocked: {message}')
            return self._cool_down(
                download_id, message, PROXY_SWITCH_DELAY, f'proxy {rotation} of {MAX_PROXY_ROTATIONS}',
                proxy_rotations=rotation, retry_count=0)

        attempt = (0 if progressed else entry.get('retry_count') or 0) + 1
        limit = entry.get('max_retries')
        limit = 3 if limit is None else limit
        if attempt > limit:
            return self._fail(download_id, message)
        blocked = kind in ('bot_check', 'rate_limit', 'proxy', 'network')
        delay = BACKOFF_SCHEDULE[min(attempt, len(BACKOFF_SCHEDULE)) - 1] if blocked else RETRY_DELAY
        self._cool_down(download_id, message, delay, f'attempt {attempt} of {limit}', retry_count=attempt)

    def _fail(self, download_id, message):
        self.db.set_status(download_id, 'failed', error_message=message, retry_at=None)
        self._log(download_id, 'error', f'Failed: {message}')

    def _cool_down(self, download_id, message, delay, note, **fields):
        retry_at = datetime.now(timezone.utc) + timedelta(seconds=delay)
        self.db.set_status(download_id, 'rate_limited', error_message=message,
                           retry_at=retry_at.strftime('%Y-%m-%dT%H:%M:%SZ'), **fields)
        self._log(download_id, 'warning', f'{message} -- trying again in {delay}s ({note})')
