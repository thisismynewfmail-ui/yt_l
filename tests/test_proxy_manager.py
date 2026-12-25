"""Which proxy is used, and when."""
import json
import time
import unittest
from unittest import mock

from core import proxy_manager as P
from tests.helpers import AppCase, wait_for


class AddressTest(unittest.TestCase):
    def test_normalising(self):
        for raw, expected in (('1.2.3.4:80', 'http://1.2.3.4:80'), ('socks5://1.2.3.4:1080', 'socks5://1.2.3.4:1080'),
                              ('http://me:p%40ss@host.com:8080/', 'http://me:p%40ss@host.com:8080'),
                              ('socks5://[2001:db8::1]:1080', 'socks5://[2001:db8::1]:1080'),
                              ('1.2.3.4', None), ('1.2.3.4:99999', None), ('# note', None), ('', None)):
            self.assertEqual(P.normalize_proxy(raw), expected, raw)

    def test_passwords_are_never_shown(self):
        self.assertEqual(P.mask_proxy('http://me:secret@host:80'), 'http://***@host:80')
        self.assertIsNone(P.mask_proxy(None))


class ProxyManagerTest(AppCase):
    def manager(self, public=('http://9.9.9.1:80', 'http://9.9.9.2:80'), **settings):
        manager = P.ProxyManager(config=None, sources=[], good_list_path=self.path('good.json'))
        self.addCleanup(manager.stop)
        for name, value in (('_probe', staticmethod(lambda url, timeout=None: True)),
                            ('_fetch_source', lambda *a: list(public))):
            patch = mock.patch.object(P.ProxyManager, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        manager._sources = [('http', 'pretend')]
        manager.configure({'proxy_mode': 'auto', **settings})
        return manager

    def test_auto_goes_direct_until_there_is_trouble_and_back_after_a_while(self):
        manager = self.manager(proxy_active_seconds='100')
        self.assertIsNone(manager.get_proxy())
        proxy = manager.trigger('rate limit')
        self.assertEqual((manager.get_proxy(), manager.status()['active']), (proxy, True))
        manager._deactivate_at = time.time() - 1
        self.assertIsNone(manager.get_proxy())
        self.assertFalse(manager.status()['active'])

    def test_off_never_uses_one(self):
        manager = self.manager(proxy_mode='off', proxy_list='http://1.1.1.1:80')
        self.assertIsNone(manager.trigger('rate limit'))
        self.assertIsNone(manager.get_proxy())

    def test_always_uses_one_from_the_start(self):
        manager = self.manager(proxy_mode='always', proxy_list='http://1.1.1.1:80')
        self.assertEqual(manager.get_proxy(), 'http://1.1.1.1:80')

    def test_own_proxies_replace_the_public_ones_and_a_flagged_one_is_left(self):
        own = ['http://1.1.1.1:80', 'http://2.2.2.2:80']
        manager = self.manager(proxy_list='\n'.join(own))
        first = manager.trigger('bot check')
        second = manager.trigger('bot check', failed_proxy=first, hard=True)
        self.assertEqual({first, second}, set(own))
        self.assertTrue(manager.status()['own_list'])

    def test_no_public_proxies_while_cookies_are_applied(self):
        signed_in = {'cookies_file': 'cookies.txt'}
        self.assertIsNone(self.manager(**signed_in).trigger('bot check'))
        self.assertIsNotNone(self.manager(**signed_in, proxy_with_cookies='true').trigger('bot check'))
        self.assertEqual(self.manager(**signed_in, proxy_list='http://1.1.1.1:80').trigger('bot check'),
                         'http://1.1.1.1:80')

    def test_proxies_that_worked_are_tried_first_next_time(self):
        manager = self.manager()
        manager.trigger('rate limit')
        manager.report_success('http://9.9.9.2:80')
        self.assertTrue(wait_for(lambda: not manager.status()['busy']))
        with open(self.path('good.json'), encoding='utf-8') as f:
            self.assertIn('http://9.9.9.2:80', [p['url'] for p in json.load(f)['proxies']])
        later = self.manager(public=['http://9.9.9.7:80'])
        self.assertIn(later.trigger('rate limit'), ['http://9.9.9.1:80', 'http://9.9.9.2:80'])

    def test_own_proxies_are_not_copied_into_the_saved_list(self):
        manager = self.manager(proxy_list='http://me:secret@1.1.1.1:80')
        manager.report_success('http://me:secret@1.1.1.1:80')
        self.assertEqual(manager.list_favorites(), [])
        self.assertEqual([p['url'] for p in manager.list_pool()], ['http://***@1.1.1.1:80'])


if __name__ == '__main__':
    unittest.main()
