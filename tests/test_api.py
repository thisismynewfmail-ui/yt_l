"""The HTTP API: what the page can ask for, and what is refused."""
import os
import re
import unittest
from unittest import mock

import app as application
import config
from api import routes
from models import db
from tests.helpers import COOKIES, QueueCase, wait_for


class ApiCase(QueueCase):
    def setUp(self):
        super().setUp()
        self.app = application.create_app(start=False)
        self.manager = self.app.manager
        self.use_fake(self.manager)
        self.addCleanup(self.manager.shutdown)
        self.client = self.app.test_client()

    def call(self, method, path, data=None, status=200, **headers):
        response = self.client.open(f'/api{path}', method=method, json=data, headers=headers)
        self.assertEqual(response.status_code, status, response.get_data(as_text=True)[:300])
        return response.get_json()

    def refused(self, method, path, data, field, reason, status=400):
        answer = self.call(method, path, data, status)
        self.assertEqual(answer['field'], field)
        self.assertIn(reason, answer['error'])

    def add_list(self, url=QueueCase.LIST, **fields):
        return self.call('POST', '/downloads', {'url': url, **fields}, 201)


class GuardTest(ApiCase):
    def test_other_websites_are_refused(self):
        self.call('GET', '/state', status=403, Origin='https://evil.example')
        self.call('GET', '/state', status=403, **{'Sec-Fetch-Site': 'cross-site'})
        self.call('GET', '/state', status=403, Host='evil.example')
        self.call('POST', '/downloads', {'url': self.LIST}, 403, Origin='http://localhost:9999')
        self.assertEqual(self.manager.snapshot(), [])

    def test_the_apps_own_page_is_let_in_by_name_or_address(self):
        for host in ('localhost:8080', '127.0.0.1:8080', '192.168.1.20:8080', '[::1]:8080'):
            self.call('GET', '/state', Host=host, Origin=f'http://{host}', **{'Sec-Fetch-Site': 'same-origin'})
        with mock.patch.dict(os.environ, MDL_ALLOWED_HOSTS='nas.home,media.home'):
            self.call('GET', '/state', Host='media.home')

    def test_nonsense_bodies(self):
        self.assertEqual(self.client.post('/api/downloads', data='x').status_code, 400)
        self.assertEqual(self.client.put('/api/config', json=[1]).status_code, 400)


class ListsTest(ApiCase):
    def test_adding_with_every_detail(self):
        folder = self.path('My Videos')
        added = self.add_list(name=' Mine ', download_dir=folder, args='-f worst\n--limit-rate 2M', subfolder='always',
                              archive='off', recheck=False, skip=True, max_retries=7)
        self.assertEqual({k: added[k] for k in ('label', 'download_dir', 'args', 'args_custom', 'subfolder', 'archive',
                                                'recheck', 'skip', 'max_retries', 'status', 'done', 'total')},
                         {'label': 'Mine', 'download_dir': folder, 'args': '-f worst --limit-rate 2M',
                          'args_custom': True, 'subfolder': 'always', 'archive': 'off', 'recheck': False, 'skip': True,
                          'max_retries': 7, 'status': 'queued', 'done': 0, 'total': 0})

    def test_untouched_defaults_keep_following_the_settings(self):
        added = self.add_list(args=config.DEFAULT_ARGS, download_dir=self.out)
        self.assertEqual((added['args_custom'], added['download_dir']), (False, None))
        self.call('PUT', '/config', {'default_args': '-f best'})
        self.assertEqual(self.call('GET', f'/downloads/{added["id"]}')['args'], '-f best')

    def test_addresses(self):
        self.assertEqual(self.add_list(' www.youtube.com/@someone ')['url'], 'https://www.youtube.com/@someone')
        self.add_list('ytsearch5:some words')
        self.add_list(':ytwatchlater')
        for text, reason in (('', 'Enter the address'), ('two words', 'spaces'), ('hello', 'look like an address'),
                             ('https://', 'incomplete'), ('--help', 'option'), ('file:///etc/passwd', 'Local files'),
                             ('C:\\Videos', 'look like an address')):
            self.refused('POST', '/downloads', {'url': text}, 'url', reason)
        self.refused('POST', '/downloads', {}, 'url', 'Enter the address')

    def test_the_same_list_is_not_added_twice(self):
        self.add_list('https://www.youtube.com/playlist?list=PLabc', name='First one')
        for same in ('https://youtube.com/playlist?list=PLabc&si=xyz', 'https://m.youtube.com/watch?v=1&list=PLabc'):
            self.refused('POST', '/downloads', {'url': same}, 'url', 'already in the queue as "First one"', 409)
        self.add_list('https://www.youtube.com/playlist?list=PLother')
        self.add_list('https://youtu.be/abc')
        self.refused('POST', '/downloads', {'url': 'https://www.youtube.com/watch?v=abc'}, 'url', 'already', 409)

    def test_mistakes_name_the_field(self):
        for field, value, reason in (('args', '-f', 'needs a value'), ('args', '--nope 1', 'no such option: --nope'),
                                     ('subfolder', 'maybe', 'one of'), ('archive', 'x', 'one of'),
                                     ('max_retries', 'many', '0 to 50'), ('max_retries', 51, '0 to 50'),
                                     ('download_dir', self.write('file'), 'is a file')):
            self.refused('POST', '/downloads', {'url': self.LIST, field: value}, field, reason)
        self.assertEqual(self.manager.snapshot(), [])

    def test_editing(self):
        entry = self.add_list()['id']
        changed = self.call('PATCH', f'/downloads/{entry}', {'name': 'X', 'args': '-f worst', 'skip': True})
        self.assertEqual((changed['name'], changed['args'], changed['skip'], changed['url']),
                         ('X', '-f worst', True, self.LIST))
        self.assertEqual(self.call('PATCH', f'/downloads/{entry}', {'args': config.DEFAULT_ARGS})['args_custom'], False)
        self.refused('PATCH', f'/downloads/{entry}', {}, None, 'Nothing to change')
        self.refused('PATCH', f'/downloads/{entry}', {'action': 'explode'}, None, 'Unknown action')
        self.refused('PATCH', f'/downloads/{entry}', {'action': 'move_to'}, None, 'Unknown action')
        self.refused('PATCH', '/downloads/99', {'name': 'x'}, None, 'no longer exists', 404)

    def test_actions(self):
        a, b = self.add_list()['id'], self.add_list('https://site/b')['id']

        def act(entry, action, **more):
            return self.call('PATCH', f'/downloads/{entry}', {'action': action, **more})
        self.assertTrue(act(a, 'skip')['skip'])
        self.assertFalse(act(a, 'unskip')['skip'])
        self.assertEqual(act(a, 'pause')['status'], 'paused')
        self.assertEqual(act(a, 'resume')['status'], 'queued')
        self.assertEqual(act(b, 'move_up')['queue_rank'], 1)
        self.assertEqual(act(b, 'move_to', index=5)['queue_rank'], 2)
        self.assertEqual(act(b, 'run_now')['queue_rank'], 1)
        self.call('DELETE', f'/downloads/{b}')
        self.call('DELETE', f'/downloads/{b}', status=404)
        self.assertEqual([d['id'] for d in self.call('GET', '/downloads')], [a])

    def test_videos(self):
        entry = self.settle(self.add_list(args='')['id'])
        os.remove(os.path.join(self.out, 'A list', 'First.mp4'))
        videos = self.call('GET', f'/downloads/{entry["id"]}/videos')
        self.assertEqual([(v['title'], v['status'], v['missing']) for v in videos],
                         [('First', 'done', True), ('Second', 'done', False), ('Third', 'done', False)])
        self.call('GET', '/downloads/99/videos', status=404)

    def test_the_command_shown_is_the_one_that_runs(self):
        cookies = self.write('my cookies.txt', COOKIES)
        self.call('PUT', '/config', {'cookies_file': cookies})
        entry = self.add_list()['id']
        command = self.call('GET', f'/downloads/{entry}/command')['command']
        self.assertTrue(command.startswith('yt-dlp --output '))
        self.assertIn(f'--cookies "{cookies}" {config.DEFAULT_ARGS} -- {self.LIST}', command)
        self.settle(entry)
        shown = routes.join_args(self.calls('download')[-1])
        self.assertIn(command.replace('yt-dlp ', '').partition(' --cookies')[0].partition('--download-archive')[2], shown)

    def test_open_folder(self):
        entry = self.add_list()['id']
        with mock.patch.object(routes, '_open_in_file_manager') as opened:
            self.assertEqual(self.call('POST', f'/downloads/{entry}/open-folder')['path'], self.out)
            opened.assert_called_once_with(self.out)
            response = self.client.post(f'/api/downloads/{entry}/open-folder',
                                        environ_base={'REMOTE_ADDR': '192.168.1.9'})
        self.assertEqual(response.status_code, 403)


class ProbeTest(ApiCase):
    def test_a_look_before_adding(self):
        found = self.call('POST', '/probe', {'url': f' {self.LIST} '})
        self.assertEqual(found, {'title': 'A list', 'kind': 'playlist', 'count': 3, 'sublists': 0, 'duration': 180,
                                 'sample': ['First', 'Second', 'Third']})
        self.assertEqual(self.manager.snapshot(), [])

    def test_failures_belong_to_the_address(self):
        self.site('https://site/gone', error='HTTP Error 404: Not Found')
        self.refused('POST', '/probe', {'url': 'https://site/gone'}, 'url', '404', 422)
        self.refused('POST', '/probe', {'url': self.LIST, 'args': '-f'}, 'args', 'needs a value')
        self.manager.engine._tools['yt-dlp'] = None
        self.refused('POST', '/probe', {'url': self.LIST}, 'url', 'not installed yet', 422)


class SettingsTest(ApiCase):
    def test_applying_cookies(self):
        path = self.write('2026-cook-wwwyoutubecom_cookies.txt', COOKIES)
        self.assertEqual(self.call('GET', '/state')['cookies']['state'], 'off')
        answer = self.call('PUT', '/config', {'cookies_file': path})
        self.assertEqual(answer['cookies'], {'state': 'loaded', 'path': path, 'count': 1, 'youtube': 1})
        self.refused('PUT', '/config', {'cookies_file': self.path('no.txt')}, 'cookies_file', 'File not found')
        self.assertEqual(self.call('GET', '/state')['cookies']['path'], path)

    def test_mistakes_name_the_setting(self):
        self.refused('PUT', '/config', {'default_args': '--nope'}, 'default_args', 'no such option')
        self.refused('PUT', '/config', {'restart_delay': '5'}, 'restart_delay', 'from 60')
        self.refused('PUT', '/config', {'nonsense': '5'}, 'nonsense', 'Unknown setting')

    def test_hold_has_its_own_switch(self):
        self.assertEqual(self.call('PUT', '/config', {'queue_held': 'true'})['config']['queue_held'], 'false')
        self.call('POST', '/queue/hold')
        self.assertTrue(self.call('GET', '/state')['stats']['held'])
        self.call('POST', '/queue/release')
        self.assertFalse(self.call('GET', '/state')['stats']['held'])

    def test_checking_arguments(self):
        self.call('POST', '/args/check', {'args': '-f worst'})
        self.refused('POST', '/args/check', {'args': '--output'}, 'args', 'needs a value')


class RestTest(ApiCase):
    def test_state_has_everything_the_page_draws(self):
        self.add_list()
        state = self.call('GET', '/state')
        self.assertEqual(sorted(state), ['config', 'cookies', 'defaults', 'disk', 'downloads', 'engine', 'live', 'now',
                                         'stats'])
        self.assertEqual([c['key'] for c in state['engine']['components']],
                         ['yt-dlp', 'aria2c', 'wget2', 'deno', 'ffmpeg'])
        self.assertGreater(state['disk']['total'], 0)

    def test_pages_and_files(self):
        for path, status, text in (('/', 200, b'<title>'), ('/js/main.js', 200, b'import'), ('/../config.py', 404, b'')):
            with self.client.get(path) as response:
                self.assertEqual(response.status_code, status)
                self.assertIn(text, response.data)

    def test_every_file_the_page_refers_to_exists(self):
        with open(os.path.join(application.STATIC_DIR, 'index.html'), encoding='utf-8') as f:
            used = re.findall(r'(?:href|src)="(?!#|https?:|data:)/?([^"]+)"', f.read())
        self.assertGreater(len(used), 3)
        for name in used:
            self.assertTrue(os.path.isfile(os.path.join(application.STATIC_DIR, name)), name)

    def test_folders(self):
        os.makedirs(os.path.join(self.out, 'b'))
        os.makedirs(os.path.join(self.out, '.hidden'))
        made = self.call('POST', '/folders', {'path': self.out, 'name': 'A new one'}, 201)['path']
        self.assertTrue(os.path.isdir(made))
        listing = self.call('GET', f'/folders?path={self.out}')
        self.assertEqual((listing['path'], listing['folders'], listing['parent'], listing['writable']),
                         (self.out, ['A new one', 'b'], self.tmp, True))
        self.assertEqual(self.call('GET', f'/folders?path={made}/not/there')['path'], made)
        self.assertEqual(self.call('GET', '/folders')['path'], self.out)
        for name in ('', '..', 'a/b', 'a\\b', 'what?'):
            self.refused('POST', '/folders', {'path': self.out, 'name': name}, 'name', 'not a valid')

    def test_logs(self):
        entry = self.add_list()['id']
        self.assertEqual([(e['message'], e['channel']) for e in self.call('GET', f'/logs?download_id={entry}')],
                         [(f'Added {self.LIST}', 'queue')])
        self.assertEqual(self.call('GET', '/logs?channel=engine'), [])
        self.call('DELETE', '/logs')
        self.assertEqual(self.call('GET', '/logs'), [])

    def test_earlier_log_lines_are_there_after_a_restart(self):
        db.add_log(None, 'info', 'Yesterday')
        again = application.create_app(start=False)
        self.addCleanup(again.manager.shutdown)
        self.assertEqual(again.test_client().get('/api/logs').get_json()[-1]['message'], 'Yesterday')

    def test_engine(self):
        engine = self.manager.engine
        with mock.patch.object(engine, 'start_update', side_effect=[True, False]):
            self.assertEqual(self.call('POST', '/engine/update', status=202), {'started': True})
            self.assertEqual(self.call('POST', '/engine/update', status=409), {'started': False})
        self.assertEqual(self.call('POST', '/engine/cancel'), {'cancelled': False})
        self.assertEqual(self.call('GET', '/engine')['version'], '2099.01.01')

    def test_proxies(self):
        self.call('PUT', '/config', {'proxy_mode': 'always', 'proxy_list': 'http://me:secret@1.1.1.1:80'})
        with mock.patch.object(self.manager.proxies, '_probe', return_value=True):
            self.call('POST', '/proxy/test', status=202)
            self.assertTrue(wait_for(lambda: self.call('GET', '/proxy')['good'] == 1))
        self.manager.proxies.get_proxy()
        status = self.call('GET', '/proxy')
        self.assertEqual((status['active'], status['current'], status['pool'][0]['url']),
                         (True, 'http://***@1.1.1.1:80', 'http://***@1.1.1.1:80'))
        self.assertFalse(self.call('POST', '/proxy/disengage')['active'])


if __name__ == '__main__':
    unittest.main()
