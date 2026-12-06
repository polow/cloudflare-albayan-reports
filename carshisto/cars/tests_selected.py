"""
Tests for the curated `/selected/` showcase and its OTP gate.

Run:
    DJANGO_SETTINGS_MODULE=carshisto.test_settings python3 manage.py test cars.tests_selected
"""
from __future__ import annotations

from datetime import date, timedelta

from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings

from cars.models import Car, SelectedCarsAccess, SelectedCarsOTP
from cars.selected_views import (
    COOKIE_NAME,
    RATE_MAX_FAILURES,
    _get_or_create_otp_for,
    _grant_cookie,
    _today_utc,
    _tomorrow_utc,
)


def _make_car(**kwargs) -> Car:
    """Create a Car bypassing the heavy save() that hits external APIs."""
    base = {
        "vin": kwargs.pop("vin", "TESTVIN0000000001"),
        "lot_number": kwargs.pop("lot_number", "L1"),
        "auction": kwargs.pop("auction", "Copart"),
        "mkn": kwargs.pop("mkn", "KIA"),
        "modelGroup": kwargs.pop("modelGroup", "FORTE"),
        "lcy": kwargs.pop("lcy", "2017"),
        "slug": kwargs.pop("slug", "kia-forte"),
        "is_featured": kwargs.pop("is_featured", False),
    }
    base.update(kwargs)
    return Car.objects.create(fetch_data=False, **base)


@override_settings(SECURE_SSL_REDIRECT=False)
class OTPModelTests(TestCase):
    def test_get_or_create_otp_is_idempotent_per_day(self):
        a = _get_or_create_otp_for(_today_utc())
        b = _get_or_create_otp_for(_today_utc())
        self.assertEqual(a.pk, b.pk)
        self.assertEqual(a.code, b.code)
        self.assertEqual(len(a.code), 6)
        self.assertTrue(a.code.isdigit())

    def test_today_and_tomorrow_are_distinct_rows(self):
        t = _get_or_create_otp_for(_today_utc())
        n = _get_or_create_otp_for(_tomorrow_utc())
        self.assertNotEqual(t.pk, n.pk)
        self.assertEqual(t.valid_date + timedelta(days=1), n.valid_date)

    def test_valid_date_unique_constraint(self):
        SelectedCarsOTP.objects.create(code="111111", valid_date=date(2030, 1, 1))
        with self.assertRaises(Exception):
            SelectedCarsOTP.objects.create(code="222222", valid_date=date(2030, 1, 1))


@override_settings(SECURE_SSL_REDIRECT=False)
class PublicGateTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.otp = _get_or_create_otp_for(_today_utc())

    def _login_with_code(self, code: str):
        # Hit /selected/ once to acquire CSRF cookie
        self.client.get("/selected/")
        token = self.client.cookies.get("csrftoken").value
        return self.client.post(
            "/selected/login/",
            {"code": code, "csrfmiddlewaretoken": token},
            HTTP_X_FORWARDED_FOR="9.9.9.9",
        )

    def test_unauthorized_get_shows_form(self):
        resp = self.client.get("/selected/")
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"/selected/login/", resp.content)
        # Card markup is only emitted in the grid view, not the gate form.
        self.assertNotIn(b'class="grid"', resp.content)
        self.assertNotIn(b'class="card"', resp.content)

    def test_wrong_code_returns_error_and_logs(self):
        resp = self._login_with_code("000000")
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"/selected/login/", resp.content)
        # cookie not granted on failure
        self.assertNotIn(COOKIE_NAME, resp.cookies)
        self.assertEqual(
            SelectedCarsAccess.objects.filter(success=False, ip_address="9.9.9.9").count(),
            1,
        )

    def test_correct_code_grants_cookie_and_redirects(self):
        resp = self._login_with_code(self.otp.code)
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(resp["Location"], "/selected/")
        self.assertIn(COOKIE_NAME, resp.cookies)

        # Following redirect with the cookie should render the grid view
        resp2 = self.client.get("/selected/")
        self.assertEqual(resp2.status_code, 200)
        # No featured cars yet — should land on empty state, NOT gate
        self.assertNotIn(b"/selected/login/", resp2.content)

        # And the access log records the success
        self.assertTrue(SelectedCarsAccess.objects.filter(
            success=True, ip_address="9.9.9.9").exists())

    def test_rate_limit_after_five_failures(self):
        for _ in range(RATE_MAX_FAILURES):
            self._login_with_code("000000")
        resp = self._login_with_code("000000")
        self.assertEqual(resp.status_code, 200)
        body = resp.content.decode()
        # Either the localized "locked" message or its Arabic, both substrings
        # appear in the inlined error div.
        self.assertTrue(
            ("Too many attempts" in body) or ("محاولات كثيرة" in body)
        )

    def test_grid_only_shows_featured_cars(self):
        feat = _make_car(vin="V1", lot_number="L100", slug="featured-one",
                         mkn="KIA", modelGroup="FORTE", is_featured=True)
        _make_car(vin="V2", lot_number="L101", slug="not-featured",
                  mkn="HONDA", modelGroup="CIVIC", is_featured=False)

        # authorize the client
        resp = self._login_with_code(self.otp.code)
        self.assertEqual(resp.status_code, 302)
        resp = self.client.get("/selected/")
        self.assertEqual(resp.status_code, 200)
        body = resp.content.decode()
        self.assertIn("featured-one", body)
        self.assertNotIn("not-featured", body)
        self.assertIn("FORTE", body)
        self.assertNotIn("CIVIC", body)
        # sanity: list above grid mentions the count
        self.assertIn("KIA", body)
        # link target points to existing public car detail (carshisto.urls
        # serves it at /car/<vin>/<slug>/ — no `auction-` prefix).
        self.assertIn(f"/car/{feat.vin}/{feat.slug}/", body)
        self.assertNotIn(f"/car/{feat.auction}-{feat.vin}/", body)

    def test_logout_clears_cookie(self):
        self._login_with_code(self.otp.code)
        self.client.get("/selected/")  # primes csrftoken
        token = self.client.cookies.get("csrftoken").value
        resp = self.client.post(
            "/selected/logout/",
            {"csrfmiddlewaretoken": token},
        )
        self.assertEqual(resp.status_code, 302)
        # After logout, /selected/ should re-prompt
        # (max-age=0 cookie is in resp.cookies, the test client honors it)
        resp = self.client.get("/selected/")
        self.assertIn(b"/selected/login/", resp.content)

    def test_rotating_otp_invalidates_existing_cookies(self):
        self._login_with_code(self.otp.code)
        # Sanity: cookie works
        resp = self.client.get("/selected/")
        self.assertNotIn(b"/selected/login/", resp.content)
        # Now rotate the code for today
        self.otp.code = "999999"
        self.otp.save(update_fields=["code"])
        resp = self.client.get("/selected/")
        # The cookie still has the OLD code → re-prompt
        self.assertIn(b"/selected/login/", resp.content)


@override_settings(SECURE_SSL_REDIRECT=False)
class StaffDashboardTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.staff = User.objects.create_user(
            username="staff1", password="x", is_staff=True,
        )
        self.user = User.objects.create_user(username="user1", password="x")

    def test_dashboard_requires_staff(self):
        c = Client()
        resp = c.get("/root/selected/")
        # Anonymous → redirect to admin login (302) or 403
        self.assertIn(resp.status_code, (302, 403))

        c.login(username="user1", password="x")
        resp = c.get("/root/selected/")
        self.assertIn(resp.status_code, (302, 403))

    def test_dashboard_shows_today_and_tomorrow_codes(self):
        c = Client()
        c.login(username="staff1", password="x")
        resp = c.get("/root/selected/")
        self.assertEqual(resp.status_code, 200)
        body = resp.content.decode()
        today_otp = SelectedCarsOTP.objects.get(valid_date=_today_utc())
        tomorrow_otp = SelectedCarsOTP.objects.get(valid_date=_tomorrow_utc())
        self.assertIn(today_otp.code, body)
        self.assertIn(tomorrow_otp.code, body)
        self.assertIn("Selected cars", body)

    def test_rotate_changes_today_code(self):
        c = Client()
        c.login(username="staff1", password="x")
        # GET first to set csrftoken
        c.get("/root/selected/")
        token = c.cookies.get("csrftoken").value
        original = SelectedCarsOTP.objects.get(valid_date=_today_utc()).code
        resp = c.post(
            "/root/selected/rotate/",
            {"csrfmiddlewaretoken": token},
        )
        self.assertEqual(resp.status_code, 302)
        rotated = SelectedCarsOTP.objects.get(valid_date=_today_utc()).code
        self.assertNotEqual(original, rotated)
        self.assertEqual(len(rotated), 6)


@override_settings(SECURE_SSL_REDIRECT=False)
class ToggleFeaturedTests(TestCase):
    """Inline 'Mark as featured' POST endpoint used by the staff widget on
    public car detail pages."""

    def setUp(self):
        User = get_user_model()
        self.staff = User.objects.create_user(
            username="staff1", password="x", is_staff=True,
        )
        self.user = User.objects.create_user(username="user1", password="x")
        self.car = _make_car(
            vin="V_TOGGLE_001", lot_number="L_TG_1", slug="toggle-test-1",
            mkn="FORD", modelGroup="ESCAPE", is_featured=False,
        )
        self.url = f"/root/cars/{self.car.vin}/toggle-featured/"

    def _staff_post(self, c, data=None):
        # GET something that sets csrftoken cookie. The OTP dashboard is the
        # natural staff entry-point and always sets it.
        c.get("/root/selected/")
        token = c.cookies.get("csrftoken").value
        return c.post(
            self.url,
            {"csrfmiddlewaretoken": token, **(data or {})},
        )

    def test_anonymous_cannot_toggle(self):
        c = Client()
        resp = c.post(self.url, {"next": "/"})
        self.assertIn(resp.status_code, (302, 403))
        self.car.refresh_from_db()
        self.assertFalse(self.car.is_featured)

    def test_non_staff_cannot_toggle(self):
        c = Client()
        c.login(username="user1", password="x")
        resp = c.post(self.url, {"next": "/"})
        self.assertIn(resp.status_code, (302, 403))
        self.car.refresh_from_db()
        self.assertFalse(self.car.is_featured)

    def test_staff_can_toggle_on_then_off(self):
        c = Client()
        c.login(username="staff1", password="x")
        next_url = f"/car/{self.car.vin}/{self.car.slug}/"
        resp = self._staff_post(c, {"next": next_url})
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(resp["Location"], next_url)
        self.car.refresh_from_db()
        self.assertTrue(self.car.is_featured)

        # Toggle again -> back to False
        resp2 = self._staff_post(c, {"next": next_url})
        self.assertEqual(resp2.status_code, 302)
        self.car.refresh_from_db()
        self.assertFalse(self.car.is_featured)

    def test_unsafe_next_falls_back_to_home(self):
        c = Client()
        c.login(username="staff1", password="x")
        resp = self._staff_post(c, {"next": "https://evil.example.com/x"})
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(resp["Location"], "/")

    def test_missing_next_falls_back_to_home(self):
        c = Client()
        c.login(username="staff1", password="x")
        resp = self._staff_post(c)
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(resp["Location"], "/")

    def test_unknown_vin_returns_404(self):
        c = Client()
        c.login(username="staff1", password="x")
        c.get("/root/selected/")
        token = c.cookies.get("csrftoken").value
        resp = c.post(
            "/root/cars/NOSUCHVIN/toggle-featured/",
            {"csrfmiddlewaretoken": token, "next": "/"},
        )
        self.assertEqual(resp.status_code, 404)

    def test_get_not_allowed(self):
        c = Client()
        c.login(username="staff1", password="x")
        resp = c.get(self.url)
        self.assertEqual(resp.status_code, 405)
