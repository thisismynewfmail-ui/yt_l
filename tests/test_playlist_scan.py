"""Reading yt-dlp's listings and matching them with what is already downloaded."""
import unittest

from core import playlist_scan as S
from tests.helpers import AppCase


def flat(video_id, title, **more):
    return {'_type': 'url', 'ie_key': 'Youtube', 'id': video_id, 'title': title,
            'url': f'https://www.youtube.com/watch?v={video_id}', **more}


class ParseTest(unittest.TestCase):
    def test_single_video(self):
        scan = S.parse({'id': 'a', 'title': 'Alone', 'extractor_key': 'Youtube', 'duration': 9,
                        'webpage_url': 'https://youtu.be/a'})
        self.assertEqual((scan.title, scan.kind, len(scan.entries)), ('Alone', 'video', 1))
        self.assertIsNone(scan.entries[0]['folder'])
        self.assertEqual(S.archive_id(scan.entries[0]), 'youtube a')

    def test_playlist(self):
        scan = S.parse({'_type': 'playlist', 'id': 'PL', 'title': 'Mix', 'webpage_url': 'https://yt/playlist?list=PL',
                        'entries': [flat('a', 'One'), None, flat('b', '[Private video]'), flat('c', 'Three')]})
        self.assertEqual((scan.title, scan.kind), ('Mix', 'playlist'))
        self.assertEqual([(e['position'], e['video_key'], e['status'], e['folder']) for e in scan.entries],
                         [(1, 'a', 'pending', 'Mix'), (2, 'b', 'unavailable', 'Mix'), (3, 'c', 'pending', 'Mix')])

    def test_why_a_video_cannot_be_had_yet(self):
        scan = S.parse({'_type': 'playlist', 'title': 'Mix', 'entries': [
            flat('a', '[Deleted video]'), flat('b', 'Soon', live_status='is_upcoming', availability='subscriber_only'),
            flat('c', 'Members first', availability='subscriber_only'), flat('d', 'Over', live_status='was_live'),
            flat('e', 'Plain', availability='public')]})
        self.assertEqual([e['listed_as'] for e in scan.entries], ['gone', 'is_upcoming', 'subscriber_only', None, None])

    def test_channel_tabs_are_flattened(self):
        scan = S.parse({'_type': 'playlist', 'id': '@me', 'title': 'Me', 'webpage_url': 'https://www.youtube.com/@me',
                        'entries': [
                            {'_type': 'playlist', 'title': 'Me - Videos', 'entries': [flat('a', 'One')]},
                            {'_type': 'playlist', 'title': 'Me - Shorts', 'entries': [flat('b', 'Two')]}]})
        self.assertEqual(scan.kind, 'channel')
        self.assertEqual([(e['video_key'], e['folder']) for e in scan.entries],
                         [('a', 'Me - Videos'), ('b', 'Me - Shorts')])

    def test_lists_inside_a_list_are_reported_then_merged(self):
        inner = 'https://www.youtube.com/playlist?list=IN'
        scan = S.parse({'_type': 'playlist', 'title': 'Me - Playlists', 'entries': [
            {'_type': 'url', 'ie_key': 'YoutubeTab', 'url': inner, 'title': 'Inner'}]})
        self.assertEqual((scan.sublists, scan.entries), ([inner], []))
        S.merge(scan, [S.parse({'_type': 'playlist', 'title': 'Inner', 'entries': [flat('a', 'One')]})])
        self.assertEqual([(e['position'], e['video_key'], e['folder']) for e in scan.entries], [(1, 'a', 'Inner')])

    def test_entries_without_an_id_still_get_a_key(self):
        scan = S.parse({'_type': 'playlist', 'title': 'Feed', 'entries': [{'title': None}, {'url': 'https://x/1.mp4'}]})
        self.assertEqual([e['video_key'] for e in scan.entries], ['#1', 'https://x/1.mp4'])
        self.assertIsNone(S.archive_id(scan.entries[0]))


class FindExistingTest(AppCase):
    def test_by_archive_and_by_title(self):
        self.write('downloads/Second.mp4')
        videos = [{'video_key': k, 'title': t, 'extractor': 'Youtube'}
                  for k, t in (('a', 'First'), ('b', 'Second'), ('c', 'Third'))]
        found = list(S.find_existing(videos, {'youtube a'}, lambda v: self.out))
        self.assertEqual([(v['video_key'], bool(path), by_title) for v, path, by_title in found],
                         [('a', False, False), ('b', True, True)])

    def test_unknown_folder_leaves_the_archive_as_the_only_evidence(self):
        self.write('downloads/Second.mp4')
        videos = [{'video_key': 'b', 'title': 'Second', 'extractor': 'Youtube'}]
        self.assertEqual(list(S.find_existing(videos, set(), lambda v: None)), [])

    def test_archive_file(self):
        path = self.path('archive.txt')
        self.assertEqual(S.read_archive(path), set())
        S.append_archive(path, ['youtube a', 'youtube b'])
        self.assertEqual(S.read_archive(path), {'youtube a', 'youtube b'})


if __name__ == '__main__':
    unittest.main()
