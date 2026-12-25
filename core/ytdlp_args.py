"""Parsing and checking of yt-dlp command-line arguments typed into the UI.

Arguments are stored and shown exactly as typed and handed to yt-dlp as a real
argument vector (never through a shell). This module splits them, catches the
mistakes that would break the app, and picks the subset that also applies when a
playlist is only being scanned.

The two option tables are generated from yt-dlp's own parser. They only need to
know how many values each option takes; options newer than the tables still work
(see ``iter_options``) and are checked by yt-dlp itself.
"""

import shlex

FLAG_OPTIONS = frozenset('''
--S-force --abort-on-error --abort-on-unavailable-fragments --add-chapters --add-metadata
--all-formats --all-subs --allow-dynamic-mpd --allow-unplayable-formats --ap-list-mso
--audio-multistreams --bidi-workaround --break-on-existing --break-on-reject --break-per-input
--call-home --check-all-formats --check-formats --clean-info-json --clean-infojson --console-title
--continue --dump-json --dump-pages --dump-single-json --dump-user-agent --embed-chapters
--embed-info-json --embed-metadata --embed-subs --embed-thumbnail --enable-file-urls
--extract-audio --extractor-descriptions --flat-playlist --force-download-archive
--force-generic-extractor --force-ipv4 --force-ipv6 --force-keyframes-at-cuts --force-overwrites
--force-write-archive --force-write-download-archive --format-sort-force --format-sort-reset
--geo-bypass --get-comments --get-description --get-duration --get-filename --get-format --get-id
--get-thumbnail --get-title --get-url --help --hls-prefer-ffmpeg --hls-prefer-native
--hls-split-discontinuity --hls-use-mpegts --id --ignore-config --ignore-dynamic-mpd
--ignore-errors --ignore-no-formats-error --include-ads --keep-fragments --keep-video
--lazy-playlist --legacy-server-connect --list-extractors --list-formats --list-formats-as-table
--list-formats-old --list-impersonate-targets --list-subs --list-thumbnails --live-from-start
--load-pages --mark-watched --mtime --netrc --newline --no-abort-on-error
--no-abort-on-unavailable-fragments --no-add-chapters --no-add-metadata --no-allow-dynamic-mpd
--no-allow-unplayable-formats --no-audio-multistreams --no-batch-file --no-break-match-filters
--no-break-on-existing --no-break-per-input --no-cache-dir --no-call-home --no-check-certificates
--no-check-formats --no-clean-info-json --no-clean-infojson --no-colors --no-colours --no-config
--no-config-locations --no-continue --no-cookies --no-cookies-from-browser --no-download
--no-download-archive --no-embed-chapters --no-embed-info-json --no-embed-metadata --no-embed-subs
--no-embed-thumbnail --no-exec --no-exec-before-download --no-flat-playlist
--no-force-keyframes-at-cuts --no-force-overwrites --no-format-sort-force --no-geo-bypass
--no-get-comments --no-hls-split-discontinuity --no-hls-use-mpegts --no-ignore-dynamic-mpd
--no-ignore-errors --no-ignore-no-formats-error --no-include-ads --no-js-runtimes
--no-keep-fragments --no-keep-video --no-lazy-playlist --no-list-formats-as-table
--no-live-from-start --no-mark-watched --no-match-filters --no-mtime --no-overwrites --no-part
--no-playlist --no-playlist-reverse --no-plugin-dirs --no-post-overwrites --no-prefer-avconv
--no-prefer-ffmpeg --no-prefer-free-formats --no-progress --no-quiet --no-remote-components
--no-remove-chapters --no-resize-buffer --no-restrict-filenames --no-simulate
--no-skip-unavailable-fragments --no-split-chapters --no-split-tracks --no-sponskrub
--no-sponskrub-cut --no-sponskrub-force --no-sponsorblock --no-update --no-video-multistreams
--no-wait-for-video --no-warnings --no-windows-filenames --no-write-annotations
--no-write-auto-subs --no-write-automatic-subs --no-write-comments --no-write-description
--no-write-info-json --no-write-playlist-metafiles --no-write-srt --no-write-subs
--no-write-thumbnail --no-youtube-include-dash-manifest --no-youtube-include-hls-manifest
--no-youtube-skip-dash-manifest --no-youtube-skip-hls-manifest --part --playlist-random
--playlist-reverse --post-overwrites --prefer-avconv --prefer-ffmpeg --prefer-free-formats
--prefer-insecure --prefer-unsecure --print-json --print-traffic --progress --quiet
--resize-buffer --restrict-filenames --rm-cache-dir --simulate --skip-download
--skip-unavailable-fragments --split-chapters --split-tracks --sponskrub --sponskrub-cut
--sponskrub-force --test --update --verbose --version --video-multistreams --windows-filenames
--write-all-thumbnails --write-annotations --write-auto-subs --write-automatic-subs
--write-comments --write-description --write-desktop-link --write-info-json --write-link
--write-pages --write-playlist-metafiles --write-srt --write-subs --write-thumbnail
--write-url-link --write-webloc-link --xattr --xattr-set-filesize --xattrs --yes-overwrites
--yes-playlist --youtube-include-dash-manifest --youtube-include-hls-manifest
--youtube-print-sig-code --youtube-skip-dash-manifest --youtube-skip-hls-manifest -4 -6 -C -F -J
-U -c -e -g -h -i -j -k -n -q -s -v -w -x
'''.split())

VALUE_OPTIONS = frozenset('''
--add-headers --age-limit --ap-mso --ap-password --ap-username --audio-format --audio-quality
--autonumber-size --autonumber-start --batch-file --break-match-filters --buffer-size --cache-dir
--client-certificate --client-certificate-key --client-certificate-password
--cn-verification-proxy --color --compat-options --concat-playlist --concurrent-fragments
--config-locations --convert-sub --convert-subs --convert-subtitles --convert-thumbnails --cookies
--cookies-from-browser --date --dateafter --datebefore --default-search --download-archive
--download-sections --downloader --downloader-args --encoding --exec --exec-before-download
--external-downloader --external-downloader-args --extractor-args --extractor-retries
--ffmpeg-location --file-access-retries --fixup --format --format-sort --fragment-retries
--geo-bypass-country --geo-bypass-ip-block --geo-verification-proxy --http-chunk-size --ies
--impersonate --js-runtimes --limit-rate --load-info-json --match-filters --match-title
--max-downloads --max-filesize --max-sleep-interval --max-views --merge-output-format
--metadata-from-title --min-filesize --min-sleep-interval --min-views --netrc-cmd --netrc-location
--output --output-na-placeholder --parse-metadata --password --paths --playlist-end
--playlist-items --playlist-start --plugin-dirs --postprocessor-args --ppa --preset-alias --print
--progress-delta --progress-template --proxy --rate-limit --recode-video --referer --reject-title
--remote-components --remove-chapters --remux-video --retries --retry-sleep
--skip-playlist-after-errors --sleep-interval --sleep-requests --sleep-subtitles --socket-timeout
--source-address --sponskrub-args --sponskrub-location --sponsorblock-api
--sponsorblock-chapter-title --sponsorblock-mark --sponsorblock-remove --srt-langs --sub-format
--sub-langs --throttled-rate --trim-file-names --trim-filenames --twofactor --update-to
--use-extractors --use-postprocessor --user-agent --username --video-password --wait-for-video
--xff -2 -I -N -O -P -R -S -a -f -o -p -r -t -u
'''.split())

MULTI_VALUE_OPTIONS = {'--alias': 2, '--print-to-file': 2, '--replace-in-metadata': 3}
_KNOWN = FLAG_OPTIONS | VALUE_OPTIONS | MULTI_VALUE_OPTIONS.keys()

# Options that cannot work from inside a list, with the reason shown to the user.
_ENGINE = 'update the engine from the ENGINE panel instead'
_LISTING = 'it only prints information, so nothing would be downloaded'
_ONE_URL = 'add each address as its own list instead'
BLOCKED_OPTIONS = {
    **dict.fromkeys(('-U', '--update', '--update-to'), _ENGINE),
    **dict.fromkeys(('-a', '--batch-file'), _ONE_URL),
    **dict.fromkeys('''
-h --help --version --list-extractors --extractor-descriptions --dump-user-agent --ap-list-mso
--list-impersonate-targets -F --list-formats --list-subs --list-thumbnails -s --simulate
-j --dump-json -J --dump-single-json -g --get-url -e --get-title --get-id --get-thumbnail
--get-description --get-duration --get-filename --get-format
'''.split(), _LISTING),
    '--load-info-json': 'lists are always read from their address',
    '--alias': 'write the options out in full instead',
}

# Options that also matter while scanning: how to reach and log in to the site,
# and which part of the playlist to look at. Everything else (formats, sleeping,
# output, post-processing) only applies to the download itself.
SCAN_OPTIONS = frozenset("""
-I --playlist-items --playlist-start --playlist-end --match-filters
--no-playlist --yes-playlist --playlist-reverse --playlist-random --age-limit
--extractor-args --compat-options --config-locations --plugin-dirs --js-runtimes --no-js-runtimes
--remote-components --no-remote-components --enable-file-urls
--proxy --geo-verification-proxy --xff --source-address --impersonate --socket-timeout
-4 --force-ipv4 -6 --force-ipv6 --no-check-certificates --legacy-server-connect
--prefer-insecure --user-agent --referer --add-headers --extractor-retries --sleep-requests
--cookies --cookies-from-browser --no-cookies --no-cookies-from-browser
-u --username -p --password -2 --twofactor -n --netrc --netrc-location --netrc-cmd --video-password
--ap-mso --ap-username --ap-password --client-certificate --client-certificate-key
--client-certificate-password --live-from-start --no-live-from-start -v --verbose
""".split())


class ArgumentError(ValueError):
    """The argument text cannot be used; the message is meant for the user."""


def split_args(text):
    """Split argument text into tokens.

    Quotes group words as in a shell, but backslashes are ordinary characters so
    Windows paths can be pasted as they are.
    """
    lexer = shlex.shlex((text or '').replace('\r', ' ').replace('\n', ' '), posix=True)
    lexer.whitespace_split = True
    lexer.commenters = ''
    lexer.escape = ''
    try:
        return list(lexer)
    except ValueError:
        raise ArgumentError('A quote is opened but never closed.') from None


def join_args(tokens):
    """Inverse of split_args, for showing a command to the user."""
    out = []
    for token in tokens:
        token = str(token)
        if token and not any(c.isspace() or c in '"\'' for c in token):
            out.append(token)
        elif '"' not in token:
            out.append(f'"{token}"')
        elif "'" not in token:
            out.append(f"'{token}'")
        else:
            out.append('"' + token.replace('"', '"\'"\'"') + '"')
    return ' '.join(out)


def normalize_args(text):
    """Put pasted multi-line arguments on one line, leaving the text itself alone."""
    return ' '.join(line.strip() for line in (text or '').splitlines() if line.strip())


def _full_name(option):
    """yt-dlp accepts any unambiguous beginning of a long option, e.g. --match-filter."""
    if option in _KNOWN or not option.startswith('--'):
        return option
    matches = [name for name in _KNOWN if name.startswith(option)]
    return matches[0] if len(matches) == 1 else option


def _value_count(option):
    """How many values an option takes, or None for one the tables don't know."""
    if option in FLAG_OPTIONS:
        return 0
    if option in VALUE_OPTIONS:
        return 1
    return MULTI_VALUE_OPTIONS.get(option)


def iter_options(tokens):
    """Yield (option, [values], raw_tokens); option is None for a stray word.

    A word following an option this table doesn't know is assumed to be its value.
    """
    i = 0
    while i < len(tokens):
        token = tokens[i]
        start = i
        i += 1
        if len(token) < 2 or not token.startswith('-'):
            yield None, [token], [token]
            continue
        if token.startswith('--'):
            name, eq, inline = token.partition('=')
            option, values = _full_name(name), [inline] if eq else []
        else:
            option, inline = token[:2], token[2:]
            values = [inline] if inline and option not in FLAG_OPTIONS else []
        wanted = _value_count(option)
        if wanted is None:
            wanted = 1 if i < len(tokens) and not tokens[i].startswith('-') else 0
        while len(values) < wanted and i < len(tokens):
            values.append(tokens[i])
            i += 1
        yield option, values, tokens[start:i]


def has_option(tokens, *names):
    return any(option in names for option, _, _ in iter_options(tokens))


def option_value(tokens, *names):
    """Last value given for any of ``names``, or None."""
    found = None
    for option, values, _ in iter_options(tokens):
        if option in names and values:
            found = values[-1]
    return found


def check_args(text):
    """Return the tokens, or raise ArgumentError explaining what is wrong."""
    tokens = split_args(text)
    for option, values, _ in iter_options(tokens):
        if option is None:
            raise ArgumentError(
                f'"{values[0]}" does not belong to any option. Put quotes around values that contain spaces.')
        if option in BLOCKED_OPTIONS:
            raise ArgumentError(f'{option} can\'t be used here: {BLOCKED_OPTIONS[option]}.')
        wanted = _value_count(option) or 0
        if len(values) < wanted:
            raise ArgumentError(f'{option} needs {"a value" if wanted == 1 else f"{wanted} values"}.')
    if has_option(tokens, '-u', '--username') and not has_option(tokens, '-p', '--password'):
        raise ArgumentError('--username also needs --password; yt-dlp has nowhere to ask for it.')
    return tokens


def scan_args(tokens):
    """The subset of ``tokens`` that applies when only listing a playlist."""
    out = []
    for option, _, raw in iter_options(tokens):
        if option in SCAN_OPTIONS:
            out.extend(raw)
    return out
