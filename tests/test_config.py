"""Settings: defaults, validation, cookies and what a list inherits."""
import os
import unittest
from unittest import mock

import config
from models import db
from tests.helpers import COOKIES, AppCase


class SettingsTest(AppCase):
    def refused(self, key, value, reason):
        with self.assertRaises(config.SettingError) as caught:
            config.save_config({key: value})
        self.assertEqual(caught.exception.field, key)
        self.assertIn(reason, str(caught.exception))
        self.assertNotEqual(db.get_config(key), value)

    def test_default_download_arguments(self):
        self.assertEqual(
            config.load_config()['default_args'],
            '--sleep-interval 240 --max-sleep-interval 620 '
            '-f bestvideo[height<=720][ext=mp4][vcodec^=avc]+bestaudio[ext=m4a]/bestvideo[height<=720]+bestaudio')

    def test_defaults_pass_their_own_validation(self):
        config.save_config(config.DEFAULTS)
        self.assertEqual(config.load_config(), config.DEFAULTS)

    def test_numbers_have_limits(self):
        self.refused('max_concurrent', '0', 'from 1 to 10')
        self.refused('restart_delay', '59', 'from 60')
        self.refused('restart_delay', '1.5', 'whole number')
        self.refused('scheduled_restart_hour', '24', 'from 0 to 23')
        self.assertEqual(config.save_config({'max_concurrent': ' 03 '}), {'max_concurrent': '3'})

    def test_nothing_is_stored_if_anything_is_wrong(self):
        with self.assertRaises(config.SettingError):
            config.save_config({'max_concurrent': '4', 'restart_delay': 'soon'})
        self.assertEqual(config.load_config()['max_concurrent'], '1')

    def test_unknown_settings_are_refused(self):
        with self.assertRaises(config.SettingError):
            config.save_config({'sleep_interval': '10'})

    def test_other_rules(self):
        self.refused('default_args', '-f', 'needs a value')
        self.refused('filename_template', '%(title)s', '%(ext)s')
        self.refused('filename_template', 'video.%(ext)s', 'overwrite')
        self.refused('proxy_mode', 'sometimes', 'off, auto or always')
        self.assertEqual(config.save_config({'filename_template': ''}), {'filename_template': '%(title)s.%(ext)s'})

    def test_proxies(self):
        self.refused('proxy_list', 'http://1.2.3.4:80\nnot a proxy', '"not a proxy" is not a proxy address')
        self.refused('proxy_list', 'ftp://1.2.3.4:80', 'ftp://')
        saved = config.save_config({'proxy_list': '# mine\n1.2.3.4:80, socks5://me:pw@[::1]:1080\n1.2.3.4:80'})
        self.assertEqual(saved['proxy_list'], 'http://1.2.3.4:80\nsocks5://me:pw@[::1]:1080')

    def test_download_folder(self):
        a_file = self.write('taken')
        self.refused('output_dir', a_file, 'is a file')
        new = self.path('not', 'there', 'yet')
        self.assertEqual(config.save_config({'output_dir': f' "{new}" '}), {'output_dir': new})
        self.assertFalse(os.path.exists(new), 'created on first use, not before')

    @unittest.skipUnless(os.name == 'nt', 'about Windows drives')
    def test_a_bare_drive_letter_means_the_whole_drive(self):
        self.assertEqual(config.save_config({'output_dir': 'c:'}), {'output_dir': 'c:\\'})
        self.assertEqual(config.resolve_path('C:\\Videos\\'), 'C:\\Videos')

    @unittest.skipIf(os.name == 'nt', 'about settings that came from Windows')
    def test_windows_folder_on_another_system_falls_back(self):
        db.set_config('output_dir', 'C:\\Users\\me\\Videos')
        self.assertEqual(config.load_config()['output_dir'], config.DEFAULTS['output_dir'])


class CookiesTest(AppCase):
    NAME = '2026-cook-wwwyoutubecom_cookies.txt'

    def refused(self, path, reason):
        with self.assertRaises(config.SettingError) as caught:
            config.save_config({'cookies_file': path})
        self.assertIn(reason, str(caught.exception))
        self.assertEqual(config.load_config()['cookies_file'], '')

    def test_good_file(self):
        text = COOKIES + '#HttpOnly_.google.com\tTRUE\t/\tTRUE\t0\tNID\tx\n# comment\n'
        path = self.write(self.NAME, text)
        cfg = {'cookies_file': config.save_config({'cookies_file': path})['cookies_file']}
        self.assertEqual(config.cookies_status(cfg), {'state': 'loaded', 'path': path, 'count': 2, 'youtube': 1})

    def test_a_bare_name_is_looked_up_in_the_app_folder(self):
        path = self.write(self.NAME, COOKIES)
        with mock.patch.object(config, 'BASE_DIR', self.tmp):
            self.assertEqual(config.save_config({'cookies_file': self.NAME}), {'cookies_file': path})

    def test_windows_line_endings(self):
        path = self.path('crlf.txt')
        with open(path, 'w', encoding='utf-8', newline='') as f:
            f.write(COOKIES.replace('\n', '\r\n'))
        self.assertEqual(config.check_cookies_file(path)['count'], 1)

    def test_bad_files(self):
        self.refused(self.path('missing.txt'), 'File not found')
        self.refused(self.out, 'is a folder')
        self.refused(self.write('a.txt', '[{"name": "SID"}]'), 'JSON export')
        self.refused(self.write('b.txt', 'SID=1; HSID=2'), 'Not a cookies.txt file')
        self.refused(self.write('c.txt', ''), 'Not a cookies.txt file')
        self.refused(self.write('d.txt', '# Netscape HTTP Cookie File\n\n'), 'contains no cookies')
        self.refused(self.write('e.txt', '\ufeff' + COOKIES), 'not "UTF-8 with BOM"')

    def test_blank_turns_cookies_off(self):
        config.save_config({'cookies_file': self.write(self.NAME, COOKIES)})
        self.assertEqual(config.save_config({'cookies_file': '  '}), {'cookies_file': ''})
        self.assertEqual(config.cookies_status(config.load_config())['state'], 'off')

    def test_a_file_that_disappears_is_reported(self):
        path = self.write(self.NAME, COOKIES)
        config.save_config({'cookies_file': path})
        os.remove(path)
        status = config.cookies_status(config.load_config())
        self.assertEqual((status['state'], status['path']), ('error', path))


class InheritanceTest(unittest.TestCase):
    CFG = {'default_args': '-f best', 'archive_enabled': 'true'}

    def test_a_list_follows_the_default_arguments_until_it_has_its_own(self):
        self.assertIsNone(config.args_to_store(' -f\n  best ', self.CFG))
        self.assertEqual(config.args_to_store('-f worst', self.CFG), '-f worst')
        self.assertEqual(config.effective_args({'args': None}, self.CFG), '-f best')
        self.assertEqual(config.effective_args({'args': ''}, self.CFG), '')

    def test_archive_choice(self):
        for choice, app_wide, expected in (('default', 'true', True), ('default', 'false', False),
                                           ('on', 'false', True), ('off', 'true', False)):
            self.assertEqual(config.archive_enabled({'archive': choice}, {'archive_enabled': app_wide}), expected)


if __name__ == '__main__':
    unittest.main()
