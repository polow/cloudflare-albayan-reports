from pathlib import Path

from playwright.sync_api import sync_playwright

from django.conf import settings


STORAGE_DIR = Path(__file__).resolve().parent / "storage"

STATE_FILE = STORAGE_DIR / "copart_state.json"
COOKIE_FILE = STORAGE_DIR / "copart_cookie.txt"


class CopartAuthenticator:

    def login(self):

        STORAGE_DIR.mkdir(exist_ok=True)

        with sync_playwright() as p:

            browser = p.chromium.launch(
                headless=False,
                slow_mo=50,
            )

            context = browser.new_context()

            page = context.new_page()

            page.goto("https://www.copart.com/login")

            page.locator("#email-member-number").fill(settings.COPART_EMAIL)
            page.locator("#member-password").fill(settings.COPART_PASSWORD)

            page.get_by_role("button", name="Sign in").click()

            page.wait_for_load_state("networkidle")

            page.wait_for_timeout(8000)

            print("Logged in:", page.url)

            context.storage_state(path=str(STATE_FILE))

            cookies = context.cookies()

            cookie_header = "; ".join(
                f"{cookie['name']}={cookie['value']}"
                for cookie in cookies
            )

            COOKIE_FILE.write_text(
                cookie_header,
                encoding="utf-8",
            )

            print(f"Saved {len(cookies)} cookies")

            browser.close()

        return COOKIE_FILE