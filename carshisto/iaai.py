# from playwright.sync_api import sync_playwright
import os
os.environ["PLAYWRIGHT_BROWSERS_PATH"] = "/root/.cache/ms-playwright"
import re
import time
import random
import signal
import threading
from bs4 import BeautifulSoup as bs
from playwright.sync_api import sync_playwright, Playwright, expect
import traceback
import tempfile

try:  # optional: only needed by the legacy CDP-based variants below
    from playwright_stealth import stealth_sync
except Exception:  # pragma: no cover - stealth is best-effort
    def stealth_sync(page):  # type: ignore
        return None

try:  # optional: only needed by the legacy CDP-based variants below
    from seleniumbase import sb_cdp
except Exception:  # pragma: no cover - seleniumbase is optional
    sb_cdp = None



# =========================
# CAPTCHA / BOT DETECTION
# =========================
# Word-boundary match so we don't false-positive on legitimate URLs that merely
# *contain* these tokens — e.g. IAAI's OIDC login URL has a `code_challenge`
# query param, which must NOT be treated as a bot "challenge" page.
_CAPTCHA_URL_RE = re.compile(r"\b(captcha|challenge|bot)\b", re.IGNORECASE)


def wait_for_manual_challenge(page, timeout_seconds=300):
    print(
        "⚠️ Challenge/block detected. If an interactive challenge is shown, "
        "complete it manually in the visible browser."
    )
    print(f"⏳ Waiting up to {timeout_seconds} seconds...")

    deadline = time.monotonic() + timeout_seconds

    while time.monotonic() < deadline:
        try:
            page.wait_for_timeout(1000)

            if page.is_closed():
                print("🚫 Browser page was closed.")
                return False

            blocked = (
                incapsula_detected(page)
                or is_captcha_page(page)
                or akamai_detected(page)
            )

            if not blocked:
                print("✅ Previous block indicators are no longer detected.")
                return True

        except Exception as exc:
            print(f"⚠️ Challenge wait error: {exc}")
            return False

    print("🚫 Challenge wait timed out.")
    return False


def is_captcha_page(page) -> bool:
    try:
        # Akamai block page
        h1 = page.locator("h1").first
        if h1.count() and "Pardon Our Interruption" in h1.inner_text():
            return True

        # URL indicators
        if _CAPTCHA_URL_RE.search(page.url or ""):
            return True

        # hCaptcha
        if page.locator('iframe[src*="hcaptcha.com"]').count() > 0:
            return True

        # reCAPTCHA
        if page.locator('iframe[src*="recaptcha"]').count() > 0:
            return True

        # Akamai / Bot Manager scripts
        if page.locator('script[src*="akamai"]').count() > 0:
            return True

    except Exception:
        pass

    return False


def akamai_detected(page) -> bool:
    try:
        return page.evaluate("""
            () => !!(
                window._abck ||
                window.bmak ||
                document.cookie.includes('_abck')
            )
        """)
    except Exception:
        return False


# IAAI sits behind Imperva Incapsula (NOT Akamai). The block / challenge page
# contains these tell-tale markers. We detect them on the rendered HTML so the
# scraper can fail loudly instead of silently saving anonymous cookies.
INCAPSULA_MARKERS = (
    "_Incapsula_Resource",
    "Incapsula incident",
    "Request unsuccessful",
    "visid_incap",
    "Pardon Our Interruption",
)

# <meta name="ROBOTS" content="NOINDEX,NOFOLLOW"> is emitted by Incapsula's
# interstitial ("Pardon Our Interruption" / "Request unsuccessful") pages.
_ROBOTS_NOINDEX_RE = re.compile(
    r"""<meta[^>]+name=["']?robots["']?[^>]*content=["'][^"']*noindex""",
    re.IGNORECASE,
)


def incapsula_detected(page) -> bool:
    """Return True when the page looks like an Imperva Incapsula block/challenge.

    Inspects the rendered HTML for known Incapsula markers and for the
    NOINDEX robots meta tag that Incapsula interstitials emit. Accepts any
    object exposing a ``content()`` callable (real Playwright page or a stub).
    """
    try:
        html = page.content()
    except Exception:
        return False

    if not html:
        return False

    lowered = html.lower()
    for marker in INCAPSULA_MARKERS:
        if marker.lower() in lowered:
            return True

    if _ROBOTS_NOINDEX_RE.search(html):
        return True

    return False


def dump_fingerprint(page) -> dict:
    """Print the browser fingerprint signals Incapsula uses to flag automation.

    Returns the collected values as a dict (also useful for tests / logging).
    """
    try:
        fp = page.evaluate(
            """
            () => {
                let renderer = null;
                try {
                    const canvas = document.createElement('canvas');
                    const gl = canvas.getContext('webgl') ||
                               canvas.getContext('experimental-webgl');
                    if (gl) {
                        const ext = gl.getExtension('WEBGL_debug_renderer_info');
                        renderer = ext
                            ? gl.getParameter(ext.UNMASKED_RENDERER_WEBGL)
                            : gl.getParameter(gl.RENDERER);
                    }
                } catch (e) { renderer = 'error: ' + e; }
                return {
                    webdriver: navigator.webdriver,
                    userAgent: navigator.userAgent,
                    plugins: navigator.plugins ? navigator.plugins.length : null,
                    languages: navigator.languages,
                    webglRenderer: renderer,
                    hardwareConcurrency: navigator.hardwareConcurrency,
                    screen: {
                        width: screen.width,
                        height: screen.height,
                        availWidth: screen.availWidth,
                        availHeight: screen.availHeight,
                    },
                };
            }
            """
        )
    except Exception as e:  # pragma: no cover - depends on live browser
        print(f"⚠️  dump_fingerprint failed: {e}")
        return {}

    print("──────────── FINGERPRINT ────────────")
    print(f"navigator.webdriver          : {fp.get('webdriver')}")
    print(f"navigator.userAgent          : {fp.get('userAgent')}")
    print(f"navigator.plugins.length     : {fp.get('plugins')}")
    print(f"navigator.languages          : {fp.get('languages')}")
    print(f"WebGL UNMASKED_RENDERER      : {fp.get('webglRenderer')}")
    print(f"navigator.hardwareConcurrency: {fp.get('hardwareConcurrency')}")
    print(f"screen                       : {fp.get('screen')}")
    print("─────────────────────────────────────")
    return fp


def _settle(page, timeout=15000):
    """Best-effort wait for the network to go idle.

    IAAI keeps long-lived connections open (telemetry / polling) so
    ``networkidle`` frequently never fires — swallow the timeout instead of
    crashing the whole login, falling back to a short fixed pause.
    """
    try:
        page.wait_for_load_state("networkidle", timeout=timeout)
    except Exception:
        time.sleep(3)


def _kill_chromium_descendants():
    """SIGKILL this process's Chromium child processes (Linux /proc only).

    Targets only the browser binaries under ms-playwright — NOT the Playwright
    Node driver — so a graceful ``browser.close()`` / ``p.stop()`` still tears
    down cleanly afterwards. Safe: only descendants of *this* process are
    considered, so concurrent unrelated browsers are untouched.
    """
    try:
        children = {}
        for entry in os.listdir("/proc"):
            if not entry.isdigit():
                continue
            try:
                with open(f"/proc/{entry}/stat") as fh:
                    data = fh.read()
                ppid = int(data[data.rfind(")") + 2:].split()[1])
            except Exception:
                continue
            children.setdefault(ppid, []).append(int(entry))

        descendants = []
        stack = [os.getpid()]
        while stack:
            for child in children.get(stack.pop(), []):
                descendants.append(child)
                stack.append(child)

        for pid in descendants:
            try:
                with open(f"/proc/{pid}/cmdline", "rb") as fh:
                    cmd = fh.read().decode("utf-8", "ignore")
            except Exception:
                continue
            if ("chrome" in cmd or "headless_shell" in cmd) and "node" not in cmd:
                try:
                    os.kill(pid, signal.SIGKILL)
                except Exception:
                    pass
    except Exception:
        pass


def _close_browser(browser, timeout=20):
    """Close the browser without hanging for minutes.

    On some hosts (strict egress firewalls), Chromium's teardown blocks for
    minutes flushing background connections after cookies are already saved.
    Playwright's sync API is not thread-safe, so ``browser.close()`` must run
    on the calling thread; a watchdog thread (which only issues a SIGKILL — a
    thread-safe OS call) force-kills Chromium if the close stalls past
    ``timeout``, which unblocks the close so the Node driver shuts down
    promptly.
    """
    if browser is None:
        return
    done = threading.Event()

    def _watchdog():
        if not done.wait(timeout):
            print("⚠️  browser.close() stalled — force-killing Chromium")
            _kill_chromium_descendants()

    watchdog = threading.Thread(target=_watchdog, daemon=True)
    watchdog.start()
    try:
        context.close()
    except Exception:
        pass
    finally:
        done.set()



def _navigate_wait_for_render(page, url, timeout_ms=90000):
    """
    Navigate without waiting indefinitely for DOMContentLoaded.
    Wait for a usable document, login form, or a recognizable block page.
    """
    print(f"🌐 Opening {url}", flush=True)

    response = None
    navigation_error = None

    try:
        response = page.goto(
            url,
            wait_until="commit",
            timeout=45000,
        )
        if response is not None:
            print(
                f"HTTP response: {response.status}",
                flush=True,
            )
    except Exception as exc:
        navigation_error = exc
        print(
            f"⚠️ Initial navigation warning: "
            f"{type(exc).__name__}: {str(exc)[:250]}",
            flush=True,
        )
        if page.is_closed() or page.url in ("", "about:blank"):
            raise

    try:
        page.wait_for_load_state(
            "domcontentloaded",
            timeout=30000,
        )
    except Exception:
        print(
            "⏳ DOMContentLoaded has not fired yet; "
            "checking the rendered page directly.",
            flush=True,
        )

    deadline = time.monotonic() + (timeout_ms / 1000)
    rendered = False

    while time.monotonic() < deadline:
        if page.is_closed():
            raise RuntimeError("IAAI browser page was closed.")

        if incapsula_detected(page):
            print(
                "⚠️ Incapsula response detected during navigation. "
                "Leaving the visible page available for inspection.",
                flush=True,
            )
            return response

        try:
            state = page.evaluate("""
                () => ({
                    readyState: document.readyState,
                    bodyVisible: !!(
                        document.body &&
                        document.body.innerText.trim()
                    ),
                    bodyLength: document.body
                        ? document.body.innerText.length : 0
                })
            """)
        except Exception:
            state = {}

        login_visible = _login_form_present(page)

        if (
            state.get("readyState") in ("interactive", "complete")
            and (state.get("bodyVisible") or login_visible)
        ):
            rendered = True
            break

        page.wait_for_timeout(1000)

    if not rendered:
        message = (
            f"IAAI page did not become usable within "
            f"{timeout_ms // 1000} seconds. "
            f"URL={page.url!r}"
        )
        print("🚫 " + message, flush=True)

        if navigation_error is not None:
            raise navigation_error

        raise TimeoutError(message)

    print(
        "✅ Page rendered: "
        f"state={state.get('readyState')}, "
        f"body_length={state.get('bodyLength')}, "
        f"login_form={_login_form_present(page)}, "
        f"url={page.url}",
        flush=True,
    )

    return response


def _login_form_present(page) -> bool:
    """True if the IAAI login form (email/password inputs) is still on screen."""
    try:
        if page.locator("input#Email").count() and page.locator("input#Password").count():
            return True
        if page.locator("input#Password").count():
            return True
    except Exception:
        pass
    return False


def _proxy_from_env():
    """Build a Playwright ``proxy=`` dict from env vars, or None if unset.

    Datacenter / VPS IPs are reputation-scored by Incapsula, so a
    residential/ISP proxy is often required. Configure with:
        IAAI_PROXY_SERVER   e.g. "http://proxy.host:8000"
        IAAI_PROXY_USERNAME (optional)
        IAAI_PROXY_PASSWORD (optional)
    """
    server = os.getenv("IAAI_PROXY_SERVER")
    if not server:
        return None
    proxy = {"server": server}
    username = os.getenv("IAAI_PROXY_USERNAME")
    password = os.getenv("IAAI_PROXY_PASSWORD")
    if username:
        proxy["username"] = username
    if password:
        proxy["password"] = password
    return proxy


def _spoofed_user_agent(browser) -> str:
    """Return a UA string whose Chrome major matches the real Chromium build.

    Avoids the two classic headless tells: the ``HeadlessChrome`` token and a
    spoofed ``Chrome/120`` that contradicts the actual browser version.
    Override entirely with the ``IAAI_USER_AGENT`` env var.
    """
    override = os.getenv("IAAI_USER_AGENT")
    if override:
        return override

    major = "120"
    try:
        version = browser.version or ""
        if version:
            major = version.split(".")[0]
    except Exception:
        pass

    return (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        f"Chrome/{major}.0.0.0 Safari/537.36"
    )



# NEW

class IAAIPortalStopRetry(RuntimeError):
    """Stop automatic retries on authentication or security failures."""


def _discover_calendar_gateway_with_retry(page, email, password):
    from datetime import datetime
    from zoneinfo import ZoneInfo
    from urllib.parse import urlparse, parse_qs, urljoin

    buying_url = "https://www.iaai.com/marketing/Buying-services"
    calendar_url = "https://www.iaai.com/LiveAuctionsCalendar"

    tz = ZoneInfo("Africa/Tripoli")
    now = datetime.now(tz)
    retry_until = os.getenv("IAAI_CALENDAR_RETRY_UNTIL", "15:15")
    try:
        cutoff_hour, cutoff_minute = (
            int(part) for part in retry_until.split(":", 1)
        )
        if not (0 <= cutoff_hour <= 23 and 0 <= cutoff_minute <= 59):
            raise ValueError
    except (ValueError, TypeError):
        raise ValueError("IAAI_CALENDAR_RETRY_UNTIL must be HH:MM")

    cutoff = now.replace(
        hour=cutoff_hour, minute=cutoff_minute, second=0, microsecond=0
    )
    cutoff_label = f"{cutoff_hour:02d}:{cutoff_minute:02d}"

    # Optional per-browser-attempt limit. Zero preserves unlimited behavior.
    try:
        max_attempts = int(os.getenv("IAAI_CALENDAR_MAX_ATTEMPTS", "0"))
        retry_delay = int(os.getenv("IAAI_CALENDAR_RETRY_DELAY_SECONDS", "150"))
        if max_attempts < 0 or retry_delay < 1:
            raise ValueError
    except (ValueError, TypeError):
        raise ValueError(
            "IAAI_CALENDAR_MAX_ATTEMPTS must be >= 0 and "
            "IAAI_CALENDAR_RETRY_DELAY_SECONDS must be >= 1"
        )

    def check_block(stage):
        if (
            incapsula_detected(page)
            or is_captcha_page(page)
            or akamai_detected(page)
        ):
            raise IAAIPortalStopRetry(
                f"{stage}: security challenge/block detected"
            )

    def navigate_checked(url, stage, expected_path=None):
        # At most one login submission per navigation attempt.
        for login_attempt in range(2):
            response = page.goto(
                url,
                wait_until="domcontentloaded",
                timeout=45000,
            )

            check_block(stage)

            status = response.status if response else None

            if status == 429 or (status is not None and status >= 500):
                try:
                    loc = urlparse(page.url)
                    title = page.title().strip()
                    body = " ".join(
                        page.locator("body").inner_text(timeout=3000).split()
                    )[:240]
                    html = page.content().lower()
                    markers = [
                        marker for marker in (
                            "incapsula",
                            "request unsuccessful",
                            "internal server error",
                            "pardon our interruption",
                        )
                        if marker in html
                    ]
                    print(
                        f"{stage} HTTP diagnostics: status={status}, "
                        f"location={loc.hostname}{loc.path}, "
                        f"title={title!r}, markers={markers}, "
                        f"body_prefix={body!r}",
                        flush=True,
                    )
                    page.screenshot(
                        path=f"iaai_{stage.lower().replace(' ', '_')}_http_{status}.png"
                    )
                except Exception as diagnostic_error:
                    print(
                        f"{stage} diagnostic collection failed: "
                        f"{type(diagnostic_error).__name__}",
                        flush=True,
                    )
                raise RuntimeError(f"{stage}: transient HTTP {status}")

            if status is not None and status >= 400:
                raise IAAIPortalStopRetry(
                    f"{stage}: non-retryable HTTP {status}"
                )

            loc = urlparse(page.url)
            login_form = _login_form_present(page)

            if loc.hostname == "login.iaai.com" or login_form:
                if (
                    login_attempt == 0
                    and login_form
                    and email
                    and password
                ):
                    page.locator("input#Email").fill(email)
                    page.locator("input#Password").fill(password)
                    page.get_by_role(
                        "button", name="Log in"
                    ).click(timeout=15000)

                    _settle(page, timeout=15000)
                    page.wait_for_timeout(4000)
                    check_block("post-login")

                    if _login_form_present(page):
                        raise IAAIPortalStopRetry(
                            "Login form remains after submitting credentials"
                        )

                    # Revisit the requested page with the resulting session.
                    continue

                raise IAAIPortalStopRetry(
                    f"{stage}: redirected to login or login is still required"
                )

            if loc.hostname != "www.iaai.com":
                raise RuntimeError(
                    f"{stage}: unexpected host {loc.hostname}"
                )

            if page.title().strip().lower() == "error":
                raise RuntimeError(f"{stage}: page title is Error")

            if expected_path and loc.path.rstrip("/") != expected_path:
                raise RuntimeError(
                    f"{stage}: unexpected page path {loc.path}"
                )

            return response

        raise IAAIPortalStopRetry(
            f"{stage}: unable to establish a usable session"
        )

    attempt = 0

    while True:
        attempt += 1

        step = "attempt setup"
        try:
            print(f"=== CALENDAR DISCOVERY ATTEMPT {attempt} ===")

            # Start from a normal page, not the previous Error page.
            step = "Buying Services navigation"
            navigate_checked(buying_url, "Buying Services")

            # Revisit the calendar on every attempt.
            step = "Calendar navigation"
            navigate_checked(
                calendar_url,
                "Calendar",
                expected_path="/LiveAuctionsCalendar",
            )

            step = "waiting for #ddrAuctionDate"
            date_select = page.locator("#ddrAuctionDate")
            date_select.wait_for(state="visible", timeout=15000)

            step = "waiting for #dvListLiveAuctionsContainer"
            result_grid = page.locator("#dvListLiveAuctionsContainer")
            result_grid.wait_for(state="attached", timeout=15000)

            step = "reading calendar date options"
            date_options = date_select.evaluate("""
                select => Array.from(select.options).map((o, index) => ({
                    value: o.value,
                    text: (o.textContent || "").trim(),
                    selected: o.selected,
                    index
                }))
            """)

            target_date = next(
                (item for item in date_options if item["selected"]),
                None,
            )

            if target_date is None:
                raise RuntimeError("Calendar has no selected auction date")

            step = "finding Join Auction links"
            gateway_links = page.locator(
                'a[href*="AuctionGateway"], '
                'a[href*="AuctionScheduleId"]'
            )

            gateway_url = None
            gateway_link = None
            gateway_details = None

            for index in range(gateway_links.count()):
                link = gateway_links.nth(index)

                if not link.is_visible():
                    continue

                link_text = " ".join(link.inner_text().split())
                if "join auction" not in link_text.lower():
                    continue

                raw_href = link.get_attribute("href")
                if not raw_href:
                    continue

                candidate_url = urljoin(page.url, raw_href)
                parsed = urlparse(candidate_url)
                query = parse_qs(parsed.query)

                schedule_id = query.get(
                    "AuctionScheduleId", [""]
                )[0].strip()
                branch_name = query.get("BranchName", [""])[0].strip()
                tenant = query.get("Tenant", [""])[0].strip()

                valid = (
                    parsed.scheme == "https"
                    and parsed.hostname == "www.iaai.com"
                    and parsed.path.lower().rstrip("/") == "/auctiongateway"
                    and bool(re.fullmatch(r"[0-9]+", schedule_id))
                    and bool(branch_name)
                    and bool(tenant)
                )

                if not valid:
                    continue

                gateway_url = candidate_url
                gateway_link = link
                gateway_details = {
                    "host": parsed.hostname,
                    "path": parsed.path,
                    "AuctionScheduleId": schedule_id,
                    "BranchName": branch_name,
                    "Tenant": tenant,
                }
                break

            if gateway_link is None:
                raise RuntimeError(
                    "Calendar loaded but no valid visible Join Auction link "
                    f"was found for {target_date['text']}"
                )

            print("Calendar ready; selected date:", target_date["text"])
            print("Selected dynamic gateway:", gateway_details)

            return (
                target_date,
                gateway_url,
                gateway_link,
                gateway_details,
            )

        except IAAIPortalStopRetry:
            # Never hammer the site or retry through a security challenge.
            raise

        except Exception as exc:
            if max_attempts and attempt >= max_attempts:
                raise RuntimeError(
                    f"Calendar attempt limit reached ({attempt}); "
                    "returning control to the portal retry controller"
                ) from exc

            now = datetime.now(tz)

            if now >= cutoff:
                raise RuntimeError(
                    f"Calendar retries ended at {cutoff_label} Tripoli time "
                    f"after {attempt} attempts"
                ) from exc

            remaining = max(1, int((cutoff - now).total_seconds()))
            delay = min(retry_delay, remaining)

            # Avoid printing full navigation errors, which might contain URLs.
            print(
                f"Calendar attempt {attempt} failed at {step}: "
                f"{type(exc).__name__}: {str(exc)[:350]}; "
                f"retrying in {delay} seconds.",
                flush=True,
            )
            try:
                loc = urlparse(page.url)
                gateway_link_count = page.locator(
                    'a[href*="AuctionGateway"], a[href*="AuctionScheduleId"]'
                ).count()
                print(
                    "Calendar diagnostics:",
                    f"host={loc.hostname}",
                    f"path={loc.path}",
                    f"title={page.title().strip()!r}",
                    f"date_selector_count={page.locator('#ddrAuctionDate').count()}",
                    f"grid_count={page.locator('#dvListLiveAuctionsContainer').count()}",
                    f"gateway_link_count={gateway_link_count}",
                    flush=True,
                )
            except Exception as diagnostic_error:
                print(
                    "Calendar diagnostics unavailable:",
                    type(diagnostic_error).__name__,
                    flush=True,
                )
            time.sleep(delay)





# =========================
# MAIN FUNCTION
# =========================
def getIaaiCookies(headless=None, output_path=None, state_path=None):

    import shutil

    if output_path is None:
        output_path = os.getenv("IAAI_COOKIE_FILE") or "iaaicookie.txt"
    if state_path is None:
        state_path = os.path.join(
            os.path.dirname(os.path.abspath(output_path)),
            "iaai_state.json",
        )

    email = os.getenv("IAAI_EMAIL")
    password = os.getenv("IAAI_PASSWORD")

    if not email or not password:
        print(
            "🚫 IAAI credentials missing — set IAAI_EMAIL and IAAI_PASSWORD env vars. "
            "Refusing to run with placeholder credentials."
        )
        return None

    proxy = _proxy_from_env()

    with sync_playwright() as p:
        launch_args = [
            "--disable-blink-features=AutomationControlled",
            "--no-sandbox",
            "--disable-dev-shm-usage",
        ]

        print(
            f"▶️  launch (headless={headless}, "
            f"proxy={'yes' if proxy else 'no'})"
        )

        profile_dir = tempfile.mkdtemp(prefix="iaai_profile_")
        browser = None
        context = None

        try:
            browser = p.chromium.launch(
                headless=False,
                args=launch_args,
                proxy=proxy,
            )

            context_options = {}
            if os.path.isfile(state_path) and os.path.getsize(state_path) > 0:
                context_options["storage_state"] = state_path
                print("ℹ️ Loading previously saved browser state")

            context = browser.new_context(**context_options)
            page = context.new_page()

            # =========================
            # OPEN HOME
            # =========================
            print("▶️  goto home https://www.iaai.com")
            _home_url = "https://www.iaai.com"
            _transient_nav_errors = (
                "ERR_CERT_VERIFIER_CHANGED",
                "ERR_NETWORK_CHANGED",
                "ERR_CONNECTION_RESET",
                "ERR_PROXY_CONNECTION_FAILED",
                "ERR_TUNNEL_CONNECTION_FAILED",
                "ERR_SOCKS_CONNECTION_FAILED",
                "ERR_TIMED_OUT",
            )

            for _nav_attempt in range(1, 4):
                try:
                    page.goto(_home_url, wait_until="domcontentloaded", timeout=120000)
                    print(f"✅ IAAI home navigation succeeded (attempt {_nav_attempt}/3)")
                    break
                except Exception as _nav_error:
                    _nav_message = str(_nav_error)
                    _is_transient = any(
                        marker in _nav_message
                        for marker in _transient_nav_errors
                    )

                    if not _is_transient or _nav_attempt == 3:
                        raise

                    _delay = 3 if _nav_attempt == 1 else 8
                    print(
                        f"⚠️ Transient IAAI navigation error "
                        f"({_nav_attempt}/3): {_nav_message[:250]}"
                    )
                    print(f"🔁 Retrying home navigation in {_delay}s")

                    try:
                        page.goto("about:blank", timeout=10000)
                    except Exception:
                        pass

                    time.sleep(_delay)
            time.sleep(6)

            page.mouse.move(300, 400)
            page.mouse.wheel(0, 800)
            time.sleep(4)
            page.wait_for_timeout(8000)

            page.mouse.move(200, 300)
            page.wait_for_timeout(2000)
            page.mouse.wheel(0, 600)
            page.wait_for_timeout(3000)

            print("▶️  goto dashboard https://www.iaai.com/Dashboard/Default")
            page.goto("https://www.iaai.com/Dashboard/Default", wait_until="domcontentloaded", timeout=120000)
            page.wait_for_load_state("domcontentloaded")
            time.sleep(random.uniform(6, 9))
            page.screenshot(path="01_landing.png")

            # =========================
            # PRE-LOGIN BLOCK CHECK
            # =========================
            pre_login_blocked = (
                incapsula_detected(page)
                or is_captcha_page(page)
                or akamai_detected(page)
            )

            if pre_login_blocked:
                page.screenshot(path="captcha_pre_login.png")
                print(f"⚠️ Block detected before login | url={page.url}")

                if not wait_for_manual_challenge(page, timeout_seconds=300):
                    print("🚫 Challenge was not cleared; refusing to continue.")
                    return None

                page.screenshot(path="01_after_manual_challenge.png")

            # =========================
            # LOGIN — only if required
            # =========================

            print("LOGIN DEBUG URL:", page.url)
            print("LOGIN DEBUG TITLE:", page.title())
            print("LOGIN DEBUG FORM:", _login_form_present(page))
            print("LOGIN DEBUG EMAIL COUNT:", page.locator("input#Email").count())
            print("LOGIN DEBUG PASSWORD COUNT:", page.locator("input#Password").count())


            if _login_form_present(page):
                print("▶️ Login form detected; signing in")

                page.fill("input#Email", email)
                time.sleep(random.uniform(1.5, 2.5))

                page.fill("input#Password", password)
                time.sleep(random.uniform(2, 3))

                print("▶️ click login")
                page.get_by_role("button", name="Log in").click()

                _settle(page)
                time.sleep(random.uniform(8, 12))
                page.screenshot(path="02_after_login.png")

            else:
                print(
                    "✅ Login form absent; skipping login submission. "
                    f"url={page.url}"
                )
                page.screenshot(path="02_existing_session.png")


            portal_refresh_enabled = os.getenv(
                "IAAI_ENABLE_PORTAL_REFRESH", "0"
            ).strip().lower() in {"1", "true", "yes", "on"}


            # =========================
            # POST-LOGIN BLOCK CHECK
            # =========================
            if (
                incapsula_detected(page)
                or is_captcha_page(page)
                or akamai_detected(page)
            ):
                page.screenshot(path="captcha_post_login.png")
                print(f"🚫 Block detected after login | url={page.url}")
                return None

            # =========================
            # POST-LOGIN AUTH CHECK
            # =========================

            try:
                post_login_title = page.title().strip()
            except Exception:
                post_login_title = ""

            print(f"ℹ️ post-login title: {post_login_title or '(unavailable)'}")

            if post_login_title.lower() == "error" and not portal_refresh_enabled:
                print("Refusing to save regular cookies from an Error page.")
                return None



            _settle(page)

            print(f"ℹ️  post-login url   : {page.url}")

            try:
                print(f"ℹ️  post-login title : {page.title()}")
            except Exception:
                pass


            if _login_form_present(page):
                page.screenshot(path="captcha_post_login.png")
                print(
                    "🚫 Login form still present. "
                    "Refusing to write anonymous cookies."
                )
                input(
                    "Inspect the browser in VNC. "
                    "After checking the page, press Enter here to close it..."
                )
                return None

            if incapsula_detected(page):
                page.screenshot(path="captcha_post_login.png")
                print(
                    "🚫 Incapsula block after login. "
                    "Refusing to write anonymous cookies."
                )
                return None


            # TEMPORARY: inspect dashboard gateway forms safely.
            print("=== DASHBOARD FORM DISCOVERY ===")

            dashboard_forms = page.locator("form").evaluate_all("""
                forms => forms.map(f => ({
                    action: (() => {
                        try {
                            const u = new URL(f.action, location.href);
                            return u.origin + u.pathname;
                        } catch (_) {
                            return "(unavailable)";
                        }
                    })(),
                    method: f.method,
                    fields: Array.from(f.elements).map(e => ({
                        name: e.name || "",
                        type: e.type || "",
                        value: /token|password|email|csrf|cookie|auth/i.test(e.name || "")
                            ? "[REDACTED]"
                            : (e.value || "").slice(0, 100)
                    }))
                }))
            """)

            print("Dashboard forms:", dashboard_forms)
            print("=== END DASHBOARD FORM DISCOVERY ===")


            from urllib.parse import urlparse, parse_qs, urljoin
            import re

            # =========================
            # SAVE REGULAR IAAI COOKIES FIRST
            # =========================
            regular_cookies = []
            for cookie in context.cookies():
                domain = cookie.get("domain", "").lstrip(".").lower()
                if (
                    (domain == "iaai.com" or domain.endswith(".iaai.com"))
                    and domain != "auctionnow.iaai.com"
                    and not domain.endswith(".auctionnow.iaai.com")
                ):
                    regular_cookies.append(cookie)

            iaai_cookies = "".join(
                f"{cookie['name']}={cookie['value']};"
                for cookie in regular_cookies
            )

            if not iaai_cookies:
                print("🚫 No regular IAAI cookies found; stopping before AuctionNow.")
                return None

            if portal_refresh_enabled:
                print(
                    "Portal-refresh mode: preserving iaaicookie.txt and "
                    "the saved browser state; no regular-cookie files will be written."
                )
            else:
                output_dir = os.path.dirname(os.path.abspath(output_path))
                state_dir = os.path.dirname(os.path.abspath(state_path))
                os.makedirs(output_dir, exist_ok=True)
                os.makedirs(state_dir, exist_ok=True)

                cookie_fd, cookie_tmp = tempfile.mkstemp(
                    prefix=".iaai-cookie-",
                    suffix=".candidate",
                    dir=output_dir,
                )
                state_fd, state_tmp = tempfile.mkstemp(
                    prefix=".iaai-state-",
                    suffix=".candidate",
                    dir=state_dir,
                )
                os.close(state_fd)

                try:
                    with os.fdopen(cookie_fd, "w") as f:
                        f.write(iaai_cookies)

                    os.chmod(cookie_tmp, 0o600)

                    context.storage_state(path=state_tmp)
                    os.chmod(state_tmp, 0o600)

                    os.replace(state_tmp, state_path)
                    os.replace(cookie_tmp, output_path)

                    print(
                        f"✅ Regular IAAI cookies saved -> {output_path} "
                        f"({len(regular_cookies)} cookies)"
                    )
                finally:
                    for tmp_path in (cookie_tmp, state_tmp):
                        try:
                            if os.path.exists(tmp_path):
                                os.remove(tmp_path)
                        except OSError as cleanup_error:
                            print(
                                "⚠️ Temporary-file cleanup failed:",
                                cleanup_error,
                            )

                return iaai_cookies


            print("=== DYNAMIC AUCTION GATEWAY DISCOVERY WITH RETRIES ===")

            (
                target_date,
                gateway_url,
                gateway_link,
                gateway_details,
            ) = _discover_calendar_gateway_with_retry(
                page, email, password
            )

            print(
                "Using currently displayed auction date:",
                target_date["text"],
            )
            print("Selected dynamic gateway:", gateway_details)


            # Click the actual Join Auction control and capture its new browser tab.
            portal_page = None
            portal_final_url = ""
            portal_handoff_ok = False
            portal_stage = "open-popup"


            try:
                if gateway_link is None:
                    raise RuntimeError("No selected Join Auction control")

                with page.expect_popup(timeout=60000) as popup_info:
                    gateway_link.click(timeout=30000)

                portal_page = popup_info.value
                portal_stage = "wait-for-gateway"

                def log_portal_navigation(frame):
                    try:
                        if frame == portal_page.main_frame:
                            loc = urlparse(frame.url)
                            print(
                                "NAVIGATION:",
                                loc.hostname,
                                loc.path,
                                flush=True,
                            )
                    except Exception:
                        pass

                portal_page.on("framenavigated", log_portal_navigation)

                # Accept either the normal gateway page or the direct /Bid
                # navigation observed on this IAAI session.
                portal_page.wait_for_url(
                    lambda current_url: (
                        (
                            urlparse(current_url).hostname == "www.iaai.com"
                            and urlparse(current_url).path.lower().rstrip("/")
                            == "/auctiongateway"
                        )
                        or (
                            urlparse(current_url).hostname
                            == "portal.auctionnow.iaai.com"
                            and urlparse(current_url).path.lower().rstrip("/") == "/bid"
                        )
                    ),
                    wait_until="domcontentloaded",
                    timeout=60000,
                )

                current_location = urlparse(portal_page.url)

                if (
                    current_location.hostname == "portal.auctionnow.iaai.com"
                    and current_location.path.lower().rstrip("/") == "/bid"
                ):
                    # The popup reached AuctionNow directly; there is no
                    # gateway lane form to submit in this navigation path.
                    portal_stage = "wait-for-auctionnow-bid"
                    portal_final_url = portal_page.url
                    portal_handoff_ok = True
                    print("AuctionNow handoff verified via direct /Bid navigation.")
                else:
                    gateway_location = urlparse(portal_page.url)
                    print(
                        "Gateway page reached:",
                        gateway_location.hostname,
                        gateway_location.path,
                    )

                    portal_stage = "wait-for-lane-form"
                    join_form = portal_page.locator('form[action*="JoinSale"]')
                    join_form.wait_for(state="visible", timeout=30000)

                    form_count = join_form.count()
                    if form_count != 1:
                        raise RuntimeError(
                            f"Expected one JoinSale form; found {form_count}"
                        )

                    lane_a = join_form.locator(
                        'input[type="checkbox"][name="lstLanes[0].Selected"]'
                    )

                    if lane_a.count() != 1:
                        raise RuntimeError("Lane A checkbox was not found")

                    lane_a.check(timeout=15000)

                    submit_button = join_form.locator('button[type="submit"]')
                    if submit_button.count() < 1:
                        raise RuntimeError("Gateway Continue button was not found")

                    portal_stage = "submit-join-sale"
                    with portal_page.expect_navigation(
                        wait_until="domcontentloaded",
                        timeout=60000,
                    ):
                        submit_button.first.click(timeout=30000)

                    portal_stage = "wait-for-auctionnow-bid"
                    portal_page.wait_for_url(
                        lambda current_url: (
                            urlparse(current_url).hostname
                            == "portal.auctionnow.iaai.com"
                            and urlparse(current_url).path.lower().rstrip("/") == "/bid"
                        ),
                        wait_until="domcontentloaded",
                        timeout=60000,
                    )

                    portal_final_url = portal_page.url
                    portal_handoff_ok = True

                final_location = urlparse(portal_final_url)
                print(
                    "AuctionNow handoff verified:",
                    final_location.hostname,
                    final_location.path,
                )
                print("AuctionNow title:", portal_page.title())

            except Exception as exc:
                print(
                    "AuctionNow handoff failed at stage:",
                    portal_stage,
                    "| error type:",
                    type(exc).__name__,
                )
                traceback.print_exc()

                if portal_page is not None:
                    try:
                        failed_location = urlparse(portal_page.url)
                        print(
                            "Last browser location:",
                            failed_location.hostname,
                            failed_location.path,
                        )
                    except Exception:
                        pass

            finally:
                if portal_page is not None:
                    try:
                        portal_page.close()
                    except Exception:
                        pass


            # =========================
            # OPTIONAL AUCTIONNOW COOKIE EXTRACTION
            # =========================
            portal_candidate_saved = False
            portal_cookie_string = ""

            if not portal_handoff_ok:
                print(
                    "⚠️ Regular IAAI cookies were already saved. "
                    "AuctionNow failed; portal candidate left unchanged."
                )
            else:
                portal_url = "https://portal.auctionnow.iaai.com"
                portal_candidate = os.getenv(
                    "IAAI_PORTAL_COOKIE_CANDIDATE",
                    "/var/www/carshisto/iaai_har/cookie.txt.candidate",
                )

                portal_cookies = context.cookies([portal_url])
                portal_cookie_string = "".join(
                    f"{c['name']}={c['value']};"
                    for c in portal_cookies
                )

                if not portal_cookie_string:
                    print(
                        "⚠️ No applicable AuctionNow cookies found; "
                        "portal candidate left unchanged."
                    )
                else:
                    portal_tmp = None
                    try:
                        portal_dir = os.path.dirname(
                            os.path.abspath(portal_candidate)
                        )
                        os.makedirs(portal_dir, exist_ok=True)

                        portal_fd, portal_tmp = tempfile.mkstemp(
                            prefix=".portal-cookie-",
                            suffix=".candidate",
                            dir=portal_dir,
                        )
                        with os.fdopen(portal_fd, "w") as f:
                            f.write(portal_cookie_string)

                        os.chmod(portal_tmp, 0o600)
                        os.replace(portal_tmp, portal_candidate)
                        portal_candidate_saved = True
                        print(
                            "✅ AuctionNow cookie candidate saved:",
                            portal_candidate,
                        )
                    except Exception as portal_error:
                        print(
                            "⚠️ Could not save AuctionNow cookie candidate:",
                            type(portal_error).__name__,
                        )
                    finally:
                        if portal_tmp and os.path.exists(portal_tmp):
                            try:
                                os.remove(portal_tmp)
                            except OSError:
                                pass

            # Regular-cookie refreshes treat the portal stage as optional.
            # Portal-specific refresh scripts can set this flag to require
            # a newly saved portal candidate.
            portal_required = os.getenv(
                "IAAI_PORTAL_COOKIE_REQUIRED", "0"
            ).strip().lower() in {"1", "true", "yes", "on"}

            if portal_required and not portal_candidate_saved:
                print(
                    "❌ Portal cookies were required, but no new "
                    "portal candidate was saved."
                )
                return None

            return iaai_cookies

        except Exception as e:
            print(f"❌ IAAI cookie refresh error: {e}")
            traceback.print_exc()
            return None

        finally:
            # Close the browser context first.
            if context is not None:
                try:
                    context.close()
                except Exception as e:
                    print(f"⚠️ Error closing IAAI context: {e}")

            # Then close the browser.
            if browser is not None:
                try:
                    browser.close()
                except Exception as e:
                    print(f"⚠️ Error closing IAAI browser: {e}")

            # Remove the temporary directory.
            try:
                shutil.rmtree(profile_dir, ignore_errors=True)
                print(f"🧹 Removed temporary IAAI profile: {profile_dir}")
            except Exception as e:
                print(f"⚠️ Could not remove IAAI profile {profile_dir}: {e}")

def getCopartCookies():
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=False, slow_mo=50)
            context = browser.new_context()
            page = context.new_page()
            page.goto("https://www.copart.com", timeout = 3000)


            page.set_default_timeout(60000)
            page.set_default_navigation_timeout(60000)


            page.goto("https://www.copart.com/login/", timeout = 3000)


            page.locator("#email-member-number").fill("@gmail.com")
            page.locator("#member-password").fill("@Libya")
            page.get_by_role("button", name="Sign in").click()


            time.sleep(6)
            myCook = context.cookies()
            myX = []
            for x in myCook:
                if "copart" in x["domain"]:
                    tot =x["name"] + "=" + x["value"] + ";"
                    myX.append(tot)
            myCookies = ''.join(myX)
            with open("dys.txt", "w") as file:
                file.write(myCookies)
                print("Done")
            page.close()
            browser.close()
            print('Done getting cookies')
        return myCookies
    except Exception as e:
        print(e)
        traceback.print_exc()

# =========================
# ENTRY POINT
# =========================
if __name__ == "__main__":
    pass
    # getIaaiCookies()
    # getCopartCookies()




# url = "https://www.copart.com/lot/42116004?resultIndex=0&totalRecords=14&backTo=/lotsWon/&flag=1"

# def autohelperCopart(url):
#     def run(playwright: Playwright):
#         context = playwright.chromium.launch_persistent_context(
#             user_data_dir,
#             headless=False,
#             args=[
#                 f"--disable-extensions-except={path_to_extension}",
#                 f"--load-extension={path_to_extension}",
#             ],
#         slow_mo=50
#         )
#         page = context.new_page() 
#         page.goto(url)
#         time.sleep(60)
#         # x = page.get_by_ng_if("!isDRIVELot")
        
#         mainPage = page.content()
#         rowData = bs(mainPage, 'html.parser')

#         allInfo = rowData.find("div", class_="container-fluid lot-details-description")


#         # detailsInfo = allInfo.find_all("div", class_="border-top-gray")

#         # for x in detailsInfo[1].find("div", class_="pt-8 d-flex border-top-gray"):
#         #     print(x)
#         # myTest = detailsInfo.find("div", {"ng-if": "lotDetails.fv"})
#         # print(myTest)
    

#         # Vehicle main Info

#         try:
#             driveCopart = allInfo.find("div", {"ng-if":"(lotDetails.drv | trim)!='' || !hideEmptyFields"}).text.replace("Drive:", "").strip()
#             print(f"driveCopart {driveCopart}")

#         except:
#             pass
#         try:
#             titleCodeCopart = allInfo.find("div", {"ng-if":"lotDetails.ts || lotDetails.td"}).text.replace("Title Code:", "").strip()
#             print(f"titleCodeCopart {titleCodeCopart}")
#         except:
#             pass
#         try:
#             odometerCopar = allInfo.find("div", {"ng-if":"lotDetails.orr !== undefined || !hideEmptyFields"}).text.replace("Odometer:", "").strip()
#             print(f"odometerCopar {odometerCopar}")

#         except:
#             pass
#         try:
#             primarDamageCopart = allInfo.find("div", {"ng-if":"(!showCopartSelectCode && (lotDetails.dd | trim)!='') || !hideEmptyFields"}).text.replace("Primary Damage:", "").strip()
#             print(f"primarDamageCopart {primarDamageCopart}")
            
#         except:
#             pass
#         try:
#             lotNumberCopart = allInfo.find("div", {"ng-if":"lotDetails.lotId"}).text.replace("Lot Number:", "").strip()
#             print(f"lotNumberCopart {lotNumberCopart}")
#         except:
#             pass
#         try:
#             secondaryDamageCopart = allInfo.find("div", {"ng-if":"(!showCopartSelectCode && (lotDetails.sdd | trim)!='') || !hideEmptyFields"}).text.replace("Secondary Damage:", "").strip()
#             print(f"secondaryDamageCopart {secondaryDamageCopart}")
#         except:
#             pass
#         try:
#             estimatedRepairCostCopart = allInfo.find("div", {"ng-if":"lotDetails.la || !hideEmptyFields"}).text.replace("Estimated Retail Value:", "").replace("$", "").replace("USD", "").strip()
#             print(f"estimatedRepairCostCopart {estimatedRepairCostCopart}")
#         except:
#             pass
#         try:
#             cylindersCopart = allInfo.find("div", {"ng-if":"(lotDetails.cy | trim)!='' && hideEmptyFields"}).text.replace("Cylinders:", "").strip()
#             print(f"cylindersCopart {cylindersCopart}")
#         except:
#             pass
#         try:
#             colorCopart = allInfo.find("div", {"ng-if":"(lotDetails.clr | trim)!='' || !hideEmptyFields"}).text.replace("Color:", "").strip()
#             print(f"colorCopart {colorCopart}")
#         except:
#             pass
#         try:
#             engineCopart = allInfo.find("div", {"ng-if":"(lotDetails.egn | trim)!=''"}).text.replace("Engine Type:", "").strip()
#             print(f"engineCopart {engineCopart}")
#         except:
#             pass
#         try:
#             transmissionCopart = allInfo.find("div", {"ng-if":"lotDetails.tmtp || lotDetails.htsmn=='Y'"}).text.replace("Transmission:", "").strip()
#             print(f"transmissionCopart {transmissionCopart}")
#         except:
#             pass
#         try:
#             vehicleTypeCopart = allInfo.find("div", {"ng-if":"vehicleTypeDesc && lotDetails.vehTypDesc"}).text.replace("Vehicle Type:", "").strip()
#             print(f"vehicleTypeCopart {vehicleTypeCopart}")
#         except:
#             pass
#         try:
#             fuelCopart = allInfo.find("div", {"ng-if":"(lotDetails.ft | trim)!='' || !hideEmptyFields"}).text.replace("Fuel:", "").strip()
#             print(f"fuelCopart {fuelCopart}")
#         except:
#             pass
#         try:
#             keysCopart = allInfo.find("div", {"ng-if":"(lotDetails.hk | trim)!='' || !hideEmptyFields"}).text.replace("Keys:", "").strip()
#             print(f"keysCopart {keysCopart}")
#         except:
#             pass
#         try:
#             sellerCopart = allInfo.find("div", {"ng-if":"showSellerCompanyName"}).text.replace("Seller:", "").strip()
#             print(f"sellerCopart {sellerCopart}")
#         except:
#             pass
#         try:
#             highlightsCopart = allInfo.find("div", {"ng-if" :"iconCodesObjArray && iconCodesObjArray.length && !showCopartSelectCode"}).text.replace("Highlights:", "").strip()
#             print(f"highlightsCopart {highlightsCopart}")
#         except:
#             pass
#         try:
#             notesCopart = allInfo.find("div", {"ng-class" :"(lotDetails.sn || lotDetails.ltnte) ? '':''"}).text.replace("Notes:", "").strip()
#             print(f"notesCopart {notesCopart}")
#         except:
#             pass
#         try:
#             bidStatusCopart = allInfo.find("div", {"on" :"dynamiclotDetails.bidStatus"}).text.replace("Bid Status:", "").strip()
#             print(f"bidStatusCopart {bidStatusCopart}")
#         except:
#             pass
#         try:
#             timeleftCopart = allInfo.find("span", {"data-uname" :"lotdetailSaleinformationtimeleftvalue"}).text.replace("Time Left:", "").strip()
#             print(f"timeleftCopart {timeleftCopart}")
#         except:
#             pass
#         try:
#             currentBidCopart = allInfo.find("div", {"ng-if" :"!dynamiclotDetails.firstBid"}).text.replace("Current Bid:", "")[:25].strip()
#             print(f"currentBidCopart: {currentBidCopart}")
#         except:
#             pass

#         # Auto Helper Info
#         autoHelper = allInfo.find("div", {"class":"ahb_data"})
#         hiddenInfo = autoHelper.find("div", class_="roll")
#         infoGrabber = hiddenInfo.find_all("div", class_="d-flex align-items-center")
#         vin = infoGrabber[0].text.replace("VIN code:", "").strip()
#         seller = infoGrabber[1].text.replace("Who sells:", "").strip()
#         repairCost = infoGrabber[3].text.replace("Cost of repair:", "").replace("$", "").replace("USD", "").replace(" ", "").strip()
#         try:
#             originalTitleState = infoGrabber[5].text.replace("Original Title State:", "").strip()
#             print(f"originalTitleState {originalTitleState}")
#         except:
#             pass
#         try:
#             titleState = infoGrabber[6].text.replace("Title State:", "").strip()
#             print(f"titleState {titleState}")
#         except:
#             pass

#         print(f"VIN: {vin}")
#         # sale history
#         purchaseHistory = []
#         salehist = autoHelper.find("div", {"class": "roll m-0"})
#         for x in salehist.find_all("a", {"class": "d-flex sales"}):
#             saleDate = x.find_all("span", class_="item")[0].text
#             amount = x.find_all("span", class_="item")[1].text.replace("$", "").replace("USD", "").replace(" ", "")
#             status = x.find_all("span", class_="item")[2].text
#             purchaseHistory.append(saleDate)
#             purchaseHistory.append(amount)
#             purchaseHistory.append(status)
#         print(vin)
#         print(seller)
#         print(repairCost)
        
#         print(purchaseHistory)
#         context.close()


#     with sync_playwright() as playwright:
#         run(playwright)




# def getIaaiCookies():
#     with sync_playwright() as p:
#         browser = p.chromium.launch(
#             headless=False,   # set False for debugging
            
#         )

#         context = browser.new_context(
#             viewport={"width": 1366, "height": 768},
#             user_agent=(
#                 "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
#                 "AppleWebKit/537.36 (KHTML, like Gecko) "
#                 "Chrome/120.0.0.0 Safari/537.36"
#             ),
#             locale="en-US",
#             timezone_id="America/New_York",
#         )

#         page = context.new_page()

#         # 🥷 Apply stealth BEFORE navigation
#         stealth_sync(page)

#         page.goto("https://www.iaai.com/Dashboard/Default", timeout=60000)
#         time.sleep(8)
#         page.screenshot(path="0.png")

#         # Block check
#         h1 = page.locator("h1").first
#         if h1.count() and h1.inner_text() == "Pardon Our Interruption":
#             print("Blocked by IAAI")
#             browser.close()
#             return

#         # Login
#         page.fill("input#Email", "@gmail.com")
#         page.fill("input#Password", ".1")
#         time.sleep(2)
#         page.get_by_role("button", name="Log in").click()

#         page.wait_for_load_state("networkidle")
#         time.sleep(10)
#         page.screenshot(path="after_login.png")

#         # Cookie extraction
#         cookies = context.cookies()
#         myCookies = "".join(
#             f"{c['name']}={c['value']};"
#             for c in cookies
#             if "iaai" in c["domain"]
#         )

#         with open("iaaicookie.txt", "w") as f:
#             f.write(myCookies)

#         print("Done")
#         browser.close()

# def getIaaiCookies():
#     with sync_playwright() as p:
#         browser = p.chromium.launch(
#             headless=False,
#             slow_mo=50,
#         )

#         context = browser.new_context()
#         page = context.new_page()
#         stealth_sync(page)

#         # --- Go to IAAI page and check response ---
#         response = page.goto(
#             "https://www.iaai.com",
#             wait_until="networkidle",
#             timeout=15000
#         )
#         response = page.goto(
#             "https://www.iaai.com/marketing/Buying-services",
#             wait_until="networkidle",
#             timeout=15000
#         )

#         assert response is not None
#         assert response.status == 200, "Page did not return 200"

#         # --- Check title is not robot/captcha ---
#         title = page.title().lower()
#         print("---------")
#         print(title)
#         print("---------")
#         blocked = ["robot", "captcha", "verify", "access denied"]

#         assert not any(word in title for word in blocked), f"Blocked page: {title}"

#         print("Page loaded OK")

#         # --- Wait for Log In link and click ---
#         time.sleep(30)
#         login_link = page.get_by_role("link", name="Log In")
#         login_link.wait_for(state="visible", timeout=10000)
#         login_link.click()

#         # --- Wait for login form ---
#         page.wait_for_selector("input#Email", timeout=10000)

#         page.fill("input#Email", "@gmail.com")
#         page.fill("input#Password", ".1")

#         # --- Click login button ---
#         page.get_by_role("button", name="Log in").click()

#         # --- Wait for navigation / logged-in state ---
#         page.wait_for_load_state("networkidle")

#         # Optional: verify login success (recommended)
#         expect(page).not_to_have_title(lambda t: "login" in t.lower())

#         print("Logged in successfully")

#         # --- Extract cookies ---
#         cookies = context.cookies()
#         iaai_cookies = [
#             f"{c['name']}={c['value']};"
#             for c in cookies
#             if "iaai" in c["domain"]
#         ]

#         with open("iaai.txt", "w") as f:
#             f.write("".join(iaai_cookies))

#         print("Cookies saved")

#         page.close()
#         browser.close()




# def getIaaiCookies():
#     with sync_playwright() as p:
#         sb = sb_cdp.Chrome()
#         endpoint_url = sb.get_endpoint_url()
#         browser = p.chromium.connect_over_cdp(endpoint_url)
#         context = browser.contexts[0]
#         page = context.pages[0]
#         page.goto('https://www.iaai.com/Dashboard/Default', timeout = 6000)
#         print("Succ 226")
#         time.sleep(7)
#         page.screenshot(path="0.5.png")
#         if page.locator("h1").first.inner_text() == "Pardon Our Interruption":
#             print("Blocked by IAAI 1")
            
#         else:
#             page.screenshot(path="1.png")
#             time.sleep(5)
#             if page.locator("h1").first.inner_text() == "Pardon Our Interruption":
#                 print("Blocked by IAAI 2")
                
#             else:
#                 time.sleep(4)
#                 # page.screenshot(path="2.png")
#                 # login = page.get_by_role("link", name="Log In")
#                 # time.sleep(5)
#                 # login.hover()
#                 page.screenshot(path="2.5.png")
#                 # time.sleep(6)
#                 # login.click()
#                 page.goto('https://www.iaai.com/Dashboard/Default', timeout = 6000)
                
#                 # page.screenshot(path="2.6.png")
#                 # login_link = page.get_by_role("link", name="Log In")
#                 # time.sleep(12)
#                 # login_link.wait_for(state="visible", timeout=10000)
#                 # login_link.hover()
#                 # time.sleep(2)
#                 # login_link.click()
#                 page.screenshot(path="3.png")
#                 time.sleep(6)
#                 if page.locator("h1").first.inner_text() == "Pardon Our Interruption":
#                     print("Blocked by IAAI 3")
                    
#                 else:
#                     page.fill("input#Email", "@gmail.com")
#                     page.fill("input#Password", ".1")
#                     time.sleep(8)
#                     page.get_by_role("button", name="Log in").click()
#                     # page.screenshot(path="screenshot.png")
#                     time.sleep(16)
#                     print("clicked login")
#                     page.wait_for_load_state()
#                     page.screenshot(path="screenshot.png")
#                     # page.goto('https://www.iaai.com/marketing/Buying-services', timeout = 0)
#                     time.sleep(20)
#                     myCook = context.cookies()
#                     myX = []
#                     for x in myCook:
#                         if "iaai" in x["domain"]:
#                             tot =x["name"] + "=" + x["value"] + ";"
#                             myX.append(tot)
#                     myCookies = ''.join(myX)
#                     # print(myCookies)
#                     with open("iaaicookie.txt", "w") as file:
#                         file.write(myCookies)
#                         print("Done")
#                     page.close()
#                     browser.close()







# def getIaaiCookies():
#     print('HERE 216')
#     with sync_playwright() as p:
#         for browser_type in [p.chromium.connect_over_cdp(endpoint_url)]:
#             browser = browser_type.launch(headless=False, slow_mo=50, args=['--start-maximized'])
#             context = browser.new_context()
#             page = context.new_page()
#             stealth_sync(page)

#             page.goto('https://www.iaai.com/Dashboard/Default', timeout = 6000)
#             print("Succ 226")
#             time.sleep(7)
#             page.screenshot(path="0.5.png")
#             if page.locator("h1").first.inner_text() == "Pardon Our Interruption":
#                 print("Blocked by IAAI 1")
#                 break
#             else:
#                 page.screenshot(path="1.png")
#                 time.sleep(5)
#                 if page.locator("h1").first.inner_text() == "Pardon Our Interruption":
#                     print("Blocked by IAAI 2")
#                     break
#                 else:
#                     time.sleep(4)
#                     # page.screenshot(path="2.png")
#                     # login = page.get_by_role("link", name="Log In")
#                     # time.sleep(5)
#                     # login.hover()
#                     page.screenshot(path="2.5.png")
#                     # time.sleep(6)
#                     # login.click()
#                     page.goto('https://www.iaai.com/Dashboard/Default', timeout = 6000)
                    
#                     # page.screenshot(path="2.6.png")
#                     # login_link = page.get_by_role("link", name="Log In")
#                     # time.sleep(12)
#                     # login_link.wait_for(state="visible", timeout=10000)
#                     # login_link.hover()
#                     # time.sleep(2)
#                     # login_link.click()
#                     page.screenshot(path="3.png")
#                     time.sleep(6)
#                     if page.locator("h1").first.inner_text() == "Pardon Our Interruption":
#                         print("Blocked by IAAI 3")
#                         break
#                     else:
#                         page.fill("input#Email", "@gmail.com")
#                         page.fill("input#Password", ".1")
#                         time.sleep(8)
#                         page.get_by_role("button", name="Log in").click()
#                         # page.screenshot(path="screenshot.png")
#                         time.sleep(16)
#                         print("clicked login")
#                         page.wait_for_load_state()
#                         page.screenshot(path="screenshot.png")
#                         # page.goto('https://www.iaai.com/marketing/Buying-services', timeout = 0)
#                         time.sleep(20)
#                         myCook = context.cookies()
#                         myX = []
#                         for x in myCook:
#                             if "iaai" in x["domain"]:
#                                 tot =x["name"] + "=" + x["value"] + ";"
#                                 myX.append(tot)
#                         myCookies = ''.join(myX)
#                         # print(myCookies)
#                         with open("iaaicookie.txt", "w") as file:
#                             file.write(myCookies)
#                             print("Done")
#                         page.close()
#                         browser.close()
            
# getIaaiCookies() 
# url = "https://www.copart.com/lot/41077284/salvage-2018-kia-forte-lx-ct-hartford-springfield"
# getIaaiCookies()
# autohelperCopart(url)

