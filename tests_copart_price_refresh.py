"""Browser-session price refresh: overlay, refresh, lot selection."""

import os
from io import StringIO
from datetime import timedelta
from decimal import Decimal
from unittest import mock

from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone

from cars.copart.exceptions import (
    BotDetectedError,
    DynamicEndpointUnavailableError,
    LotNotAvailableError,
    SessionExpiredError,
)
from cars.copart.lock import CopartJobRunning, copart_job_lock
from cars.copart.api import CopartAPI
from cars.copart.service import CopartService
from cars.management.commands import refresh_copart_prices as command
from cars.management.commands.refresh_copart_prices import Command
from cars.models import Car, CarPriceSnapshot, CarView


class _FakeAPI:
    """Stands in for CopartAPI, which talks to Copart through Playwright."""

    def __init__(self, solr, dynamic=None, dynamic_error=None):
        self.solr = solr
        self.dynamic = dynamic
        self.dynamic_error = dynamic_error
        self.dynamic_calls = 0

    def get_lot_details(self, lot):
        return self.solr

    def check_session(self):
        if self.solr.get("returnCode") != 1:
            raise SessionExpiredError("Fake Copart session expired")
        return True

    def get_lot_dynamic(self, lot):
        self.dynamic_calls += 1
        if self.dynamic_error:
            raise self.dynamic_error
        return self.dynamic

    def get_lot_images(self, lot):
        return {"returnCode": 1, "data": {"imagesList": {}}}


def _service(solr, dynamic=None, dynamic_error=None):
    service = CopartService.__new__(CopartService)
    service.api = _FakeAPI(solr, dynamic, dynamic_error)
    return service


def _solr(**overrides):
    lot = {
        "fv": "1C4RJFCTXDC619139",
        "ln": "62591606",
        "hb": 350,
        "bnp": 0,
        "slfg": False,
        # Copart's embedded copy lags behind the auction.
        "dynamicLotDetails": {
            "currentBid": 350,
            "buyTodayBid": 3550.0,
            "sellerReserveMet": False,
            "lotSold": False,
            "saleStatus": "MINIMUM_BID",
        },
    }
    lot.update(overrides)
    return {"returnCode": 1, "data": {"lotDetails": lot}}


def _dynamic(**overrides):
    block = {
        "currentBid": 2900,
        "buyTodayBid": 0.0,
        "sellerReserveMet": False,
        "lotSold": False,
        "saleStatus": "ON_APPROVAL",
    }
    block.update(overrides)
    return block


class DynamicEndpointAPITests(TestCase):
    def test_dynamic_request_challenge_becomes_optional_failure(self):
        api = CopartAPI.__new__(CopartAPI)

        with mock.patch.object(api, "_begin_dynamic_request", return_value=False), \
                mock.patch.object(
                    api, "_fetch", side_effect=BotDetectedError("challenge")
                ), \
                mock.patch.object(
                    api, "_trip_dynamic_circuit", return_value=900
                ) as trip:
            with self.assertRaises(DynamicEndpointUnavailableError):
                api.get_lot_dynamic("62591606")

        trip.assert_called_once_with()

    def test_contactinfo_challenge_still_propagates(self):
        api = CopartAPI.__new__(CopartAPI)

        with mock.patch.object(api, "_begin_dynamic_request", return_value=False), \
                mock.patch.object(api, "_fetch", return_value={"returnCode": 0}), \
                mock.patch.object(
                    api, "check_session",
                    side_effect=BotDetectedError("contactinfo challenge"),
                ):
            with self.assertRaises(BotDetectedError):
                api.get_lot_dynamic("62591606")


class _CarMixin:
    def _car(self, **kwargs):
        defaults = dict(
            fetch_data=False, auction='Copart', vin='1C4RJFCTXDC619139',
            slug='copart-refresh-lot', Make='JEEP', Model='CHEROKEE',
            imageH1='https://example.invalid/1.jpg',
            lot_number='https://www.copart.com/lot/62591606',
        )
        defaults.update(kwargs)
        return Car.objects.create(**defaults)


class RefreshPricesTests(_CarMixin, TestCase):
    def test_dynamic_endpoint_overrides_the_embedded_block(self):
        car = self._car(hb=350, currentBid=350, buyTodayBid=3550.0)
        service = _service(_solr(), _dynamic())

        service.refresh_prices(car)

        car.refresh_from_db()
        self.assertEqual(car.currentBid, '2900')
        self.assertEqual(car.saleStatus, 'ON_APPROVAL')
        self.assertEqual(car.buyTodayBid, '0.0')
        self.assertIsNotNone(car.detailsRefreshedAt)
        snapshot = car.price_snapshots.order_by('-recorded_at').first()
        self.assertEqual(snapshot.current_bid, Decimal('2900.00'))
        self.assertEqual(snapshot.source, CarPriceSnapshot.SOURCE_LIVE)

    def test_sold_lot_records_the_final_price_and_reserve(self):
        car = self._car(hb=350, lotSold=False)
        service = _service(
            _solr(),
            _dynamic(lotSold=True, sellerReserveMet=True, buyTodayBid=4200.0),
        )

        self.assertTrue(service.refresh_prices(car))

        car.refresh_from_db()
        self.assertTrue(car.lotSold)
        self.assertEqual(car.sellerReserveMet, 'True')
        snapshot = car.price_snapshots.order_by('-recorded_at').first()
        self.assertEqual(snapshot.current_bid, Decimal('2900.00'))
        self.assertEqual(snapshot.buy_now, Decimal('4200.00'))
        self.assertTrue(snapshot.sold)

    def test_embedded_block_is_kept_when_the_endpoint_fails(self):
        car = self._car(hb=350)
        service = _service(_solr(), dynamic_error=ValueError('boom'))

        service.refresh_prices(car)

        car.refresh_from_db()
        self.assertEqual(car.currentBid, '350')
        self.assertEqual(car.saleStatus, 'MINIMUM_BID')

    def test_embedded_block_is_kept_when_dynamic_endpoint_is_challenged(self):
        car = self._car(hb=350)
        service = _service(
            _solr(),
            dynamic_error=DynamicEndpointUnavailableError("dynamic challenged"),
        )

        service.refresh_prices(car)

        car.refresh_from_db()
        self.assertEqual(car.currentBid, "350")
        self.assertEqual(car.saleStatus, "MINIMUM_BID")

    def test_unexpected_return_code_is_a_session_problem(self):
        car = self._car()
        service = _service({"returnCode": 0})

        with self.assertRaises(SessionExpiredError):
            service.refresh_prices(car)

    def test_missing_lot_details_is_not_a_session_problem(self):
        car = self._car()
        service = _service({"returnCode": 1, "data": {}})

        with self.assertRaises(LotNotAvailableError):
            service.refresh_prices(car)

    def test_masked_vin_still_updates_prices(self):
        # Copart masks the VIN on plenty of live lots; through the browser
        # session that is not a sign of an expired login.
        car = self._car()
        service = _service(_solr(fv='1C4RJFCTXDC******'), _dynamic())

        service.refresh_prices(car)

        car.refresh_from_db()
        self.assertEqual(car.currentBid, '2900')


class UpdateCarOverlayTests(_CarMixin, TestCase):
    def test_full_update_uses_the_dynamic_bid_endpoint(self):
        car = self._car()
        service = _service(_solr(), _dynamic())

        service.update_car(car)

        self.assertEqual(service.api.dynamic_calls, 1)
        self.assertEqual(car.currentBid, 2900)
        self.assertEqual(car.saleStatus, 'ON_APPROVAL')


class _FakeBrowser:
    logins = 0

    def login(self):
        type(self).logins += 1
        return self

    def close(self):
        pass


class _RecordingService:
    refreshed = []

    def __init__(self, browser):
        pass

    def refresh_prices(self, car):
        type(self).refreshed.append(car.pk)
        return False


class ParallelRunTests(_CarMixin, TestCase):
    def test_each_worker_logs_in_and_the_lots_are_split(self):
        cars = [
            self._car(
                vin=f'PARALLELVIN{i:05d}', slug=f'parallel-{i}',
                lot_number=f'https://www.copart.com/lot/7000000{i}',
            )
            for i in range(4)
        ]
        _FakeBrowser.logins = 0
        _RecordingService.refreshed = []

        with mock.patch.object(command, 'CopartBrowser', _FakeBrowser), \
                mock.patch.object(command, 'CopartService', _RecordingService):
            call_command(
                'refresh_copart_prices',
                '--viewed-days', '0', '--workers', '2', '--sleep', '0',
            )

        self.assertEqual(_FakeBrowser.logins, 2)
        self.assertCountEqual(
            _RecordingService.refreshed, [c.pk for c in cars]
        )


class GoneLotTests(_CarMixin, TestCase):
    def test_a_lot_gone_from_copart_is_reported_and_stamped(self):
        car = self._car()

        class _GoneService:
            def __init__(self, browser):
                pass

            def refresh_prices(self, car):
                raise LotNotAvailableError('Lot 62591606: no lot details')

        out = StringIO()
        with mock.patch.object(command, 'CopartBrowser', _FakeBrowser), \
                mock.patch.object(command, 'CopartService', _GoneService):
            call_command(
                'refresh_copart_prices',
                '--viewed-days', '0', '--sleep', '0', stdout=out,
            )

        self.assertIn('Gone: Lot 62591606', out.getvalue())
        self.assertIn('1 gone from Copart, 0 failed', out.getvalue())
        car.refresh_from_db()
        # Stamped, so the next run does not pick it first all over again.
        self.assertIsNotNone(car.detailsRefreshedAt)


class JobLockTests(_CarMixin, TestCase):
    def test_refresh_skips_while_another_job_holds_the_lock(self):
        self._car()
        _FakeBrowser.logins = 0
        _RecordingService.refreshed = []

        with copart_job_lock(), \
                mock.patch.object(command, 'CopartBrowser', _FakeBrowser), \
                mock.patch.object(command, 'CopartService',
                                  _RecordingService):
            call_command(
                'refresh_copart_prices', '--viewed-days', '0', '--sleep', '0',
            )

        self.assertEqual(_FakeBrowser.logins, 0)
        self.assertEqual(_RecordingService.refreshed, [])

    def test_ignore_lock_runs_anyway(self):
        car = self._car()
        _RecordingService.refreshed = []

        with copart_job_lock(), \
                mock.patch.object(command, 'CopartBrowser', _FakeBrowser), \
                mock.patch.object(command, 'CopartService',
                                  _RecordingService):
            call_command(
                'refresh_copart_prices', '--viewed-days', '0', '--sleep', '0',
                '--ignore-lock',
            )

        self.assertEqual(_RecordingService.refreshed, [car.pk])

    def test_waiting_caller_is_told_who_holds_the_lock(self):
        seen = []

        with copart_job_lock():
            with self.assertRaises(CopartJobRunning) as caught:
                with copart_job_lock(on_wait=seen.append):
                    pass

        self.assertEqual(seen, [])
        self.assertIn(f'pid {os.getpid()}', str(caught.exception))

    def test_lock_is_released_after_use(self):
        with copart_job_lock():
            with self.assertRaises(CopartJobRunning):
                with copart_job_lock():
                    pass

        with copart_job_lock():
            pass


class LotSelectionTests(_CarMixin, TestCase):
    def _options(self, **overrides):
        options = dict(
            lot=[], vin=[], limit=10, viewed_days=7, sleep=0,
            auction_within=0, auction_within_hours=0, unsold_only=False,
            workers=1, ignore_lock=False,
        )
        options.update(overrides)
        return options

    def test_explicit_lot_ignores_freshness(self):
        car = self._car(detailsRefreshedAt=timezone.now())
        self._car(vin='OTHERVIN00000001', slug='other',
                  lot_number='https://www.copart.com/lot/99999999')

        picked = Command()._select_queryset(self._options(lot=['62591606']))

        self.assertEqual([c.pk for c in picked], [car.pk])

    def test_only_recently_viewed_stale_lots_are_picked(self):
        viewed = self._car()
        CarView.objects.create(car=viewed)
        self._car(vin='OTHERVIN00000001', slug='other',
                  lot_number='https://www.copart.com/lot/99999999')

        picked = Command()._select_queryset(self._options())

        self.assertEqual([c.pk for c in picked], [viewed.pk])

    def test_fresh_lots_are_skipped_and_sold_lots_age_longer(self):
        now = timezone.now()
        fresh = self._car(detailsRefreshedAt=now - timedelta(minutes=5))
        sold_recent = self._car(
            vin='SOLDVIN000000001', slug='sold-recent', lotSold=True,
            lot_number='https://www.copart.com/lot/11111111',
            detailsRefreshedAt=now - timedelta(hours=2),
        )
        sold_old = self._car(
            vin='SOLDVIN000000002', slug='sold-old', lotSold=True,
            lot_number='https://www.copart.com/lot/22222222',
            detailsRefreshedAt=now - timedelta(days=2),
        )
        for car in (fresh, sold_recent, sold_old):
            CarView.objects.create(car=car)

        picked = Command()._select_queryset(self._options())

        self.assertEqual([c.pk for c in picked], [sold_old.pk])

    def test_viewed_days_zero_considers_every_lot(self):
        car = self._car()

        picked = Command()._select_queryset(self._options(viewed_days=0))

        self.assertEqual([c.pk for c in picked], [car.pk])

    def test_unsold_only_skips_sold_lots(self):
        live = self._car()
        self._car(vin='SOLDVIN000000003', slug='sold', lotSold=True,
                  lot_number='https://www.copart.com/lot/33333333')

        picked = Command()._select_queryset(
            self._options(viewed_days=0, unsold_only=True)
        )

        self.assertEqual([c.pk for c in picked], [live.pk])

    def test_default_selection_includes_sold_lots_for_reauction_detection(self):
        sold = self._car(
            lotSold=True,
            detailsRefreshedAt=timezone.now() - timedelta(days=1),
        )

        picked = Command()._select_queryset(
            self._options(viewed_days=0)
        )

        self.assertEqual([c.pk for c in picked], [sold.pk])

    def test_auction_within_keeps_imminent_sales_only(self):
        now = timezone.now()
        soon = self._car(ad=now + timedelta(hours=8))
        self._car(vin='LATERVIN00000001', slug='later',
                  lot_number='https://www.copart.com/lot/44444444',
                  ad=now + timedelta(days=9))
        self._car(vin='NODATEVIN0000001', slug='no-date',
                  lot_number='https://www.copart.com/lot/55555555')

        picked = Command()._select_queryset(
            self._options(viewed_days=0, auction_within=2)
        )

        self.assertEqual([c.pk for c in picked], [soon.pk])

    def test_auction_within_hours_is_finer_than_a_day(self):
        now = timezone.now()
        imminent = self._car(ad=now + timedelta(hours=4))
        self._car(vin='TOMORROWVIN00001', slug='tomorrow',
                  lot_number='https://www.copart.com/lot/66666666',
                  ad=now + timedelta(hours=20))

        picked = Command()._select_queryset(
            self._options(viewed_days=0, auction_within_hours=6)
        )

        self.assertEqual([c.pk for c in picked], [imminent.pk])
