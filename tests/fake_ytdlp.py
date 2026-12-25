"""Stands in for yt-dlp in tests: same command line and output, no network.

The JSON file named by the FAKE_YTDLP environment variable says what each address
contains:

    {"https://site/list": {"title": "A list", "videos": [{"id": "a", "title": "First"}]}}

A list may have "error" (it can't be read), "download_error" (it can't be read when downloading), "exit" (it ends
with this code after the first video), "kind": "video" (it is a single video) or "raw" (printed as the listing, in
place of what the videos would give). A video may have "error", "warning", "filtered" (left out by the settings),
"live_status" or "pause" (seconds to really wait before it). Every call is recorded in "<file>.calls".

Lists and videos may also have "refuse": what the site says instead, one entry for each time it is asked:
"429" and "timeout" are errors, "warned" is a limit that only shows as a warning before an unspecific error,
"piece" hits a video in the middle, "page" the second page of a list, and anything else is an error with that text.
"""

import json
import os
import re
import sys
import time

SCENARIO = os.environ['FAKE_YTDLP']
VERSION = '2099.01.01'
FLAGS = {'--ignore-config', '--flat-playlist', '--dump-single-json', '--no-progress', '--progress', '--newline',
         '--no-quiet', '--force-overwrites', '--no-download-archive', '--abort-on-unavailable-fragments',
         '--break-on-existing', '--live-from-start'}
VALUES = {'--output', '--download-archive', '--cookies', '--proxy', '--color', '--encoding', '--progress-template',
          '--print', '--sleep-interval', '--max-sleep-interval', '-f', '--playlist-items', '-o', '--limit-rate',
          '--js-runtimes', '--max-downloads', '--merge-output-format'}


def say(line, to=sys.stdout):
    print(line, file=to, flush=True)


def parse(argv):
    options, urls, i = {}, [], 0
    while i < len(argv):
        if argv[i] == '--':
            urls = argv[i + 1:]
            break
        if argv[i] in FLAGS:
            options[argv[i]] = True
        elif argv[i] in VALUES:
            i += 1
            options[argv[i - 1]] = argv[i]
        else:
            say('Usage: yt-dlp [OPTIONS] URL [URL...]\n', sys.stderr)
            say(f'yt-dlp: error: no such option: {argv[i]}', sys.stderr)
            sys.exit(2)
        i += 1
    if options.get('--merge-output-format', 'mp4') not in ('mp4', 'mkv'):
        say(f'yt-dlp: error: invalid merge output format "{options["--merge-output-format"]}" given', sys.stderr)
        sys.exit(2)
    if not urls:
        say('Usage: yt-dlp [OPTIONS] URL [URL...]\n', sys.stderr)
        say('yt-dlp: error: You must provide at least one URL.', sys.stderr)
        sys.exit(2)
    return options, urls[0]


def refusal(name, item):
    """What the site answers this time instead of ``item``, or None."""
    if not item.get('refuse'):
        return None
    try:
        with open(f'{SCENARIO}.refused', encoding='utf-8') as f:
            counts = json.load(f)
    except FileNotFoundError:
        counts = {}
    nth = counts[name] = counts.get(name, 0) + 1
    with open(f'{SCENARIO}.refused', 'w', encoding='utf-8') as f:
        json.dump(counts, f)
    return item['refuse'][nth - 1] if nth <= len(item['refuse']) else None


ANSWERS = {'429': 'Unable to download API page: HTTP Error 429: Too Many Requests (caused by <HTTPError 429>)',
           'timeout': "Unable to download webpage: HTTPSConnectionPool(host='site', port=443): Read timed out."}


def video_info(video, number, playlist):
    return {'id': video['id'], 'title': video.get('title'), 'duration': video.get('duration', 60),
            'extractor_key': 'Site', 'webpage_url': f'https://site/watch?v={video["id"]}',
            'playlist_title': playlist.get('title') if playlist.get('kind') != 'video' else None,
            'playlist_index': number, 'n_entries': len(playlist['videos'])}


def listing(playlist, url):
    if 'raw' in playlist:
        return playlist['raw']
    infos = [video_info(v, n, playlist) for n, v in enumerate(playlist['videos'], 1)]
    if playlist.get('kind') == 'video':
        return infos[0]
    return {'_type': 'playlist', 'id': url[-6:], 'title': playlist.get('title'), 'webpage_url': url,
            'entries': [{'_type': 'url', 'ie_key': 'Site', 'id': i['id'], 'title': i['title'],
                         'url': i['webpage_url'], 'duration': i['duration'], 'live_status': v.get('live_status')}
                        for i, v in zip(infos, playlist['videos'])]}


def file_for(info, template):
    name = {'title': info['title'], 'id': info['id'], 'ext': 'mp4', 'playlist_title': info['playlist_title']}

    def fill(match):
        return next(str(name[key]) for key in match[1].split(',') if name.get(key)).replace('/', '\u29f8')
    return re.sub(r'%\(([\w,]+)\)s', fill, template).replace('%%', '%')


def progress_line(info, progress):
    video = {'id': info['id'], 'title': info['title'], 'vcodec': 'avc1', 'acodec': 'none'}
    return f'[MDL:P]{json.dumps(progress)} {json.dumps(video)}'


def download(playlist, options):
    archive, code, left = options.get('--download-archive'), 0, int(options.get('--max-downloads', -1))
    if playlist.get('download_error'):
        say(f'ERROR: [Site:list] {playlist["title"]}: {playlist["download_error"]}')
        return 1
    if playlist.get('kind') != 'video':
        say(f'[download] Downloading playlist: {playlist.get("title")}')
    for number, video in enumerate(playlist['videos'], 1):
        info = video_info(video, number, playlist)
        say(f'[download] Downloading item {number} of {len(playlist["videos"])}')
        archived = open(archive, encoding='utf-8').read().split('\n') if archive and os.path.exists(archive) else []
        if f'site {info["id"]}' in archived:
            say(f'[download] {info["id"]}: {info["title"]} has already been recorded in the archive')
            if '--break-on-existing' in options:
                return 101
            continue
        say(f'[Site] Extracting URL: {info["webpage_url"]}')
        refused = refusal(info['id'], video)
        if refused == 'warned':
            say(f'WARNING: [Site] {info["id"]}: Unable to download API page: HTTP Error 429: Too Many Requests')
            refused = 'Failed to extract any player response; please report this issue on  https://site/issues'
        if refused and refused != 'piece':
            say(f'ERROR: [Site] {info["id"]}: {ANSWERS.get(refused, refused)}')
            time.sleep(1)  # looking up the next video takes a moment, during which the app can react
            code = 1
            continue
        if video.get('warning'):
            say(f'WARNING: [Site] {info["id"]}: {video["warning"]}')
        if video.get('error'):
            say(f'ERROR: [Site] {info["id"]}: {video["error"]}')
            code = 1
            continue
        if video.get('filtered'):
            say(f'[download] {info["title"]} does not pass filter (!is_live), skipping ..')
            continue
        say(f'[MDL:B]{json.dumps(info)}')
        if refused == 'piece':
            for n in range(1, 11):
                say(f'[download] Got error: HTTP Error 429: Too Many Requests. Retrying fragment 5 ({n}/10)...')
            if '--abort-on-unavailable-fragments' in options:
                say('ERROR: \r[download] Got error: HTTP Error 429: Too Many Requests. Giving up after 10 retries')
                time.sleep(1)
                code = 1
                continue
            say('[download] fragment not found; Skipping fragment 5 ...')
        path = file_for(info, options.get('-o') or options['--output'])
        if os.path.exists(path) and '--force-overwrites' not in options:
            say(f'[download] {path} has already been downloaded')
            say(progress_line(info, {'status': 'finished', 'total_bytes': 1024}))
        else:
            say(f'[download] Destination: {path}')
            if '--sleep-interval' in options:
                say(f'[download] Sleeping {float(options["--sleep-interval"]):.2f} seconds ...')
            time.sleep(video.get('pause', 0))
            for done in (512, 1024):
                say(progress_line(info, {'status': 'finished' if done == 1024 else 'downloading',
                                         'downloaded_bytes': done, 'total_bytes': 1024, 'speed': 2048.0, 'eta': 1}))
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, 'wb') as f:
                f.write(b'x' * 1024)
            say(f'[Merger] Merging formats into "{path}"')
        say(f'[MDL:D]{json.dumps({**info, "filepath": path})}')
        if archive:
            with open(archive, 'a', encoding='utf-8') as f:
                f.write(f'site {info["id"]}\n')
        if 'exit' in playlist:
            return playlist['exit']
        left -= 1
        if left == 0:
            say('[download] Maximum number of downloads reached, stopping due to --max-downloads')
            return 101
    if playlist.get('kind') != 'video':
        say(f'[download] Finished downloading playlist: {playlist.get("title")}')
    return code


def main():
    argv = sys.argv[1:]
    with open(f'{SCENARIO}.calls', 'a', encoding='utf-8') as f:
        f.write(json.dumps(argv) + '\n')
    if '--version' in argv:
        say(VERSION)
        return 0
    options, url = parse(argv)
    with open(SCENARIO, encoding='utf-8') as f:
        playlist = json.load(f).get(url)
    if playlist is None:
        say(f'ERROR: [generic] Unsupported URL: {url}', sys.stderr)
        return 1
    if '--dump-single-json' in options:
        refused = refusal(url, playlist)
        if refused == 'page':
            say(f'ERROR: {url[-6:]} page 1: {ANSWERS["429"]}', sys.stderr)
            say(json.dumps(listing({**playlist, 'videos': playlist['videos'][:1]}, url)))
            return 1
        if refused or playlist.get('error'):
            say(f'ERROR: [Site] {ANSWERS.get(refused, refused) or playlist["error"]}', sys.stderr)
            return 1
        say(json.dumps(listing(playlist, url)))
        return 0
    return download(playlist, options)


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    sys.exit(main())
