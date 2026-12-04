import json
import os
import tempfile
import time
from threading import Lock

from playwright.sync_api import sync_playwright, expect
from django.conf import settings

from .session import save_session
from .exceptions import (
    BotDetectedError,
    BrowserDisconnectedError,
    SessionExpiredError,
)

# Surface known login challenges immediately so the updater can stop
# without repeatedly retrying a blocked login page.
LOGIN_ATTEMPTS = 4
LOGIN_BACKOFF = (60, 60, 60)

STORAGE_DIR = os.path.join(settings.BASE_DIR, "cars", "copart", "storage")
BROWSER_STATE_FILE = os.path.join(STORAGE_DIR, "copart_browser_state.json")
BROWSER_STATE_LOCK = Lock()


class BrowserStatePersistenceError(RuntimeError):
    """Raised when an authenticated Playwright state cannot be persisted."""


class CopartBrowser:

    def __init__(self):
        self.playwright = None
        self.browser = None
        self.context = None
        self.page = None
        self.user_agent = None



    @staticmethod
    def has_saved_state():
        """Return whether a persisted Playwright browser state exists."""
        return os.path.isfile(BROWSER_STATE_FILE)

    def restore_session(self):
        """Restore saved browser state and require buyerNumber validation.

        A missing/corrupt state, network failure, or bot challenge is not
        treated as proof of an expired login. Only check_session() raising
        SessionExpiredError permits the caller to perform a credential login.
        """
        if not self.has_saved_state():
            raise FileNotFoundError(
                f"Saved Copart browser state does not exist: {BROWSER_STATE_FILE}"
            )

        try:
            self.playwright = sync_playwright().start()
            self.browser = self.playwright.chromium.launch(
                headless=False,
                slow_mo=50,
            )
            self.context = self.browser.new_context(
                storage_state=BROWSER_STATE_FILE
            )
            self.page = self.context.new_page()
            self.page.goto(
                "https://www.copart.com/dashboard",
                timeout=65000,
                wait_until="domcontentloaded",
            )

            page_title = (self.page.title() or "").strip()
            page_url = (self.page.url or "").lower()

            self.user_agent = self.page.evaluate(
                "() => navigator.userAgent"
            )

            # Validate authentication using buyerNumber BEFORE interpreting
            # the dashboard page title or URL. A blank/challenge-like UI page
            # alone does not prove that the saved session has expired.
            from .api import CopartAPI
            CopartAPI(self).check_session()

            if not page_title or "/vpwarding-" in page_url:
                print(
                    "WARNING: Copart dashboard navigation returned a "
                    "blank or challenge-like page, but buyerNumber was "
                    "verified. Reusing the authenticated saved session."
                )

            print("Reused saved Copart session (buyerNumber verified)")
            self.store_session()
            return self
        except Exception:
            self.close()
            raise

    def relogin(self):
        """Recover from saved state first; log in only after buyerNumber fails."""
        self.close()
        replacement = CopartBrowser()
        if not replacement.has_saved_state():
            raise BrowserDisconnectedError(
                "No saved Copart browser state is available; refusing an "
                "unverified automatic credential login"
            )
        try:
            return replacement.restore_session()
        except SessionExpiredError:
            replacement.close()
            return CopartBrowser().login()


    def login(self):

        for attempt in range(1, LOGIN_ATTEMPTS + 1):
            try:
                return self._login_once()
            except (BotDetectedError, BrowserStatePersistenceError):
                # A challenge or state-write failure must not trigger another login.
                self.close()
                raise
            except Exception as exc:
                # A failed attempt leaves a browser and a challenged context
                # behind; the next try needs clean cookies to have a chance.
                self.close()
                if attempt == LOGIN_ATTEMPTS:
                    raise
                pause = LOGIN_BACKOFF[
                    min(attempt - 1, len(LOGIN_BACKOFF) - 1)
                ]
                print(
                    f"Copart login attempt {attempt}/{LOGIN_ATTEMPTS} "
                    f"failed ({type(exc).__name__}); retrying in "
                    f"{pause // 60} min"
                )
                time.sleep(pause)

    def _login_once(self):

        self.playwright = sync_playwright().start()

        self.browser = self.playwright.chromium.launch(
            headless=False,
            slow_mo=50,
        )

        self.context = self.browser.new_context()

        self.page = self.context.new_page()

        self.page.goto(
            "https://www.copart.com/login",
            timeout=65000,
            wait_until="domcontentloaded",
        )

        page_title = (self.page.title() or "").strip()
        print("URL:", self.page.url)
        print("Title:", page_title)

        # Capture user agent before login navigation begins.
        self.user_agent = self.page.evaluate(
            "() => navigator.userAgent"
        )

        self.page.screenshot(path="copart_login_debug.png", full_page=True)

        # Copart challenge pages observed during testing have an empty title.
        # A normal Copart title allows the login flow to continue.
        page_url = (self.page.url or "").lower()

        if not page_title or "/vpwarding-" in page_url:
            raise BotDetectedError(
                "Copart login page returned a bot challenge "
                f"(title={page_title!r})"
            )

        email = self.page.locator("#email-member-number")



        expect(email).to_be_visible(timeout=20000)
        self.page.locator("#email-member-number").fill(
            settings.COPART_EMAIL
        , timeout=65000)

        self.page.locator("#member-password").fill(
            settings.COPART_PASSWORD
        , timeout=65000)

        self.page.get_by_role("button",name="Sign in",exact=True,).click()
        # self.page.get_by_role("button", name="Sign in").click()

        self.page.wait_for_url("**/dashboard",
        timeout=30000)


        # Do not trust the dashboard redirect alone. Copart's buyer number is
        # the authoritative indicator that the authenticated session works.
        from .api import CopartAPI
        CopartAPI(self).check_session()

        print("Logged into Copart (buyerNumber verified)")

        self.store_session()

        return self

    def refresh_page(self):
        """Recycle the long-lived renderer while preserving context cookies."""
        if self.browser is None or self.context is None:
            raise BrowserDisconnectedError("Copart browser context is unavailable")
        try:
            if not self.browser.is_connected():
                raise BrowserDisconnectedError("Copart Chromium browser is disconnected")
            if self.page is not None and not self.page.is_closed():
                self.page.close()
            self.page = self.context.new_page()
            self.page.goto(
                "https://www.copart.com/dashboard",
                timeout=65000,
                wait_until="domcontentloaded",
            )
            page_url = (self.page.url or "").lower()
            page_title = (self.page.title() or "").strip()

            # The authenticated contact endpoint is authoritative. Do not
            # reject a reusable session solely because the UI title is blank.
            from .api import CopartAPI
            CopartAPI(self).check_session()

            if not page_title or "/vpwarding-" in page_url:
                print(
                    "WARNING: Copart page recycle returned a blank or "
                    "challenge-like page, but buyerNumber was verified."
                )
            return self
        except (
            BotDetectedError,
            SessionExpiredError,
            BrowserDisconnectedError,
            BrowserStatePersistenceError,
        ):
            raise
        except Exception as exc:
            raise BrowserDisconnectedError(
                f"Could not recycle Copart page: {type(exc).__name__}: {exc}"
            ) from exc

    def save_browser_state(self):
        """Atomically persist Playwright cookies and localStorage (mode 0600)."""
        if self.context is None:
            raise BrowserStatePersistenceError(
                "Cannot save Copart browser state: context is unavailable"
            )

        tmp_path = None
        try:
            state = self.context.storage_state()
            os.makedirs(STORAGE_DIR, exist_ok=True)
            with BROWSER_STATE_LOCK:
                fd, tmp_path = tempfile.mkstemp(
                    dir=STORAGE_DIR,
                    prefix=".copart_browser_state.",
                )
                with os.fdopen(fd, "w", encoding="utf-8") as handle:
                    json.dump(state, handle)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.chmod(tmp_path, 0o600)
                os.replace(tmp_path, BROWSER_STATE_FILE)
                tmp_path = None
                os.chmod(BROWSER_STATE_FILE, 0o600)
        except Exception as exc:
            if tmp_path:
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass
            raise BrowserStatePersistenceError(
                f"Could not persist Copart browser state: {type(exc).__name__}: {exc}"
            ) from exc

    def store_session(self):
        """Store web-process cookies and private Playwright browser state."""
        try:
            cookies = self.context.cookies()
            save_session(cookies, self.user_agent)
        except Exception as exc:
            # Keep the existing web-process session behavior; browser-state
            # persistence below is mandatory for safe multi-worker reuse.
            print("Could not store Copart web-process session:", exc)

        self.save_browser_state()

    def close(self):

        try:
            if self.page:
                self.page.close()
        except Exception:
            pass

        try:
            if self.context:
                self.context.close()
        except Exception:
            pass

        try:
            if self.browser:
                self.browser.close()
        except Exception:
            pass

        try:
            if self.playwright:
                self.playwright.stop()
        except Exception:
            pass

        self.page = None
        self.context = None
        self.browser = None
        self.playwright = None