"""Recognising yt-dlp's console output. The sample lines are real ones."""
import unittest

from core.output_parser import parse_line, strip_ansi


class ParseLineTest(unittest.TestCase):
    def test_lines_that_mean_something(self):
        for line, expected in (
            ('[youtube] Extracting URL: https://www.youtube.com/watch?v=BaW_jenozKc',
             ('opening', 'https://www.youtube.com/watch?v=BaW_jenozKc')),
            ('[download] Downloading item 3 of 120', ('item', (3, 120))),
            ('[download] Sleeping 412.38 seconds ...', ('sleep', 412.38)),
            ('[download] BaW_jenozKc: Some title has already been recorded in the archive',
             ('archived', 'BaW_jenozKc')),
            ('[download] C:\\Videos\\A title.f137.mp4 has already been downloaded', ('on_disk', None)),
            ('[download] Destination: C:\\Videos\\A title.f137.mp4', ('destination', 'C:\\Videos\\A title.f137.mp4')),
            ('[download] Finished downloading playlist: Mix',
             ('list_end', '[download] Finished downloading playlist: Mix')),
            ('[Merger] Merging formats into "A title.mp4"', ('processing', 'Merger')),
            ('[EmbedThumbnail] mutagen: Adding thumbnail to "A title.mp4"', ('processing', 'EmbedThumbnail')),
            ('[FixupM3u8] Fixing MPEG-TS in MP4 container of "A title.mp4"', ('processing', 'FixupM3u8')),
            ('WARNING: [youtube] Some formats may be missing', ('warning', '[youtube] Some formats may be missing')),
            ('ERROR: [youtube] abc123DEF-_: Video unavailable. This video is private',
             ('error', {'message': '[youtube] abc123DEF-_: Video unavailable. This video is private',
                        'video_id': 'abc123DEF-_'})),
            ('yt-dlp.exe: error: no such option: --nope',
             ('error', {'message': 'no such option: --nope', 'video_id': None})),
            ('[youtube] abc: Downloading webpage', ('text', '[youtube] abc: Downloading webpage')),
            ('', ('text', '')),
        ):
            self.assertEqual(parse_line(line), expected, line)

    def test_progress(self):
        event, data = parse_line('[MDL:P]{"status": "downloading", "downloaded_bytes": 10, "total_bytes": null, '
                                 '"total_bytes_estimate": 99.5, "speed": 5.5, "eta": 3} '
                                 '{"id": "x", "title": "Brackets } { and \\"quotes\\"", "vcodec": "avc1"}')
        self.assertEqual(event, 'progress')
        self.assertEqual((data['downloaded_bytes'], data['total_bytes_estimate']), (10, 99.5))
        self.assertEqual(data['info']['title'], 'Brackets } { and "quotes"')

    def test_before_and_saved(self):
        self.assertEqual(parse_line('[MDL:B]{"id": "x", "title": "T"}'), ('before', {'id': 'x', 'title': 'T'}))
        self.assertEqual(parse_line('[MDL:D]{"id": "x", "filepath": "C:\\\\v\\\\T.mp4"}'),
                         ('saved', {'id': 'x', 'filepath': 'C:\\v\\T.mp4'}))

    def test_damaged_lines_are_only_text(self):
        for line in ('[MDL:P]{"status": "down', '[MDL:P]{"status": "downloading"}', '[MDL:D]nonsense'):
            self.assertEqual(parse_line(line), ('text', line))

    def test_colours_are_removed(self):
        self.assertEqual(strip_ansi('\x1b[0;31mERROR:\x1b[0m gone'), 'ERROR: gone')


if __name__ == '__main__':
    unittest.main()
