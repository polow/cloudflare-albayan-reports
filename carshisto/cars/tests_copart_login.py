"""Login retry: a challenged Copart login backs off instead of dying."""

from unittest import mock

from django.test import SimpleTestCase

from cars.copart import browser as browser_module
from cars.copart.browser import CopartBrowser


class LoginRetryTests(SimpleTestCase):

    def setUp(self):
        self.sleeps = []
        patcher = mock.patch.object(
            browser_module.time, 'sleep', self.sleeps.append
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_a_challenged_login_retries_after_a_pause(self):
        browser = CopartBrowser()
        attempts = []

        def once():
            attempts.append(1)
            if len(attempts) < 3:
                raise AssertionError('Locator expected to be visible')
            return browser

        with mock.patch.object(browser, '_login_once', once), \
                mock.patch.object(browser, 'close') as close:
            self.assertIs(browser.login(), browser)

        self.assertEqual(len(attempts), 3)
        self.assertEqual(self.sleeps, list(browser_module.LOGIN_BACKOFF))
        self.assertEqual(close.call_count, 2)

    def test_the_last_failure_is_raised(self):
        browser = CopartBrowser()

        def once():
            raise AssertionError('Locator expected to be visible')

        with mock.patch.object(browser, '_login_once', once), \
                mock.patch.object(browser, 'close'):
            with self.assertRaises(AssertionError):
                browser.login()

        self.assertEqual(
            len(self.sleeps), browser_module.LOGIN_ATTEMPTS - 1
        )

    def test_a_clean_login_does_not_sleep(self):
        browser = CopartBrowser()

        with mock.patch.object(browser, '_login_once', lambda: browser):
            browser.login()

        self.assertEqual(self.sleeps, [])
