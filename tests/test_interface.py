"""The page's own files, as a browser gets them."""
import mimetypes
import os
import re
import unittest

import app as application
from tests.helpers import AppCase

TYPES = {'.html': 'text/html', '.css': 'text/css', '.js': 'text/javascript',
         '.svg': 'image/svg+xml', '.woff2': 'font/woff2', '.txt': 'text/plain'}


class InterfaceTest(AppCase):
    def setUp(self):
        super().setUp()
        self.app = application.create_app(start=False)
        self.addCleanup(self.app.manager.shutdown)
        self.client = self.app.test_client()

    def files(self):
        """Every file of the interface, as the browser asks for it."""
        for folder, _, names in os.walk(application.STATIC_DIR):
            for name in names:
                yield os.path.relpath(os.path.join(folder, name), application.STATIC_DIR).replace(os.sep, '/')

    def get(self, path, **headers):
        response = self.client.get(path, headers=headers)
        self.addCleanup(response.close)
        return response

    def test_file_types_do_not_depend_on_the_computer(self):
        # On many Windows PCs the registry calls these plain text, and browsers refuse
        # to run scripts sent that way: the page stayed black.
        self.addCleanup(mimetypes.init)
        for extension in TYPES:
            mimetypes.add_type('text/plain', extension)
        for name in self.files():
            with self.subTest(name):
                response = self.get(f'/{name}')
                self.assertEqual((response.status_code, response.mimetype), (200, TYPES[os.path.splitext(name)[1]]))
        self.assertEqual(self.get('/').mimetype, 'text/html')

    def test_copies_kept_by_the_browser_are_reused_only_if_still_right(self):
        first = self.get('/js/main.js')
        self.assertIn('no-cache', first.headers['Cache-Control'])
        self.assertEqual(self.get('/js/main.js', If_None_Match=first.headers['ETag']).status_code, 304)
        # The tag version 3.0.0 used, which it also gave to files sent with a wrong type.
        info = os.stat(os.path.join(application.STATIC_DIR, 'js', 'main.js'))
        for old in (f'"{info.st_mtime}-{info.st_size}-123456"', first.headers['ETag'].replace('javascript', 'plain')):
            self.assertEqual(self.get('/js/main.js', If_None_Match=old).status_code, 200)

    def test_nothing_else_is_served(self):
        for path in ('/app.py', '/../app.py', '/js/../../app.py', '/%2e%2e/config.py', '/..%5cconfig.py', '/data/app.db',
                     '/js', '/js/', '/js/nothing.js', '/api/nothing'):
            with self.subTest(path):
                self.assertEqual(self.get(path).status_code, 404)

    def test_everything_the_page_asks_for_exists(self):
        have = set(self.files())
        for name in have:
            if not name.endswith(('.html', '.css', '.js')):
                continue
            with open(os.path.join(application.STATIC_DIR, name), encoding='utf-8') as f:
                text = f.read()
            patterns = {'.html': r'(?:href|src)="([^":#]+)"', '.css': r'url\(["\']?([^"\')#:]+)["\']?\)',
                        '.js': r'''(?:from|import) '(\.[^']+)\''''}
            for wanted in re.findall(patterns[os.path.splitext(name)[1]], text):
                path = os.path.normpath(os.path.join(os.path.dirname(name), wanted)).replace(os.sep, '/')
                self.assertIn(path, have, f'{name} asks for {wanted}')


if __name__ == '__main__':
    unittest.main()
