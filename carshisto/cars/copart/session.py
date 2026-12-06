"""Authenticated Copart session shared with the web process.

`manage.py update_copart` logs in with Playwright; the web process cannot (no
browser and no interactive login inside a request), so the scraper stores the
logged-in session here and cars/live_refresh.py replays it with plain requests.
Cookies are only accepted by Copart together with the user agent they were
issued to, so both are stored.
"""

import json
import logging
import os
import tempfile
import time

from django.conf import settings

logger = logging.getLogger(__name__)

STORAGE_DIR = os.path.join(settings.BASE_DIR, "cars", "copart", "storage")
SESSION_FILE = os.path.join(STORAGE_DIR, "copart_session.json")
LEGACY_COOKIE_FILE = os.path.join(STORAGE_DIR, "copart_cookie.txt")

DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)


def _cookie_header(cookies):
    return "; ".join(
        f"{c['name']}={c['value']}"
        for c in cookies
        if "copart" in str(c.get("domain") or "") and c.get("name")
    )


def save_session(cookies, user_agent):
    """Persist a logged-in Copart session for the web process to reuse."""
    cookie = _cookie_header(cookies)
    if not cookie:
        logger.warning("Copart login produced no copart.com cookies")
        return
    payload = {
        "cookie": cookie,
        "user_agent": user_agent or DEFAULT_USER_AGENT,
        "saved_at": time.time(),
    }
    os.makedirs(STORAGE_DIR, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=STORAGE_DIR, prefix=".copart_session")
    try:
        with os.fdopen(fd, "w") as handle:
            json.dump(payload, handle)
        # The scraper usually runs as root while gunicorn runs as the web
        # user; a private mode makes the web process silently fall back to
        # the stale legacy cookie file.
        os.chmod(tmp, 0o644)
        os.replace(tmp, SESSION_FILE)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    logger.info("Stored Copart session for the web process")


def load_session():
    """Return ``(cookie, user_agent)`` for the stored session, or ``None``."""
    try:
        with open(SESSION_FILE) as handle:
            payload = json.load(handle)
        cookie = str(payload.get("cookie") or "").strip()
        if cookie:
            return cookie, str(
                payload.get("user_agent") or DEFAULT_USER_AGENT
            )
    except FileNotFoundError:
        logger.warning(
            "No Copart session stored yet (%s); run "
            "manage.py refresh_copart_session",
            SESSION_FILE,
        )
    except Exception:
        logger.warning("Unreadable Copart session file", exc_info=True)

    try:
        with open(LEGACY_COOKIE_FILE) as handle:
            cookie = handle.read().strip()
        if cookie:
            logger.warning(
                "Falling back to the legacy Copart cookie file; it is no "
                "longer refreshed by any scraper and is likely expired"
            )
            return cookie, DEFAULT_USER_AGENT
    except FileNotFoundError:
        pass
    except Exception:
        logger.warning("Unreadable Copart cookie file", exc_info=True)
    return None
