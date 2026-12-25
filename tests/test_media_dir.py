"""Where a list's videos are written, and that the same place is scanned for them."""
import os
import unittest

import config
from core import local_library
from tests.helpers import AppCase

CFG = {'output_dir': '/base'}


class SubfolderTest(unittest.TestCase):
    def test_known_kind_decides(self):
        self.assertFalse(config.uses_playlist_subfolder({'kind': 'video', 'total_videos': 1}))
        self.assertTrue(config.uses_playlist_subfolder({'kind': 'playlist', 'total_videos': 1}))
        self.assertTrue(config.uses_playlist_subfolder({'kind': 'channel', 'total_videos': 0}))

    def test_guess_before_the_first_scan(self):
        self.assertFalse(config.uses_playlist_subfolder({'url': 'https://youtu.be/abc', 'total_videos': 1}))
        self.assertTrue(config.uses_playlist_subfolder({'url': 'https://yt/playlist?list=X', 'total_videos': 5}))
        self.assertTrue(config.uses_playlist_subfolder({'url': 'https://yt/@channel/', 'total_videos': 0}))

    def test_the_users_choice_wins(self):
        self.assertTrue(config.uses_playlist_subfolder({'kind': 'video', 'subfolder': 'always'}))
        self.assertFalse(config.uses_playlist_subfolder({'kind': 'playlist', 'subfolder': 'never'}))


class PathsTest(unittest.TestCase):
    PLAYLIST = {'kind': 'playlist', 'title': 'Cool Playlist'}

    def test_media_folder(self):
        self.assertEqual(config.get_media_dir({'kind': 'video', 'title': 'V'}, CFG), '/base')
        self.assertEqual(config.get_media_dir(self.PLAYLIST, CFG), os.path.join('/base', 'Cool Playlist'))

    def test_a_lists_own_folder_wins_over_the_general_one(self):
        self.assertEqual(config.get_media_dir({'kind': 'video', 'download_dir': '/own'}, CFG), '/own')
        self.assertEqual(config.archive_path({**self.PLAYLIST, 'download_dir': '/own'}, CFG),
                         os.path.join('/own', '.archive.txt'))

    def test_output_template(self):
        self.assertEqual(config.output_template({'kind': 'video'}, CFG), os.path.join('/base', '%(title)s.%(ext)s'))
        self.assertEqual(config.output_template(self.PLAYLIST, CFG),
                         os.path.join('/base', '%(playlist_title,title)s', '%(title)s.%(ext)s'))
        # A percent sign in the folder's own name must not be read as a field.
        self.assertEqual(config.output_template({'kind': 'video', 'download_dir': '/100% mine'}, CFG),
                         os.path.join('/100%% mine', '%(title)s.%(ext)s'))

    def test_own_output_option_is_noticed(self):
        self.assertTrue(config.overrides_output({'args': '-o "x/%(title)s.%(ext)s"'}, CFG))
        self.assertTrue(config.overrides_output({'args': '--paths /else'}, CFG))
        self.assertFalse(config.overrides_output({'args': '-f best'}, CFG))


class FindFolderTest(AppCase):
    def test_existing_folder_is_found_under_another_spelling(self):
        # yt-dlp on Windows and older versions replace characters differently.
        os.makedirs(os.path.join(self.out, 'AC_DC_ Live'))
        self.assertEqual(local_library.find_folder(self.out, 'AC/DC: Live'),
                         os.path.join(self.out, 'AC_DC_ Live'))

    def test_new_folder_is_named_like_yt_dlp_names_it(self):
        self.assertEqual(local_library.find_folder(self.out, 'What? / Why: "x"'),
                         os.path.join(self.out, 'What？ ⧸ Why： ＂x＂'))
        self.assertIsNone(local_library.find_folder(self.out, ''))


if __name__ == '__main__':
    unittest.main()
