"""Videos that are already on disk are recognised by title and not fetched again."""
import os
import unittest

from tests.helpers import QueueCase


class SkipByTitleTest(QueueCase):
    def test_only_the_missing_video_is_downloaded(self):
        self.write('downloads/A list/First.mp4')
        self.write('downloads/A list/Third.mkv')
        result = self.run_list()
        self.assertEqual((result['status'], result['total'], result['done'], result['new']), ('completed', 3, 3, 1))
        self.assertEqual(self.files('A list'), ['First.mp4', 'Second.mp4'])
        self.assertIn(('success', 'Finished "A list": 1 new, 2 already had'), self.log)

    def test_nothing_is_started_when_everything_is_there(self):
        for title in ('First', 'Second', 'Third'):
            self.write(f'downloads/A list/{title}.mp4')
        self.assertEqual(self.run_list()['done'], 3)
        self.assertEqual((len(self.calls('listing')), len(self.calls('download'))), (1, 0))

    def test_recognised_files_are_added_to_the_archive(self):
        self.write('downloads/A list/First.mp4')
        self.run_list()
        with open(os.path.join(self.out, '.archive.txt'), encoding='utf-8') as f:
            self.assertEqual(f.read().split('\n'), ['site a', 'site b', 'site c', ''])

    def test_files_only_yt_dlp_itself_can_match_are_not_called_new(self):
        # Some feeds give no titles until a video is opened.
        self.site(self.LIST, videos=['a First', 'b Second'], title='A list', raw={
            '_type': 'playlist', 'title': 'A list',
            'entries': [{'_type': 'url', 'url': f'https://site/watch?v={x}'} for x in 'ab']})
        self.write('downloads/A list/First.mp4')
        result = self.run_list()
        self.assertEqual((result['done'], result['new']), (2, 1))
        self.assertIn(('success', 'Already in the folder: First'), self.log)
        self.assertEqual(self.titles(result['id'], 'done'), ['First', 'Second'])

    def test_a_list_only_looks_in_its_own_folder(self):
        self.write('downloads/Another list/First.mp4')
        self.assertEqual(self.run_list()['new'], 3)

    def test_unfinished_downloads_do_not_count(self):
        self.write('downloads/A list/First.mp4.part')
        self.write('downloads/A list/First.f137.mp4')
        self.assertEqual(self.run_list()['new'], 3)

    def test_deleted_files_the_archive_still_knows_stay_deleted(self):
        entry = self.run_list()
        os.remove(os.path.join(self.out, 'A list', 'First.mp4'))
        self.manager.recheck(entry['id'])
        self.assertEqual(self.settle(entry['id'])['done'], 3)
        self.assertEqual(self.files('A list'), ['Second.mp4', 'Third.mp4'])

    def test_deleted_files_come_back_once_the_archive_is_gone_too(self):
        entry = self.run_list()
        os.remove(os.path.join(self.out, 'A list', 'First.mp4'))
        os.remove(os.path.join(self.out, '.archive.txt'))
        self.manager.recheck(entry['id'])
        self.assertEqual(self.settle(entry['id'])['new'], 1)
        self.assertEqual(self.files('A list'), ['First.mp4', 'Second.mp4', 'Third.mp4'])


if __name__ == '__main__':
    unittest.main()
