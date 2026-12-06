import os
os.environ.setdefault("DJANGO_ALLOW_ASYNC_UNSAFE", "true")

import faulthandler
import re
import sys
from django.db.models import Q
import time
import random
from threading import Event, Lock, Thread
from concurrent.futures import ThreadPoolExecutor, as_completed

from django.core.management.base import BaseCommand, CommandError
from django.db import close_old_connections

from cars.models import Car, CopartImageRepairFailure
from cars.copart.browser import CopartBrowser
from cars.copart.service import CopartService
from cars.copart.exceptions import (
    SessionExpiredError,
    BrowserDisconnectedError,
    LotNotAvailableError,
    BotDetectedError,
)
from cars.copart.lock import copart_job_lock



class Command(BaseCommand):
    help = "Update Copart cars, including sold lots that may be re-auctioned"

    MAX_WORKERS = 2
    # Serializes startup validation and confirmed-expiry recovery across workers.
    SESSION_RECOVERY_LOCK = Lock()
    MAX_CARS_PER_RUN = 100000
    MAX_RELOGIN_ATTEMPTS = 10
    MAX_BROWSER_RECOVERY_ATTEMPTS = 3
    MAX_CONSECUTIVE_BOT_CHALLENGES = 30
    PAGE_REFRESH_EVERY = 750

    # A Playwright page.evaluate() can hang without ever raising a Python
    # exception. The normal exception-based browser recovery cannot catch
    # that case, so terminate the whole updater after a prolonged lack of
    # completed-car progress. An uncommitted in-flight car is eligible next run.
    STALL_TIMEOUT_SECONDS = 600
    STALL_CHECK_INTERVAL_SECONDS = 10

    def _start_stall_watchdog(self):
        self._watchdog_stop = Event()
        self._watchdog_last_progress = time.monotonic()
        self._watchdog_current = "initial browser login"

        def monitor():
            while not self._watchdog_stop.wait(self.STALL_CHECK_INTERVAL_SECONDS):
                stalled_for = time.monotonic() - self._watchdog_last_progress
                if stalled_for < self.STALL_TIMEOUT_SECONDS:
                    continue

                print(
                    f"\nFATAL: Copart updater made no car progress for "
                    f"{int(stalled_for)} seconds. Current operation: "
                    f"{self._watchdog_current}. Dumping all thread stacks "
                    "and exiting with status 75 so the lock is released; "
                    "rerun update_copart to resume unfinished records.",
                    flush=True,
                )
                try:
                    faulthandler.dump_traceback(file=sys.stderr, all_threads=True)
                    sys.stderr.flush()
                    sys.stdout.flush()
                except Exception:
                    pass

                # A worker blocked inside Playwright's sync bridge cannot be
                # safely cancelled from another Python thread. Exit the whole
                # process; OS cleanup releases both advisory lock descriptors.
                os._exit(75)

        self._watchdog_thread = Thread(
            target=monitor,
            name="copart-stall-watchdog",
            daemon=True,
        )
        self._watchdog_thread.start()

    def _mark_watchdog_car(self, car_id, lot_number=None):
        self._watchdog_current = (
            f"car_id={car_id}, lot={lot_number}"
            if lot_number else f"car_id={car_id}"
        )
        self._watchdog_last_progress = time.monotonic()

    @staticmethod
    def _process_media_without_lot_details(service, car):
        """Repair missing images and discover video without fetching lot details/VIN."""
        import re
        from datetime import timedelta
        from django.utils import timezone
        from django.db.models import Case, F, Q, Value, When
        from cars.video_utils import (
            VIDEO_RECHECK_INTERVAL,
            discover_video_for_car,
            extract_copart_video_url,
        )
        from cars.copart.mapper import CopartMapper

        # Recheck the four-day window and retry timestamp immediately before
        # making a network request; the queue may have been built earlier.
        now = timezone.now()
        sale_date = car.unified_auction_date
        if (
            car.lotSold is not False
            or sale_date is None
            or not (now < sale_date <= now + timedelta(days=4))
        ):
            return "ineligible_or_outside_four_day_window", 0

        if (
            car.video_checked_at
            and car.video_checked_at >= now - VIDEO_RECHECK_INTERVAL
        ):
            return "retry_not_due", 0

        match = re.search(r"/lot/(\d+)", str(car.lot_number or ""))
        if not match:
            return "invalid_lot_identifier", 0

        lot = match.group(1)

        # The same Copart media response contains the complete image list and
        # any engine-video metadata. Map image slots too; the previous
        # media-only path extracted video but never persisted these images.
        image_fields = [
            f"{kind}{index}"
            for index in range(1, 17)
            for kind in ("imageL", "imageH")
        ]
        originally_missing = {
            field for field in image_fields if not getattr(car, field, None)
        }

        from cars.copart.exceptions import ImageEndpointUnavailableError
        try:
            images = service.api.get_lot_images(lot)
        except ImageEndpointUnavailableError:
            # Do not update video_checked_at on a challenged/paused endpoint.
            # The record remains eligible for a later media retry.
            return "media_deferred_image_endpoint", 0

        CopartMapper.update_images(car, images)

        # Persist only fields that were missing in our snapshot, and use CASE
        # so a concurrent repair cannot have its non-empty URL overwritten.
        image_updates = {}
        for field in originally_missing:
            value = getattr(car, field, None)
            if not value:
                continue
            model_field = Car._meta.get_field(field)
            empty_condition = (
                Q(**{f"{field}__isnull": True}) | Q(**{field: ""})
            )
            image_updates[field] = Case(
                When(empty_condition, then=Value(value)),
                default=F(field),
                output_field=model_field,
            )

        if image_updates:
            Car.objects.filter(pk=car.pk, auction="Copart").update(
                **image_updates
            )

        # Existing videos still need the image repair. Record this successful
        # media inspection so a still-empty slot is not fetched every run.
        if car.video_url:
            Car.objects.filter(
                pk=car.pk,
                auction="Copart",
                lotSold=False,
                unified_auction_date__gt=now,
                unified_auction_date__lte=now + timedelta(days=4),
            ).update(video_checked_at=now)
            return "already_has_video", len(image_updates)

        candidate = extract_copart_video_url(images, lot)
        video_result = discover_video_for_car(
            car,
            copart_candidate=candidate,
            copart_media_checked=True,
        )
        return video_result, len(image_updates)

    @staticmethod
    def _defer_unavailable_lot(car_id):
        """Defer lots whose valid response contains no lotDetails."""
        from datetime import timedelta
        from django.utils import timezone

        now = timezone.now()
        reason = "No lotDetails returned; lot may be unavailable"

        state, _ = CopartImageRepairFailure.objects.get_or_create(
            car_id=car_id,
            defaults={
                "attempts": 0,
                "next_retry_at": now,
                "last_attempt_at": now,
                "last_error": "",
            },
        )

        state.attempts += 1
        state.last_attempt_at = now
        state.next_retry_at = now + timedelta(days=7)
        state.last_error = reason
        state.save(update_fields=[
            "attempts",
            "last_attempt_at",
            "next_retry_at",
            "last_error",
        ])

    def _open_copart_browser(self):
        """Restore a validated saved session, or log in for first use/expiry.

        The lock ensures that only one worker performs first-use login or
        confirmed-expiry login. A second worker loads the state saved by the
        first worker instead of submitting the credentials again.
        """
        with self.SESSION_RECOVERY_LOCK:
            if self.abort_reason:
                raise RuntimeError(
                    f"Copart startup already aborted: {self.abort_reason}"
                )

            browser = CopartBrowser()
            if browser.has_saved_state():
                try:
                    return browser.restore_session()
                except SessionExpiredError:
                    # Credential login is allowed only after the fresh saved
                    # context failed the authenticated buyerNumber check.
                    browser.close()
                    browser = CopartBrowser()
                except Exception as exc:
                    browser.close()
                    self.prevent_restart_on_exit = True
                    self.abort_reason = (
                        "Could not validate saved Copart browser state: "
                        f"{type(exc).__name__}: {exc}"
                    )
                    raise

            try:
                browser = browser.login()
                if not browser.has_saved_state():
                    raise RuntimeError(
                        "Copart login succeeded but no reusable browser state was saved"
                    )
                return browser
            except Exception as exc:
                browser.close()
                self.prevent_restart_on_exit = True
                self.abort_reason = (
                    "Copart initial/session-refresh login failed: "
                    f"{type(exc).__name__}: {exc}"
                )
                raise

    def _recover_copart_browser(self, old_browser):
        """Reopen from saved state; re-login only after buyerNumber confirms expiry.

        All workers enter this method under one lock. A worker waiting behind
        a successful re-login therefore validates the newly saved state and
        does not submit the credentials a second time.
        """
        with self.SESSION_RECOVERY_LOCK:
            if self.abort_reason:
                raise RuntimeError(
                    f"Copart recovery stopped because updater is aborting: {self.abort_reason}"
                )

            try:
                if old_browser is not None:
                    old_browser.close()
            except Exception:
                pass

            replacement = CopartBrowser()
            if not replacement.has_saved_state():
                raise BrowserDisconnectedError(
                    "Saved Copart browser state is missing during recovery; "
                    "refusing to interpret a browser disconnect as login expiry"
                )

            try:
                return replacement.restore_session()
            except SessionExpiredError:
                # The newly opened saved context also lacked buyerNumber.
                # This is the explicit authentication-expiry confirmation.
                replacement.close()
                replacement = CopartBrowser()
                try:
                    replacement = replacement.login()
                    if not replacement.has_saved_state():
                        raise RuntimeError(
                            "Copart re-login succeeded but reusable browser state was not saved"
                        )
                    return replacement
                except Exception as exc:
                    replacement.close()
                    self.prevent_restart_on_exit = True
                    self.abort_reason = (
                        "Copart re-login after confirmed session expiry failed: "
                        f"{type(exc).__name__}: {exc}"
                    )
                    raise
            except Exception as exc:
                replacement.close()
                self.prevent_restart_on_exit = True
                self.abort_reason = (
                    "Could not restore saved Copart browser state during recovery: "
                    f"{type(exc).__name__}: {exc}"
                )
                raise

    def _wait_for_copart_bot_recovery(self, browser, service, challenge_generation):
        """Pause both workers, probe authentication, and retry the same lot."""
        with self._bot_cooldown_lock:
            # A peer may have completed recovery while this worker waited.
            if challenge_generation != self._bot_cooldown_generation:
                return browser

            self._bot_cooldown_event.set()
            try:
                while True:
                    cooldown = random.randint(600, 1440)
                    with self.progress_lock:
                        print(
                            f"\nCopart lot endpoint is challenged. Pausing "
                            f"both workers for {cooldown // 60}m "
                            f"{cooldown % 60}s before probing and retrying "
                            "the same lot...",
                            flush=True,
                        )

                    remaining = cooldown
                    while remaining > 0:
                        interval = min(20, remaining)
                        time.sleep(interval)
                        remaining -= interval
                        self._watchdog_last_progress = time.monotonic()

                    try:
                        # Returns buyerNumber, or raises on challenge/expiry.
                        service.api.check_session()
                    except BotDetectedError as exc:
                        with self.progress_lock:
                            print(
                                f"Copart session probe was challenged ({exc}); "
                                "repeating the cooldown.",
                                flush=True,
                            )
                        continue
                    except SessionExpiredError:
                        with self.progress_lock:
                            print(
                                "Copart buyerNumber is missing: session expiry "
                                "confirmed. Using existing recovery flow.",
                                flush=True,
                            )
                        browser = self._recover_copart_browser(browser)
                        self._bot_cooldown_generation += 1
                        return browser
                    except BrowserDisconnectedError as exc:
                        with self.progress_lock:
                            print(
                                f"Browser disconnected during session probe "
                                f"({exc}); restoring saved session.",
                                flush=True,
                            )
                        browser = self._recover_copart_browser(browser)
                        self._bot_cooldown_generation += 1
                        return browser
                    except Exception as exc:
                        with self.progress_lock:
                            print(
                                f"Session probe failed ({type(exc).__name__}: "
                                f"{exc}); repeating cooldown without login.",
                                flush=True,
                            )
                        continue

                    with self.progress_lock:
                        print(
                            "Copart buyerNumber is valid. Retrying the same "
                            "lot without logging in.",
                            flush=True,
                        )
                    self._bot_cooldown_generation += 1
                    return browser
            finally:
                self._bot_cooldown_event.clear()

    def _wait_for_bot_cooldown(self):
        """Keep the peer worker idle during the shared challenge cooldown."""
        while self._bot_cooldown_event.is_set() and not self._abort_event.is_set():
            time.sleep(1)

    def worker(self, car_ids):

        close_old_connections()

        browser = None

        try:
            browser = self._open_copart_browser()
        except BotDetectedError as exc:
            self.prevent_restart_on_exit = True
            self.abort_reason = (
                f"Copart initial login blocked by bot challenge: {exc}"
            )
            with self.progress_lock:
                print(f"\\n{self.abort_reason}. Stopping updater.")
            return
        except Exception as exc:
            self.prevent_restart_on_exit = True
            self.abort_reason = (
                f"Copart initial login failed after retries: "
                f"{type(exc).__name__}: {exc}"
            )
            with self.progress_lock:
                print(
                    f"\\n{self.abort_reason}. "
                    "Stopping updater."
                )
            return

        service = CopartService(browser)
        consecutive_bot_challenges = 0
        cars_since_page_refresh = 0

        try:

            for car_id in car_ids:

                self._wait_for_bot_cooldown()
                if self._abort_event.is_set():
                    break

                # A fresh page every 750 processed records prevents a single
                # Chromium renderer from accumulating state across a multi-hour
                # 60k run. The browser context (and cookies) are preserved.
                if cars_since_page_refresh >= self.PAGE_REFRESH_EVERY:
                    with self.progress_lock:
                        print(
                            f"\nRefreshing Copart page after "
                            f"{cars_since_page_refresh} cars (same login context)..."
                        )
                    try:
                        with self.SESSION_RECOVERY_LOCK:
                            browser.refresh_page()
                            # Persist refreshed state under the recovery lock.
                            browser.store_session()
                    except BotDetectedError as exc:
                        self.prevent_restart_on_exit = True
                        self.abort_reason = (
                            f"Copart bot challenge during scheduled page refresh: {exc}"
                        )
                        with self.progress_lock:
                            print(f"\n{self.abort_reason}. Stopping updater.")
                        return
                    except Exception as refresh_exc:
                        with self.progress_lock:
                            print(
                                f"\nCopart page refresh failed: "
                                f"{type(refresh_exc).__name__}: {refresh_exc}. "
                                "Recreating authenticated browser..."
                            )
                        try:
                            browser = self._recover_copart_browser(browser)
                        except Exception as relogin_exc:
                            self.prevent_restart_on_exit = True
                            self.abort_reason = (
                                "Copart browser recovery failed during scheduled "
                                f"page refresh: {type(relogin_exc).__name__}: {relogin_exc}"
                            )
                            with self.progress_lock:
                                print(f"\n{self.abort_reason}. Stopping updater.")
                            return
                    service = CopartService(browser)
                    cars_since_page_refresh = 0

                car = Car.objects.get(pk=car_id)
                self._mark_watchdog_car(car_id, car.lot_number)

                relogin_attempts = 0
                browser_recovery_attempts = 0

                while True:

                    self._wait_for_bot_cooldown()
                    if self._abort_event.is_set():
                        break

                    try:

                        original_lot_number = car.lot_number

                        if car_id in self.media_priority_ids:
                            # Upcoming lots can expose masked VINs. For this queue,
                            # request only the authenticated media endpoint; do not
                            # call service.update_car() / get_lot_details().
                            video_result, image_fields_filled = self._process_media_without_lot_details(
                                service,
                                car,
                            )

                            if image_fields_filled:
                                with self.progress_lock:
                                    print(
                                        f"IMAGES FILLED | Copart car={car.pk} "
                                        f"lot={original_lot_number} "
                                        f"fields={image_fields_filled} (media-only)"
                                    )

                            if video_result == "video_saved":
                                with self.progress_lock:
                                    print(
                                        f"VIDEO SAVED | Copart car={car.pk} "
                                        f"lot={original_lot_number} (media-only)"
                                    )
                            elif video_result == "not_found":
                                with self.progress_lock:
                                    print(
                                        f"VIDEO CHECKED | Copart car={car.pk} "
                                        f"lot={original_lot_number} (no approved MP4)"
                                    )

                        else:
                            service.update_car(car)

                            # Avoid changing this record's unique lot key
                            # to a URL already owned by another Copart row.
                            if car.lot_number != original_lot_number:
                                mapped_lot_number = car.lot_number
                                duplicate = Car.objects.filter(
                                    auction=car.auction,
                                    lot_number=mapped_lot_number,
                                ).exclude(pk=car.pk).exists()

                                if duplicate:
                                    with self.progress_lock:
                                        print()
                                        print(
                                            f"Lot-number collision for pk={car.pk}: "
                                            f"{mapped_lot_number!r} already exists; "
                                            f"keeping {original_lot_number!r}"
                                        )
                                    car.lot_number = original_lot_number

                            car.save(fetch_data=False)

                            # Discover an approved video only when the shared
                            # image/media endpoint was successfully checked.
                            # Never interpret a circuit-breaker skip as a check.
                            if getattr(car, "_copart_video_media_checked", False):
                                try:
                                    from cars.video_utils import discover_video_for_car

                                    video_result = discover_video_for_car(
                                        car,
                                        copart_candidate=getattr(
                                            car, "_copart_video_candidate", None
                                        ),
                                        copart_media_checked=True,
                                    )

                                    if video_result == "video_saved":
                                        with self.progress_lock:
                                            print(
                                                f"VIDEO SAVED | Copart car={car.pk} "
                                                f"lot={original_lot_number}"
                                            )

                                except Exception as exc:
                                    with self.progress_lock:
                                        print(
                                            f"WARNING: Copart video discovery failed "
                                            f"for car={car.pk}: {exc}"
                                        )

                        consecutive_bot_challenges = 0

                        with self.progress_lock:

                            self.progress += 1

                            elapsed = max(
                                time.time() - self.start_time,
                                1,
                            )

                            speed = self.progress / elapsed

                            remaining = (
                                self.total - self.progress
                            )

                            print(
                                f"\rProcessed: "
                                f"{self.progress:,}/{self.total:,} "
                                f"({self.progress / self.total:.1%}) | "
                                f"Remaining: {remaining:,} | "
                                f"{speed:.2f} cars/sec",
                                end="",
                                flush=True,
                            )

                        break

                    except BrowserDisconnectedError as exc:
                        browser_recovery_attempts += 1
                        if browser_recovery_attempts > self.MAX_BROWSER_RECOVERY_ATTEMPTS:
                            self.prevent_restart_on_exit = True
                            self.abort_reason = (
                                f"Copart browser repeatedly disconnected while processing "
                                f"{car.lot_number}; recovery attempts exceeded "
                                f"{self.MAX_BROWSER_RECOVERY_ATTEMPTS}. Last error: {exc}"
                            )
                            with self.progress_lock:
                                print(f"\n{self.abort_reason}. Stopping updater.")
                            return

                        with self.progress_lock:
                            print(
                                f"\nCopart browser/driver disconnected while processing "
                                f"{car.lot_number}. Reopening browser and retrying the "
                                f"same car ({browser_recovery_attempts}/"
                                f"{self.MAX_BROWSER_RECOVERY_ATTEMPTS})..."
                            )
                        try:
                            browser = self._recover_copart_browser(browser)
                        except Exception as relogin_exc:
                            self.prevent_restart_on_exit = True
                            self.abort_reason = (
                                f"Copart browser recovery/login failed for "
                                f"{car.lot_number}: "
                                f"{type(relogin_exc).__name__}: {relogin_exc}"
                            )
                            with self.progress_lock:
                                print(f"\n{self.abort_reason}. Stopping updater.")
                            return
                        service = CopartService(browser)
                        continue

                    except SessionExpiredError:

                        relogin_attempts += 1

                        if (
                            relogin_attempts
                            > self.MAX_RELOGIN_ATTEMPTS
                        ):

                            with self.progress_lock:

                                self.progress += 1

                                print(
                                    f"\nSkipping "
                                    f"{car.lot_number} "
                                    f"(session expired)"
                                )

                            break

                        with self.progress_lock:
                            print(
                                f"\nSession expired. "
                                f"Re-logging "
                                f"({relogin_attempts}/"
                                f"{self.MAX_RELOGIN_ATTEMPTS})..."
                            )

                        try:
                            browser = self._recover_copart_browser(browser)
                        except Exception as exc:
                            self.prevent_restart_on_exit = True
                            message = (
                                f"Copart re-login failed while processing "
                                f"{car.lot_number}: "
                                f"{type(exc).__name__}: {exc}"
                            )
                            with self.progress_lock:
                                self.abort_reason = message
                                print(f"\n{message}. Stopping updater.")
                            return
                        service = CopartService(browser)

                        continue

                    except BotDetectedError as exc:
                        # If a peer already owns the cooldown, wait and retry
                        # this same lot without counting it as processed.
                        if self._bot_cooldown_event.is_set():
                            self._wait_for_bot_cooldown()
                            continue

                        consecutive_bot_challenges += 1
                        if (
                            consecutive_bot_challenges
                            >= self.MAX_CONSECUTIVE_BOT_CHALLENGES
                        ):
                            challenge_generation = self._bot_cooldown_generation
                            with self.progress_lock:
                                print(
                                    f"\nReached {consecutive_bot_challenges} "
                                    f"consecutive Copart bot challenges at "
                                    f"{car.lot_number}. Entering shared cooldown; "
                                    "this lot will not be skipped.",
                                    flush=True,
                                )
                            try:
                                browser = self._wait_for_copart_bot_recovery(
                                    browser, service, challenge_generation
                                )
                            except Exception as recovery_exc:
                                self.prevent_restart_on_exit = True
                                self.abort_reason = (
                                    "Copart recovery after bot challenge failed: "
                                    f"{type(recovery_exc).__name__}: "
                                    f"{recovery_exc}"
                                )
                                with self.progress_lock:
                                    print(
                                        f"\n{self.abort_reason}. Stopping updater.",
                                        flush=True,
                                    )
                                return

                            service = CopartService(browser)
                            # Retry this exact car; progress changes only on success.
                            continue

                        with self.progress_lock:
                            self.progress += 1
                            print(
                                f"\nSKIPPING challenged Copart lot "
                                f"{car.lot_number} "
                                f"(consecutive challenges: "
                                f"{consecutive_bot_challenges}/"
                                f"{self.MAX_CONSECUTIVE_BOT_CHALLENGES}). "
                                f"Reason: {exc}",
                                flush=True,
                            )
                        break

                    except LotNotAvailableError:
                        try:
                            self._defer_unavailable_lot(car.pk)
                        except Exception as defer_exc:
                            with self.progress_lock:
                                print(
                                    f"\\nWARNING: Could not defer unavailable "
                                    f"lot {car.lot_number}: "
                                    f"{type(defer_exc).__name__}: {defer_exc}"
                                )

                        with self.progress_lock:
                            self.progress += 1

                        break

                    except Exception as e:

                        with self.progress_lock:

                            self.progress += 1

                            print(
                                f"\nError on "
                                f"{car.lot_number}: {e}"
                            )

                        break

                cars_since_page_refresh += 1

        finally:

            browser.close()

    def add_arguments(self, parser):
        parser.add_argument(
            "--limit",
            type=int,
            default=None,
            help="Maximum cars to process in this run (absolute cap: 100000).",
        )
        parser.add_argument(
            "--lot",
            dest="lots",
            action="append",
            default=None,
            metavar="LOT_NUMBER",
            help="Process this exact non-future Copart lot number; may be repeated.",
        )

    def handle(self, *args, **options):

        # Waits rather than skips: the scrape is the job that must eventually
        # run, and the refreshes holding the lock are minutes at most.
        def announce(held_by):
            self.stdout.write(
                f"Waiting for the Copart session lock, held by {held_by}"
            )

        with copart_job_lock(wait=True, on_wait=announce):
            self._run(limit=options.get('limit'), lots=options.get('lots'))


    def _run(self, limit=None, lots=None):
        from datetime import timedelta
        from django.utils import timezone
        from cars.video_utils import VIDEO_RECHECK_INTERVAL

        # Keep the default production cap; CLI limits can only reduce it.
        if limit is not None and limit < 1:
            raise CommandError("--limit must be at least 1.")

        run_limit = min(
            limit if limit is not None else self.MAX_CARS_PER_RUN,
            self.MAX_CARS_PER_RUN,
        )

        lots = lots or []
        for lot in lots:
            if not lot.isdigit():
                raise CommandError(
                    f"Invalid Copart lot number {lot!r}; use digits only."
                )

        now = timezone.now()
        recent_cutoff = now - timedelta(days=7)
        refresh_cutoff = now - timedelta(hours=1)

        car_ids = []
        seen = set()
        media_priority_ids = set()
        priority_counts = {}

        def add_priority(name, queryset, limit=None, media_only=False):
            """Add unique cars in priority order, respecting the run limit."""
            added = 0

            for car_id in queryset.values_list("pk", flat=True).iterator(
                chunk_size=2000
            ):
                if len(car_ids) >= run_limit:
                    break
                if car_id in seen:
                    continue

                seen.add(car_id)
                car_ids.append(car_id)
                if media_only:
                    media_priority_ids.add(car_id)
                added += 1

                if len(car_ids) >= run_limit:
                    break
                if limit is not None and added >= limit:
                    break

            priority_counts[name] = added
            return len(car_ids) < run_limit

        if lots:
            for lot in lots:
                matches = Car.objects.filter(
                    auction="Copart",
                    lot_number__regex=rf"/lot/{lot}/?$",
                ).filter(
                    Q(unified_auction_date__isnull=True)
                    | Q(unified_auction_date__lte=now)
                ).order_by("pk").values_list("pk", flat=True)

                for car_id in matches:
                    if car_id not in seen:
                        seen.add(car_id)
                        car_ids.append(car_id)

                    if len(car_ids) >= run_limit:
                        break

                if len(car_ids) >= run_limit:
                    break

            priority_counts["Explicit lot selection"] = len(car_ids)

            if not car_ids:
                raise CommandError(
                    "No eligible non-future Copart record matched the supplied lot number(s). "
                    "Future-dated lots are excluded from normal lot updates."
                )

        else:
            deferred_unavailable_ids = (
                CopartImageRepairFailure.objects.filter(
                    next_retry_at__gt=now,
                    last_error__icontains="No lotDetails returned",
                ).values_list("car_id", flat=True)
            )

            base = Car.objects.filter(
                auction="Copart",
                updated_at__lte=refresh_cutoff,
            ).filter(
                Q(unified_auction_date__isnull=True)
                | Q(unified_auction_date__lte=now)
            ).exclude(pk__in=deferred_unavailable_ids)

            video_retry_cutoff = now - VIDEO_RECHECK_INTERVAL
            video_window_end = now + timedelta(days=4)
            has_missing_second_image = (
                Q(imageL2__isnull=True)
                | Q(imageL2="")
                | Q(imageH2__isnull=True)
                | Q(imageH2="")
            )
            has_missing_video = Q(video_url__isnull=True) | Q(video_url="")

            upcoming_media_due = (
                Car.objects.filter(
                    auction="Copart",
                    lotSold=False,
                    unified_auction_date__gt=now,
                    unified_auction_date__lte=video_window_end,
                )
                .filter(has_missing_video | has_missing_second_image)
                .filter(
                    Q(video_checked_at__isnull=True)
                    | Q(video_checked_at__lte=video_retry_cutoff)
                )
                .exclude(pk__in=deferred_unavailable_ids)
                .order_by("unified_auction_date", "updated_at", "pk")
            )

            # Reserve 5% for media-only checks to limit extra Copart traffic;
            # split the rest evenly across image repair, recent sales, and
            # ordinary unsold refreshes.
            video_bucket_quota = max(1, run_limit // 20)
            bucket_quota = max(1, (run_limit - video_bucket_quota) // 3)

            has_missing_priority_image = (
                Q(imageL2__isnull=True)
                | Q(imageL2="")
                | Q(imageH2__isnull=True)
                | Q(imageH2="")
            )

            missing_sale_price = (
                Q(last_sale_price__isnull=True)
                | Q(last_sale_price__lte=0)
            )

            recent_sold = base.filter(
                lotSold=True,
                updated_at__gte=recent_cutoff,
            )

            missing_images = base.filter(
                has_missing_priority_image
            ).order_by("lotSold", "updated_at", "pk")

            unsold_due = base.filter(
                lotSold=False
            ).order_by("updated_at", "pk")

            # First allocation: upcoming unsold records needing a video check.
            # Only the next four days are considered; worker uses media-only mode (images and video).
            add_priority(
                "Upcoming unsold cars needing video/image repair (next 4 days; media-only)",
                upcoming_media_due,
                limit=video_bucket_quota,
                media_only=True,
            )

            # Second allocation: missing primary images, unsold cars first.
            add_priority(
                "Missing primary images (unsold first)",
                missing_images,
                limit=bucket_quota,
            )

            # Third allocation: recent sold cars needing a sale-price update.
            sold_start = len(car_ids)

            add_priority(
                "Recently sold, missing sale price",
                recent_sold.filter(missing_sale_price).order_by(
                    "updated_at", "pk"
                ),
                limit=bucket_quota,
            )

            sold_used = len(car_ids) - sold_start
            sold_remaining = max(0, bucket_quota - sold_used)

            if sold_remaining and len(car_ids) < run_limit:
                add_priority(
                    "Recently sold, other price refreshes",
                    recent_sold.order_by("updated_at", "pk"),
                    limit=sold_remaining,
                )

            # Fourth allocation: non-future unsold cars that may have just sold.
            add_priority(
                "Unsold cars due for refresh",
                unsold_due,
                limit=bucket_quota,
            )

            # Share unused capacity between image repair and recent sold updates.
            remaining = run_limit - len(car_ids)
            if remaining > 0:
                add_priority(
                    "Additional missing-image repairs",
                    missing_images,
                    limit=(remaining + 1) // 2,
                )

            remaining = run_limit - len(car_ids)
            if remaining > 0:
                add_priority(
                    "Additional recently sold refreshes",
                    recent_sold.order_by("updated_at", "pk"),
                    limit=remaining,
                )

            remaining = run_limit - len(car_ids)
            if remaining > 0:
                add_priority(
                    "Remaining missing-image repairs",
                    missing_images,
                    limit=remaining,
                )

            remaining = run_limit - len(car_ids)
            if remaining > 0:
                add_priority(
                    "Remaining unsold refreshes",
                    unsold_due,
                    limit=remaining,
                )

            remaining = run_limit - len(car_ids)
            if remaining > 0:
                add_priority(
                    "Additional upcoming media repairs (next 4 days; media-only)",
                    upcoming_media_due,
                    limit=remaining,
                    media_only=True,
                )

            remaining = run_limit - len(car_ids)
            if remaining > 0:
                add_priority(
                    "Other eligible non-future Copart cars",
                    base.order_by("updated_at", "pk"),
                    limit=remaining,
                )

        # The worker uses this set to avoid the full lot-details/VIN request for
        # the upcoming-media priority while retaining the normal update path.
        self.media_priority_ids = media_priority_ids
        self.total = len(car_ids)

        if not self.total:
            self.stdout.write("No cars found.")
            return

        self.progress = 0
        self.progress_lock = Lock()
        self.abort_reason = None
        # Shared worker stop: peers finish only requests already in flight.
        self._abort_event = Event()
        # Shared bot-challenge gate: one worker probes while its peer pauses.
        self._bot_cooldown_event = Event()
        self._bot_cooldown_lock = Lock()
        self._bot_cooldown_generation = 0
        self.prevent_restart_on_exit = False
        self.start_time = time.time()
        self._start_stall_watchdog()

        self.stdout.write(
            f"Selected {self.total:,} cars for this run "
            f"(maximum {run_limit:,})."
        )

        for name, count in priority_counts.items():
            self.stdout.write(f"  {name}: {count:,}")

        self.stdout.write(
            f"Starting {self.MAX_WORKERS} worker(s)..."
        )

        chunks = [
            car_ids[i::self.MAX_WORKERS]
            for i in range(self.MAX_WORKERS)
        ]

        with ThreadPoolExecutor(
            max_workers=self.MAX_WORKERS
        ) as executor:
            futures = [
                executor.submit(self.worker, chunk)
                for chunk in chunks
                if chunk
            ]

            for future in as_completed(futures):
                future.result()

        if self.abort_reason:
            if self.prevent_restart_on_exit:
                self.stderr.write(
                    self.style.ERROR(
                        f"{self.abort_reason} "
                        "Exiting with status 75 to prevent automatic restart."
                    )
                )
                raise SystemExit(75)

            raise CommandError(self.abort_reason)

        elapsed = time.time() - self.start_time

        print()

        self.stdout.write(
            self.style.SUCCESS(
                f"\nFinished.\n"
                f"Processed: {self.progress:,}/{self.total:,}\n"
                f"Elapsed: {elapsed:.1f} sec\n"
                f"Average: "
                f"{self.progress / max(elapsed, 1):.2f} cars/sec"
            )
        )
