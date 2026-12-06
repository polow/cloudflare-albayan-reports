from django.core.management import call_command
import json
import logging
import os
import requests
import subprocess
import sys
import threading
from bs4 import BeautifulSoup
from http.cookies import SimpleCookie


class IaaiSessionExpiredError(Exception):
    """Raised when IAAI cookies are expired or invalid."""
    pass



logger = logging.getLogger(__name__)

COOKIE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "iaaicookie.txt")
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 Chrome/117.0.0 Safari/537.36"
)

session = requests.Session()
session.headers.update({"User-Agent": USER_AGENT})

# Synchronizes cookie-file reloads across updater threads.
_COOKIE_STATE_LOCK = threading.RLock()
_loaded_cookie_signature = None





def runIaaiCookieUpdater():
    """Load valid cookies even if one unrelated cookie has an unusual value."""
    if not os.path.exists(COOKIE_FILE):
        return {}

    with open(COOKIE_FILE, "r") as f:
        raw = f.read().strip()

    if not raw:
        return {}

    cookies = {}

    for part in raw.split(";"):
        part = part.strip()
        if not part:
            continue

        parsed = SimpleCookie()
        try:
            parsed.load(part)
        except Exception:
            continue

        for name, morsel in parsed.items():
            cookies[name] = morsel.value

    return cookies

def _cookie_file_signature():
    try:
        stat = os.stat(COOKIE_FILE)
        return stat.st_mtime_ns, stat.st_size
    except OSError:
        return None


def _reload_session_cookies_if_changed(force=False):
    """Reload cookies when the browser refresher replaces the cookie file.

    Requests continues using its normal direct VPS network connection.
    """
    global _loaded_cookie_signature

    with _COOKIE_STATE_LOCK:
        before = _cookie_file_signature()

        if before is None:
            return False

        if not force and before == _loaded_cookie_signature:
            return False

        cookies = runIaaiCookieUpdater()
        after = _cookie_file_signature()

        # Avoid loading a file while the browser is replacing it.
        if before != after or not cookies:
            return False

        jar = requests.cookies.RequestsCookieJar()

        # Restrict IAAI authentication cookies to IAAI domains.
        # Never send them to unrelated hosts.
        for name, value in cookies.items():
            jar.set(
                name,
                value,
                domain=".iaai.com",
                path="/",
                secure=True,
            )

        # Replace the jar rather than gradually mixing old and new cookies.
        session.cookies = jar
        _loaded_cookie_signature = after

        logger.info(
            "Reloaded IAAI cookies after cookie-file update."
        )
        return True


def reset_session():
    global session, _loaded_cookie_signature

    with _COOKIE_STATE_LOCK:
        try:
            session.close()
        except Exception:
            pass

        session = requests.Session()
        session.headers.update({"User-Agent": USER_AGENT})

        _loaded_cookie_signature = None
        _reload_session_cookies_if_changed(force=True)


def refresh_iaai_cookies():
    raise RuntimeError(
        "Regular IAAI cookies are desktop-managed. "
        "VPS cookie refresh is disabled."
    )

def getIaaiInfo(lot_url, retry=False):
    try:
        _reload_session_cookies_if_changed()

        r = session.get(lot_url, timeout=45)
        r.raise_for_status()
        soup = BeautifulSoup(r.text, "html.parser")

        if soup.title and soup.title.text.strip() == "DetailsNotFoundView":
            return "Sold"

        script_tag = soup.find("script", {"type": "application/json", "id": "ProductDetailsVM"})
        if not script_tag:
            return "Script error"

        json_data = json.loads(script_tag.text.strip())

        vin = (
            json_data
            .get("inventoryView", {})
            .get("attributes", {})
            .get("VIN", "")
        )

        # Only this VIN suffix indicates an expired IAAI session.
        if isinstance(vin, str) and vin.endswith("**"):
            raise IaaiSessionExpiredError(
                f"IAAI returned masked VIN for {lot_url}"
            )

        return json_data

    except IaaiSessionExpiredError:
        raise

    except Exception as e:
        if not retry:
            logger.warning(f"Retrying {lot_url} due to error: {e}")
            reset_session()
            return getIaaiInfo(lot_url, retry=True)

        return f"Script error: {e}"
