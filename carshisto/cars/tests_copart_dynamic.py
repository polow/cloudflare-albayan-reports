"""Copart dynamic bid data: current/sold price, buy-today offer, reserve."""

from decimal import Decimal
from unittest import mock

from django.test import TestCase

from cars import live_refresh
from cars.live_refresh import _refresh_copart
from cars.models import Car, CarPriceSnapshot
from cars.price_history import prices_from_car


def _dynamic_payload(**overrides):
    lot = {
        "buyTodayFlag": "N",
        "buyTodayBid": 0.0,
        "currentBid": 2900,
        "sellerReserveMet": False,
        "lotSold": False,
        "saleStatus": "ON_APPROVAL",
    }
    lot.update(overrides)
    return {"returnCode": 1, "data": {"lotDetails": lot}}


def _solr_payload(**overrides):
    lot = {"fv": "1C4RJFAG0FC123456", "hb": 100, "bnp": 0, "slfg": False}
    lot.update(overrides)
    return {"returnCode": 1, "data": {"lotDetails": lot}}


class _Response:
    headers = {"Content-Type": "application/json"}
    status_code = 200
    content = b"{}"
    text = ""

    def __init__(self, payload):
        self._payload = payload

    def json(self):
        return self._payload


def _fake_get(solr, dynamic):
    def get(url, **kwargs):
        return _Response(dynamic if "/dynamic/" in url else solr)
    return get


class CopartPriceSelectionTests(TestCase):
    def _car(self, **kwargs):
        defaults = dict(
            fetch_data=False, auction='Copart', vin='COPARTDYN0000001',
            slug='copart-dynamic-lot', Make='KIA', Model='SPORTAGE',
            imageH1='https://example.invalid/1.jpg',
            lot_number='https://www.copart.com/lot/62591606',
        )
        defaults.update(kwargs)
        return Car.objects.create(**defaults)

    def test_dynamic_values_win_over_the_static_ones(self):
        car = self._car(hb=100, bnp=200, currentBid=2900, buyTodayBid=3500)
        self.assertEqual(
            prices_from_car(car)[:2], (Decimal('2900.00'), Decimal('3500.00'))
        )

    def test_static_values_are_the_fallback(self):
        car = self._car(hb=100, bnp=200, currentBid=0, buyTodayBid=0.0)
        self.assertEqual(
            prices_from_car(car)[:2], (Decimal('100.00'), Decimal('200.00'))
        )

    def test_sold_lot_snapshots_the_final_bid(self):
        car = self._car(hb=100, currentBid=2900, lotSold=True)
        snapshot = car.price_snapshots.get()
        self.assertEqual(snapshot.current_bid, Decimal('2900.00'))
        self.assertTrue(snapshot.sold)

    def test_server_rendered_page_shows_final_bid_and_reserve(self):
        car = self._car(
            hb=100, currentBid=2900, buyTodayBid=3500,
            lotSold=True, sellerReserveMet=False,
        )
        html = self.client.get(f'/car/{car.vin}/{car.slug}/').content.decode()
        self.assertIn('Final bid', html)
        self.assertIn('$2,900', html)
        self.assertIn('$3,500', html)
        self.assertIn('Seller reserve', html)
        self.assertIn('Not met', html)

    def test_detail_api_exposes_the_dynamic_fields(self):
        car = self._car(currentBid=2900, buyTodayBid=3500, sellerReserveMet=True)
        data = self.client.get(
            f'/root/api/{car.vin}/{car.slug}/',
            HTTP_REFERER='https://al-bayan.ly/',
        ).json()['car']
        self.assertEqual(data['currentBid'], '2900')
        self.assertEqual(data['buyTodayBid'], '3500')
        self.assertEqual(data['sellerReserveMet'], 'True')


class CopartLiveRefreshTests(TestCase):
    def _car(self, **kwargs):
        defaults = dict(
            fetch_data=False, auction='Copart', vin='COPARTDYN0000002',
            slug='copart-refresh-lot',
            lot_number='https://www.copart.com/lot/62591606',
            hb=100, bnp=0,
        )
        defaults.update(kwargs)
        return Car.objects.create(**defaults)

    def _refresh(self, car, dynamic, solr=None, sold=False):
        # The refresh runs in its own thread in production and hands its
        # connection back when it is done; inside a TestCase that would close
        # the transaction the test data lives in.
        with mock.patch('cars.live_refresh.connection'), mock.patch(
            'cars.live_refresh.close_old_connections'
        ), mock.patch(
            'cars.copart.session.load_session', return_value=('c=1', 'UA')
        ), mock.patch(
            'cars.live_refresh.requests.get',
            side_effect=_fake_get(solr or _solr_payload(), dynamic),
        ):
            live_refresh._slots.acquire()  # the worker releases it on exit
            _refresh_copart(car.pk, sold=sold)
        car.refresh_from_db()
        return car

    def test_dynamic_endpoint_drives_price_and_reserve(self):
        car = self._refresh(self._car(), _dynamic_payload())
        self.assertEqual(car.currentBid, '2900')
        self.assertEqual(car.sellerReserveMet, 'False')
        self.assertEqual(car.saleStatus, 'ON_APPROVAL')
        snapshot = car.price_snapshots.order_by('-recorded_at', '-id').first()
        self.assertEqual(snapshot.current_bid, Decimal('2900.00'))
        self.assertEqual(snapshot.source, CarPriceSnapshot.SOURCE_LIVE)

    def test_sold_lot_records_the_final_price_and_the_buy_now_offer(self):
        car = self._refresh(
            self._car(),
            _dynamic_payload(
                lotSold=True, currentBid=2900, buyTodayBid=4200,
                sellerReserveMet=True, saleStatus='SOLD',
            ),
        )
        self.assertTrue(car.lotSold)
        self.assertEqual(car.buyTodayBid, '4200')
        self.assertEqual(car.sellerReserveMet, 'True')
        snapshot = car.price_snapshots.order_by('-recorded_at', '-id').first()
        self.assertEqual(snapshot.current_bid, Decimal('2900.00'))
        self.assertEqual(snapshot.buy_now, Decimal('4200.00'))
        self.assertTrue(snapshot.sold)

    def test_embedded_dynamic_block_is_used_when_the_endpoint_fails(self):
        car = self._refresh(
            self._car(),
            {"returnCode": 0},
            solr=_solr_payload(dynamicLotDetails={
                "currentBid": 1750, "buyTodayBid": 0.0,
                "lotSold": False, "sellerReserveMet": True,
                "saleStatus": "PURE_SALE",
            }),
        )
        self.assertEqual(car.currentBid, '1750')
        self.assertEqual(car.sellerReserveMet, 'True')

    def test_sold_lots_are_still_scheduled_for_refresh(self):
        from cars.live_refresh import (
            SOLD_REFRESH_INTERVAL_MINUTES, maybe_refresh_copart,
        )

        car = self._car(lotSold=True)
        with mock.patch('cars.live_refresh.threading.Thread') as thread:
            maybe_refresh_copart(car)
        live_refresh._slots.release()
        thread.assert_called_once()
        self.assertEqual(thread.call_args.kwargs['args'], (car.pk, True))
        self.assertGreater(SOLD_REFRESH_INTERVAL_MINUTES, 15)
