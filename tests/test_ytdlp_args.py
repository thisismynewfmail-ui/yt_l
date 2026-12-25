"""Splitting, checking and selecting yt-dlp arguments typed by the user."""
import importlib.util
import unittest

import config
from core import ytdlp_args as A

FORMAT = 'bestvideo[height<=720][ext=mp4][vcodec^=avc]+bestaudio[ext=m4a]/bestvideo[height<=720]+bestaudio'


class SplitTest(unittest.TestCase):
    def test_default_arguments(self):
        self.assertEqual(A.check_args(config.DEFAULT_ARGS),
                         ['--sleep-interval', '240', '--max-sleep-interval', '620', '-f', FORMAT])

    def test_windows_paths_keep_their_backslashes(self):
        self.assertEqual(A.split_args(r'--cookies C:\Users\me\new\cookies.txt'),
                         ['--cookies', r'C:\Users\me\new\cookies.txt'])
        self.assertEqual(A.split_args(r'-o "D:\My Videos\%(title)s.%(ext)s" -q'),
                         ['-o', r'D:\My Videos\%(title)s.%(ext)s', '-q'])

    def test_hash_is_not_a_comment(self):
        self.assertEqual(A.split_args('--referer https://a.b/#top -v'), ['--referer', 'https://a.b/#top', '-v'])

    def test_pasted_lines_become_one(self):
        self.assertEqual(A.normalize_args('  -f best\r\n\n  --limit-rate 2M  '), '-f best --limit-rate 2M')

    def test_shown_command_splits_back_into_the_same_arguments(self):
        for tokens in (['-f', FORMAT], ['-o', r'C:\a b\%(title)s'], ['--exec', 'echo "hi"'],
                       ['--exec', '''echo "it's"'''], ['--referer', '']):
            self.assertEqual(A.split_args(A.join_args(tokens)), tokens)

    def test_option_spellings(self):
        def options(text):
            return [(o, v) for o, v, _ in A.iter_options(A.split_args(text))]
        self.assertEqual(options('-fbest --format=worst -N 4 -q'),
                         [('-f', ['best']), ('--format', ['worst']), ('-N', ['4']), ('-q', [])])
        self.assertEqual(options('--replace-in-metadata title a b --write-thumbnail -v'),
                         [('--replace-in-metadata', ['title', 'a', 'b']), ('--write-thumbnail', []), ('-v', [])])
        # Any unambiguous beginning of a long option will do.
        self.assertEqual(options('--no-check-certificate --match-filter "duration<60" -v'),
                         [('--no-check-certificates', []), ('--match-filters', ['duration<60']), ('-v', [])])
        # An option newer than the tables: the next word is taken as its value.
        self.assertEqual(options('--from-the-future 3 -v'), [('--from-the-future', ['3']), ('-v', [])])


class CheckTest(unittest.TestCase):
    def refused(self, text, reason):
        with self.assertRaises(A.ArgumentError) as caught:
            A.check_args(text)
        self.assertIn(reason, str(caught.exception))

    def test_mistakes_are_explained(self):
        self.refused('-o "never closed', 'quote is opened')
        self.refused('--limit-rate 2M stray', '"stray" does not belong to any option')
        self.refused('-o My Videos/%(title)s', 'Put quotes around')
        self.refused('--limit-rate', 'needs a value')
        self.refused('--replace-in-metadata title a', 'needs 3 values')
        self.refused('--username me', '--password')

    def test_options_that_cannot_work_here(self):
        self.refused('-U', 'ENGINE')
        self.refused('--batch-file x.txt', 'its own list')
        self.refused('--list-formats', 'only prints')
        self.refused('-F', 'only prints')
        self.refused('--get-url', 'only prints')
        self.refused('--batch x.txt', 'its own list')

    def test_good_arguments_pass(self):
        for text in ('', '-f "bv*+ba/b" --embed-subs --sub-langs en,de', '-x --audio-format mp3', '--write-thumbnail',
                     '--username me --password "a b"', '--playlist-items 1-20,30'):
            A.check_args(text)


class ScanArgsTest(unittest.TestCase):
    def test_only_what_matters_for_reading_a_list(self):
        tokens = A.split_args('-f best --cookies c.txt --sleep-interval 9 --playlist-items 1-5 --proxy http://p:1 '
                              '-o out/%(title)s -N 4 --extractor-args "youtube:lang=en"')
        self.assertEqual(A.scan_args(tokens), ['--cookies', 'c.txt', '--playlist-items', '1-5', '--proxy',
                                               'http://p:1', '--extractor-args', 'youtube:lang=en'])

    def test_the_last_value_of_a_repeated_option_counts(self):
        self.assertEqual(A.option_value(['--proxy', 'a', '--proxy=b'], '--proxy'), 'b')
        self.assertIsNone(A.option_value(['-q'], '--proxy'))


@unittest.skipUnless(importlib.util.find_spec('yt_dlp'), 'needs the yt-dlp package')
class OptionTablesTest(unittest.TestCase):
    def test_tables_agree_with_yt_dlp(self):
        from yt_dlp.options import create_parser
        parser = create_parser()
        wrong = {}
        for option in [o for group in [parser, *parser.option_groups] for o in group.option_list]:
            wanted = option.nargs or 1 if option.takes_value() else 0
            for spelling in option._short_opts + option._long_opts:
                if A._value_count(spelling) not in (wanted, None):  # None: newer than the tables
                    wrong[spelling] = wanted
        self.assertEqual(wrong, {})
        self.assertLessEqual(A.SCAN_OPTIONS | A.BLOCKED_OPTIONS.keys(), A._KNOWN)


if __name__ == '__main__':
    unittest.main()
