import json
import time

from threading import Lock

from .exceptions import (
    BotDetectedError,
    BrowserDisconnectedError,
    ImageEndpointUnavailableError,
    DynamicEndpointUnavailableError,
    SessionExpiredError,
)


class CopartAPI:
    # Image challenges must not stop the independent lot-details/price updater.
    # This state is shared by both worker threads in the updater process.
    IMAGE_CHALLENGE_COOLDOWN_SECONDS = 15 * 60
    IMAGE_PROBE_FAILURE_COOLDOWN_SECONDS = 60
    _image_circuit_lock = Lock()
    _image_circuit_open_until = 0.0
    _image_probe_in_progress = False

    @classmethod
    def _begin_image_request(cls):
        """Return True for the single recovery probe; otherwise allow or defer."""
        now = time.monotonic()
        with cls._image_circuit_lock:
            open_until = cls._image_circuit_open_until
            if open_until > now:
                retry_after = max(1, int(open_until - now))
                raise ImageEndpointUnavailableError(
                    f"Copart image endpoint is cooling down ({retry_after}s remaining)",
                    retry_after=retry_after,
                )

            if open_until > 0:
                if cls._image_probe_in_progress:
                    raise ImageEndpointUnavailableError(
                        "Copart image endpoint recovery probe is already in progress",
                        retry_after=30,
                    )
                cls._image_probe_in_progress = True
                return True

            return False

    @classmethod
    def _trip_image_circuit(cls, cooldown=None):
        cooldown = max(1, int(
            cooldown if cooldown is not None else cls.IMAGE_CHALLENGE_COOLDOWN_SECONDS
        ))
        with cls._image_circuit_lock:
            cls._image_circuit_open_until = time.monotonic() + cooldown
            cls._image_probe_in_progress = False
        return cooldown

    @classmethod
    def _image_probe_succeeded(cls):
        with cls._image_circuit_lock:
            was_open = cls._image_circuit_open_until > 0
            cls._image_circuit_open_until = 0.0
            cls._image_probe_in_progress = False
        return was_open

    @classmethod
    def _image_probe_failed(cls):
        with cls._image_circuit_lock:
            if cls._image_probe_in_progress:
                cls._image_circuit_open_until = (
                    time.monotonic() + cls.IMAGE_PROBE_FAILURE_COOLDOWN_SECONDS
                )
                cls._image_probe_in_progress = False

    # Dynamic bid challenges must not stop independent lot-detail updates.
    DYNAMIC_CHALLENGE_COOLDOWN_SECONDS = 15 * 60
    DYNAMIC_PROBE_FAILURE_COOLDOWN_SECONDS = 60
    _dynamic_circuit_lock = Lock()
    _dynamic_circuit_open_until = 0.0
    _dynamic_probe_in_progress = False

    @classmethod
    def _begin_dynamic_request(cls):
        """Allow one recovery probe after cooldown; defer other requests."""
        now = time.monotonic()
        with cls._dynamic_circuit_lock:
            open_until = cls._dynamic_circuit_open_until

            if open_until > now:
                retry_after = max(1, int(open_until - now))
                raise DynamicEndpointUnavailableError(
                    f"Copart dynamic endpoint is cooling down ({retry_after}s remaining)",
                    retry_after=retry_after,
                )

            if open_until > 0:
                if cls._dynamic_probe_in_progress:
                    raise DynamicEndpointUnavailableError(
                        "Copart dynamic endpoint recovery probe is already in progress",
                        retry_after=30,
                    )
                cls._dynamic_probe_in_progress = True
                return True

            return False

    @classmethod
    def _trip_dynamic_circuit(cls, cooldown=None):
        cooldown = max(1, int(
            cooldown if cooldown is not None
            else cls.DYNAMIC_CHALLENGE_COOLDOWN_SECONDS
        ))
        with cls._dynamic_circuit_lock:
            cls._dynamic_circuit_open_until = time.monotonic() + cooldown
            cls._dynamic_probe_in_progress = False
        return cooldown

    @classmethod
    def _dynamic_probe_succeeded(cls):
        with cls._dynamic_circuit_lock:
            was_open = cls._dynamic_circuit_open_until > 0
            cls._dynamic_circuit_open_until = 0.0
            cls._dynamic_probe_in_progress = False
        return was_open

    @classmethod
    def _dynamic_probe_failed(cls):
        with cls._dynamic_circuit_lock:
            if cls._dynamic_probe_in_progress:
                cls._dynamic_circuit_open_until = (
                    time.monotonic()
                    + cls.DYNAMIC_PROBE_FAILURE_COOLDOWN_SECONDS
                )
                cls._dynamic_probe_in_progress = False

    def __init__(self, browser):
        self.browser_owner = browser
        self.page = browser.page
        self.user_agent = getattr(browser, "user_agent", None)

    @staticmethod
    def _looks_like_browser_disconnect(exc):
        message = str(exc).lower()
        markers = (
            "target page, context or browser has been closed",
            "connection closed while reading from the driver",
            "browser has been closed",
            "target closed",
            "page.evaluate: target page",
            "browser context has been closed",
        )
        return any(marker in message for marker in markers)

    def _assert_browser_usable(self):
        if self.page is None:
            raise BrowserDisconnectedError("Copart Playwright page is missing")
        try:
            if self.page.is_closed():
                raise BrowserDisconnectedError("Copart Playwright page is closed")
        except BrowserDisconnectedError:
            raise
        except Exception as exc:
            raise BrowserDisconnectedError(
                f"Could not inspect Copart page state: {type(exc).__name__}: {exc}"
            ) from exc

        browser = getattr(self.browser_owner, "browser", None)
        if browser is None:
            raise BrowserDisconnectedError("Copart Chromium browser is missing")
        try:
            if not browser.is_connected():
                raise BrowserDisconnectedError("Copart Chromium browser is disconnected")
        except BrowserDisconnectedError:
            raise
        except Exception as exc:
            raise BrowserDisconnectedError(
                f"Could not inspect Copart browser state: {type(exc).__name__}: {exc}"
            ) from exc

    def _request_headers(self):
        headers = {
            "Accept": "application/json, text/plain, */*",
            "Content-Type": "application/json",
            "Origin": "https://www.copart.com",
            "Referer": self.page.url or "https://www.copart.com/",
        }

        if self.user_agent:
            headers["User-Agent"] = self.user_agent

        return headers

    def _browser_owner_disconnected(self):
        browser = getattr(self.browser_owner, "browser", None)
        if browser is None:
            return True
        try:
            return not browser.is_connected()
        except Exception:
            return True

    def _browser_fetch(self, url, method="GET", body=None):
        """
        Execute API requests through Chromium's native same-origin fetch.

        BROWSER-NATIVE FETCH MAINTENANCE NOTE:
        Copart's lot-details endpoint returned an Incapsula challenge
        through Playwright page.request, while browser-native fetch
        succeeded in the same authenticated browser session.

        Keep API requests on page.evaluate(fetch) unless this behavior
        is retested and confirmed to have changed.
        """
        method = method.upper()

        if method not in ("GET", "POST"):
            raise ValueError(f"Unsupported Copart HTTP method: {method}")

        payload = json.dumps(body) if body is not None else None

        # NETWORK RETRY MAINTENANCE NOTE:
        # A browser fetch can fail at the transport/browser layer with
        # "Failed to fetch". Retry once, but never classify this as a
        # Copart bot challenge unless the returned response actually
        # contains challenge evidence in _parse_json_response().
        for attempt in range(1, 3):
            try:
                self._assert_browser_usable()
                result = self.page.evaluate(
                    """async ({url, method, body}) => {
                        const controller = new AbortController();
                        const timeout = setTimeout(
                            () => controller.abort(), 30000
                        );

                        try {
                            const options = {
                                method,
                                credentials: "include",
                                signal: controller.signal
                            };

                            if (method === "POST") {
                                options.headers = {
                                    "Content-Type": "application/json"
                                };
                                options.body = body;
                            }

                            const response = await fetch(url, options);
                            const responseBody = await response.text();

                            return {
                                status: response.status,
                                contentType:
                                    response.headers.get("content-type") || "",
                                body: responseBody
                            };
                        } finally {
                            clearTimeout(timeout);
                        }
                    }""",
                    {
                        "url": url,
                        "method": method,
                        "body": payload,
                    },
                )
                return result

            except BrowserDisconnectedError:
                raise
            except Exception as exc:
                error_text = str(exc).lower()

                # A dead page/driver cannot be repaired by retrying the same
                # evaluate call. Bubble up a distinct error so the updater can
                # create a fresh authenticated browser and retry this same car.
                if (
                    self._looks_like_browser_disconnect(exc)
                    or self.page is None
                    or self._browser_owner_disconnected()
                ):
                    raise BrowserDisconnectedError(
                        f"Copart browser connection was lost during {url}: "
                        f"{type(exc).__name__}: {exc}"
                    ) from exc

                # NAVIGATION DIAGNOSTICS:
                # Log browser state when Chromium destroys the execution
                # context during an API request. Never log cookies or tokens.
                if (
                    "execution context was destroyed" in error_text
                    or "most likely because of a navigation" in error_text
                    or "frame was detached" in error_text
                ):
                    try:
                        current_url = self.page.url
                    except Exception as state_exc:
                        current_url = (
                            f"<unavailable: {type(state_exc).__name__}>"
                        )

                    try:
                        current_title = self.page.title()
                    except Exception as state_exc:
                        current_title = (
                            f"<unavailable: {type(state_exc).__name__}>"
                        )

                    try:
                        page_closed = self.page.is_closed()
                    except Exception:
                        page_closed = "unknown"

                    print(
                        "\\nCOPART NAVIGATION DEBUG"
                        f" | Time: {time.strftime('%Y-%m-%d %H:%M:%S')}"
                        f" | Attempt: {attempt}/2"
                        f" | Requested URL: {url}"
                        f" | Browser URL: {current_url}"
                        f" | Page title: {current_title}"
                        f" | Page closed: {page_closed}"
                        f" | Error: {type(exc).__name__}: {exc}"
                    )

                if attempt == 2:
                    raise RuntimeError(
                        f"Copart network/browser fetch failed twice "
                        f"for {url}: {type(exc).__name__}: {exc}"
                    ) from exc

                print(
                    f"WARNING: Copart browser fetch failed "
                    f"(attempt {attempt}/2) for {url}: {exc}. "
                    "Retrying in 2 seconds."
                )
                time.sleep(2)

    def _parse_json_response(self, result, endpoint="Copart"):
        response_body = result["body"]
        content_type = result["contentType"]
        status = result["status"]

        response_body_lower = response_body.lower()

        if (
            "_incapsula_resource" in response_body_lower
            or 'meta name="robots"' in response_body_lower
            or "noindex,nofollow" in response_body_lower
            or "/vpwarding-" in response_body_lower
        ):
            raise BotDetectedError(
                f"{endpoint} bot challenge detected"
            )

        if status != 200:
            raise RuntimeError(
                f"{endpoint} returned HTTP {status}: "
                f"{response_body[:500]}"
            )

        if "application/json" not in content_type.lower():
            raise RuntimeError(
                f"Expected JSON from {endpoint}; "
                f"content-type={content_type!r}; "
                f"body={response_body[:300]}"
            )

        try:
            return json.loads(response_body)
        except json.JSONDecodeError as exc:
            raise RuntimeError(
                f"Invalid JSON from {endpoint}: {response_body[:300]}"
            ) from exc

    def _fetch(self, url, method="GET", body=None):
        full_url = (
            url if url.startswith(("https://", "http://"))
            else "https://www.copart.com" + (
                url if url.startswith("/") else "/" + url
            )
        )

        result = self._browser_fetch(
            full_url,
            method=method,
            body=body,
        )

        return self._parse_json_response(result)

    def check_session(self):
        """Return buyerNumber, or raise only when contactinfo lacks it."""
        payload = self._fetch("/public/data/contactinfo")
        data = payload.get("data") if isinstance(payload, dict) else None
        contact_info = data.get("contactInfoList") if isinstance(data, dict) else None
        buyer_number = (
            str(contact_info.get("buyerNumber") or "").strip()
            if isinstance(contact_info, dict)
            else ""
        )
        if not buyer_number:
            raise SessionExpiredError(
                "Copart contactinfo response did not contain buyerNumber"
            )
        return buyer_number

    def get_lot_details(self, lot_number):
        return self._fetch(
            f"/public/data/lotdetails/solr/{lot_number}"
        )

    def get_lot_dynamic(self, lot_number):
        """Fetch optional live bids; defer this endpoint when it is challenged."""
        is_recovery_probe = self._begin_dynamic_request()

        try:
            payload = self._fetch(
                f"/data/lotdetails/dynamic/{lot_number}"
            )
        except BotDetectedError as exc:
            cooldown = self._trip_dynamic_circuit()
            print(
                "\\nWARNING: Copart dynamic-bid endpoint returned a bot challenge. "
                f"Pausing live bid requests for {cooldown // 60} minutes; "
                "embedded bid data will be used. No login will be triggered.",
                flush=True,
            )
            raise DynamicEndpointUnavailableError(
                "Copart dynamic endpoint challenged; embedded bids will be used",
                retry_after=cooldown,
            ) from exc
        except (BrowserDisconnectedError, SessionExpiredError):
            if is_recovery_probe:
                self._dynamic_probe_failed()
            raise
        except Exception as exc:
            cooldown = self._trip_dynamic_circuit(
                self.DYNAMIC_PROBE_FAILURE_COOLDOWN_SECONDS
            )
            print(
                "\\nWARNING: Copart dynamic-bid endpoint failed. "
                f"Pausing live bid requests for {cooldown} seconds; "
                f"embedded bid data will be used. Reason: {type(exc).__name__}: {exc}",
                flush=True,
            )
            raise DynamicEndpointUnavailableError(
                "Copart dynamic endpoint temporarily unavailable",
                retry_after=cooldown,
            ) from exc

        if payload.get("returnCode") != 1:
            # A dynamic endpoint error is not proof of an expired login.
            # Keep contactinfo validation strict: its challenge must propagate.
            try:
                self.check_session()
            except (BotDetectedError, BrowserDisconnectedError, SessionExpiredError):
                if is_recovery_probe:
                    self._dynamic_probe_failed()
                raise
            except Exception as exc:
                cooldown = self._trip_dynamic_circuit(
                    self.DYNAMIC_PROBE_FAILURE_COOLDOWN_SECONDS
                )
                raise DynamicEndpointUnavailableError(
                    "Could not validate the dynamic response; live bids deferred: "
                    f"{type(exc).__name__}: {exc}",
                    retry_after=cooldown,
                ) from exc

            cooldown = self._trip_dynamic_circuit(
                self.DYNAMIC_PROBE_FAILURE_COOLDOWN_SECONDS
            )
            raise DynamicEndpointUnavailableError(
                "Copart dynamic endpoint returned an error while buyerNumber remains valid",
                retry_after=cooldown,
            )

        if is_recovery_probe and self._dynamic_probe_succeeded():
            print(
                "\\nCopart dynamic-bid endpoint recovery probe succeeded; "
                "resuming live bid requests.",
                flush=True,
            )

        return (payload.get("data") or {}).get("lotDetails") or {}

    def get_lot_images(self, lot_number):
        """Fetch image metadata without allowing media challenges to stop lot updates.

        A confirmed Incapsula challenge opens a shared 15-minute circuit breaker.
        Other media endpoint failures open a shorter 60-second breaker. Only one
        worker probes recovery after cooldown. Authentication is never refreshed
        merely because this optional media endpoint failed.
        """
        is_recovery_probe = self._begin_image_request()
        url = (
            "https://www.copart.com/"
            "public/data/lotdetails/solr/lot-images/"
        )

        try:
            result = self._browser_fetch(
                url,
                method="POST",
                body={"lotNumber": str(lot_number)},
            )
            payload = self._parse_json_response(
                result,
                endpoint="Copart image endpoint",
            )
        except BotDetectedError as exc:
            cooldown = self._trip_image_circuit()
            print(
                "\nWARNING: Copart image endpoint returned a bot challenge. "
                f"Pausing image/video requests for {cooldown // 60} minutes; "
                "vehicle-detail updates will continue. No login will be triggered.",
                flush=True,
            )
            raise ImageEndpointUnavailableError(
                "Copart image endpoint challenged; media work deferred",
                retry_after=cooldown,
            ) from exc
        except ImageEndpointUnavailableError:
            raise
        except (BrowserDisconnectedError, SessionExpiredError):
            if is_recovery_probe:
                self._image_probe_failed()
            raise
        except Exception as exc:
            cooldown = self._trip_image_circuit(
                self.IMAGE_PROBE_FAILURE_COOLDOWN_SECONDS
            )
            print(
                "\nWARNING: Copart image endpoint failed. "
                f"Pausing image/video requests for {cooldown} seconds; "
                "vehicle-detail updates will continue. "
                f"Reason: {type(exc).__name__}: {exc}",
                flush=True,
            )
            raise ImageEndpointUnavailableError(
                f"Copart image endpoint temporarily unavailable: "
                f"{type(exc).__name__}: {exc}",
                retry_after=cooldown,
            ) from exc

        if (
            isinstance(payload, dict)
            and "returnCode" in payload
            and payload.get("returnCode") != 1
        ):
            if is_recovery_probe:
                self._image_probe_failed()
            # Verify authentication separately. Do not log in just because an
            # image request returned an application-level error.
            try:
                self.check_session()
            except (BotDetectedError, BrowserDisconnectedError, SessionExpiredError):
                if is_recovery_probe:
                    self._image_probe_failed()
                raise
            except Exception as exc:
                cooldown = self._trip_image_circuit(
                    self.IMAGE_PROBE_FAILURE_COOLDOWN_SECONDS
                )
                raise ImageEndpointUnavailableError(
                    "Could not validate Copart image response; media work deferred: "
                    f"{type(exc).__name__}: {exc}",
                    retry_after=cooldown,
                ) from exc

            cooldown = self._trip_image_circuit(
                self.IMAGE_PROBE_FAILURE_COOLDOWN_SECONDS
            )
            raise ImageEndpointUnavailableError(
                "Copart image endpoint returned an error while buyerNumber remains "
                f"valid (returnCode={payload.get('returnCode')})",
                retry_after=cooldown,
            )

        if is_recovery_probe and self._image_probe_succeeded():
            print(
                "\nCopart image endpoint recovery probe succeeded; "
                "resuming image/video requests.",
                flush=True,
            )
        return payload
