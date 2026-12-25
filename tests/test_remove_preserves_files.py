"""Removing a list forgets it but keeps the downloaded files."""
import os
import unittest

from models import db
from tests.helpers import QueueCase


class RemovePreservesFilesTest(QueueCase):
    def test_files_and_archive_stay(self):
        entry = self.run_list()
        self.manager.remove_download(entry['id'])
        self.assertIsNone(db.get_download(entry['id']))
        self.assertEqual(self.manager.snapshot(), [])
        self.assertEqual(self.files(), ['A list/First.mp4', 'A list/Second.mp4', 'A list/Third.mp4'])
        self.assertTrue(os.path.exists(os.path.join(self.out, '.archive.txt')))

    def test_adding_it_again_finds_them_even_without_the_archive(self):
        self.manager.remove_download(self.run_list()['id'])
        os.remove(os.path.join(self.out, '.archive.txt'))
        again = self.run_list()
        self.assertEqual((again['done'], again['new']), (3, 0))
        self.assertEqual(len(self.calls('download')), 1)

    def test_a_running_list_is_stopped_first(self):
        self.site(self.LIST, title='A list', videos=[{'id': 'a', 'title': 'First', 'pause': 20}])
        entry = self.add()
        self.settle(entry, 'downloading')
        self.manager.remove_download(entry)
        self.assertEqual((self.manager.live(), self.manager.snapshot()), ({}, []))


if __name__ == '__main__':
    unittest.main()
