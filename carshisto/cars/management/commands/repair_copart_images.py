import os
os.environ.setdefault("DJANGO_ALLOW_ASYNC_UNSAFE", "true")

import re
import time
from datetime import timedelta

from django.core.management.base import BaseCommand, CommandError
from django.db.models import Q
from django.utils import timezone

from cars.models import Car, CopartImageRepairFailure
from cars.copart.api import CopartAPI
from cars.copart.browser import CopartBrowser
from cars.copart.exceptions import (
    BotDetectedError, ImageEndpointUnavailableError,
)
from cars.copart.lock import CopartJobRunning, copart_job_lock
from cars.copart.mapper import CopartMapper
from cars.copart.service import CopartService


class Command(BaseCommand):
    help = "Repair missing Copart images without updating vehicle details."

    IMAGE_FIELDS = tuple(
        field.name
        for field in Car._meta.concrete_fields
        if re.fullmatch(r"image[HL]\d+", field.name)
    )
    PRIORITY_FIELDS = ("imageL2", "imageH2")

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int, default=200)
        parser.add_argument("--sleep", type=float, default=0.3)
        parser.add_argument(
            "--lot",
            action="append",
            default=[],
            help="Specific Copart lot number or lot URL; repeatable.",
        )

    def handle(self, *args, **options):
        limit = options["limit"]
        pause = options["sleep"]

        if limit < 1:
            raise CommandError("--limit must be at least 1.")
        if pause < 0:
            raise CommandError("--sleep cannot be negative.")

        try:
            with copart_job_lock(wait=False):
                self._run(limit, pause, options["lot"])
        except CopartJobRunning as exc:
            self.stdout.write(self.style.WARNING(f"Skipped: {exc}"))

    @staticmethod
    def _missing_primary(car):
        return [
            field for field in Command.PRIORITY_FIELDS
            if not getattr(car, field, None)
        ]

    @staticmethod
    def _schedule_retry(car_id, reason):
        now = timezone.now()
        reason_text = str(reason)
        reason_lower = reason_text.lower()

        state, _ = CopartImageRepairFailure.objects.get_or_create(
            car_id=car_id,
            defaults={
                "attempts": 0,
                "next_retry_at": now,
                "last_attempt_at": now,
                "last_error": "",
            },
        )

        attempts = state.attempts + 1

        if "no lotdetails returned" in reason_lower:
            # Old, removed or unavailable lots should not monopolize batches.
            delay_minutes = 7 * 24 * 60
        elif "bot challenge" in reason_lower:
            delay_minutes = min(
                1440, 60 * (2 ** min(attempts - 1, 5))
            )
        else:
            delay_minutes = min(
                1440, 15 * (2 ** min(attempts - 1, 7))
            )

        state.attempts = attempts
        state.last_attempt_at = now
        state.next_retry_at = now + timedelta(minutes=delay_minutes)
        state.last_error = reason_text[:2000]
        state.save(update_fields=[
            "attempts",
            "last_attempt_at",
            "next_retry_at",
            "last_error",
        ])

    @staticmethod
    def _lot_number(value):
        value = str(value).strip()
        match = re.search(r"/lot/(\d+)", value)
        if match:
            return match.group(1)
        if re.fullmatch(r"\d+", value):
            return value
        raise CommandError(
            f"Invalid Copart lot value {value!r}; provide digits or a /lot/ URL."
        )

    def _run(self, limit, pause, requested_lots):
        now = timezone.now()

        missing_primary = (
            Q(imageL2__isnull=True) | Q(imageL2="")
            | Q(imageH2__isnull=True) | Q(imageH2="")
        )

        queryset = (
            Car.objects.filter(auction="Copart")
            .filter(missing_primary)
            .filter(lot_number__isnull=False)
            .exclude(lot_number="")
        )

        if requested_lots:
            lot_filter = Q()
            for item in requested_lots:
                lot = self._lot_number(item)
                lot_filter |= Q(
                    lot_number__regex=rf"/lot/{re.escape(lot)}(\.0)?$"
                )
            queryset = queryset.filter(lot_filter)
            # An explicit --lot request bypasses its retry timer.
        else:
            deferred_ids = (
                CopartImageRepairFailure.objects
                .filter(next_retry_at__gt=now)
                .values_list("car_id", flat=True)
            )
            queryset = queryset.exclude(pk__in=deferred_ids)

        lot_ids = list(
            queryset.order_by("lotSold", "updated_at", "pk")
            .values_list("pk", flat=True)[:limit]
        )

        if not lot_ids:
            self.stdout.write("No eligible Copart image repairs.")
            return

        self.stdout.write(
            f"Selected {len(lot_ids):,} Copart image repair(s)."
        )

        browser = CopartBrowser()
        done = fields_filled = primary_complete = failed = 0

        try:
            browser.login()
            api = CopartAPI(browser)

            for index, car_id in enumerate(lot_ids, start=1):
                try:
                    car = Car.objects.only(
                        "pk", "lot_number", *self.IMAGE_FIELDS
                    ).get(pk=car_id)

                    lot = CopartService.extract_lot_number(car.lot_number)

                    # Do not ask the image endpoint for lots with no details.
                    details = api.get_lot_details(lot)
                    if not isinstance(details, dict) or details.get("returnCode") != 1:
                        self._schedule_retry(
                            car_id,
                            "Lot details API returned an unexpected response",
                        )
                        failed += 1
                    else:
                        lot_data = (
                            (details.get("data") or {}).get("lotDetails")
                        )

                        if not isinstance(lot_data, dict) or not lot_data:
                            self._schedule_retry(
                                car_id,
                                "No lotDetails returned; lot may be unavailable",
                            )
                            failed += 1
                        else:
                            before = {
                                name: getattr(car, name, None)
                                for name in self.IMAGE_FIELDS
                            }

                            images = api.get_lot_images(lot)

                            if (
                                isinstance(images, dict)
                                and images.get("returnCode") not in (None, 1)
                            ):
                                raise RuntimeError(
                                    "Image endpoint returned "
                                    f"returnCode={images.get('returnCode')}"
                                )

                            CopartMapper.update_images(car, images)

                            changed = {
                                name: getattr(car, name)
                                for name in self.IMAGE_FIELDS
                                if not before[name] and getattr(car, name, None)
                            }

                            if changed:
                                # Save image columns only; preserve updated_at.
                                Car.objects.filter(pk=car_id).update(**changed)
                                fields_filled += len(changed)

                            missing = self._missing_primary(car)

                            if missing:
                                self._schedule_retry(
                                    car_id,
                                    "Primary image fields remain empty: "
                                    + ", ".join(missing),
                                )
                                failed += 1
                            else:
                                CopartImageRepairFailure.objects.filter(
                                    car_id=car_id
                                ).delete()
                                primary_complete += 1

                    done += 1

                except ImageEndpointUnavailableError as exc:
                    self._schedule_retry(
                        car_id,
                        f"Copart image endpoint temporarily unavailable: {exc}",
                    )
                    failed += 1
                    raise CommandError(
                        "Copart image endpoint is temporarily unavailable. "
                        "Stopping image repair; a retry has been scheduled."
                    ) from exc

                except BotDetectedError as exc:
                    self._schedule_retry(
                        car_id, f"Copart bot challenge: {exc}"
                    )
                    raise CommandError(
                        "Copart returned a bot challenge. Stopping this run "
                        "to avoid repeated requests against a challenged session."
                    ) from exc

                except CommandError:
                    raise

                except Exception as exc:
                    self._schedule_retry(car_id, exc)
                    done += 1
                    failed += 1
                    self.stderr.write(
                        f"Image repair failed for pk={car_id}: "
                        f"{type(exc).__name__}: {exc}"
                    )

                if index % 25 == 0 or index == len(lot_ids):
                    self.stdout.write(
                        f"Progress {index}/{len(lot_ids)} | "
                        f"fields filled={fields_filled} | "
                        f"primary complete={primary_complete} | "
                        f"failed/deferred={failed}"
                    )

                if pause and index < len(lot_ids):
                    time.sleep(pause)

        finally:
            browser.close()

        self.stdout.write(self.style.SUCCESS(
            f"Image repair finished: attempted={done}, "
            f"fields filled={fields_filled}, "
            f"primary complete={primary_complete}, "
            f"failed/deferred={failed}."
        ))
