"""
Public-facing "Selected cars" showcase, gated by a daily-rotating OTP.

URLs:
  /selected/                    public landing — OTP form OR curated grid
  /selected/login/              POST — validate OTP, set day cookie
  /selected/logout/             POST — clear cookie
  /root/selected/               staff dashboard — today/tomorrow OTP + log
  /root/selected/rotate/        POST — staff issues a new code for today

The "OTP" is one shared rotating code per UTC day. Staff distributes it to
the day's prospects via WhatsApp/Telegram/call. Buyers enter it once and
receive a signed cookie valid until next midnight UTC.

Curation lives on Car.is_featured (boolean). Staff toggles via the inline
widget rendered on each /car/<vin>/<slug>/ page (see cars.seo_views).
"""
from __future__ import annotations

import secrets
from datetime import date, datetime, time, timedelta, timezone as _tz
from html import escape

from django.contrib.admin.views.decorators import staff_member_required
from django.core.signing import BadSignature, SignatureExpired, TimestampSigner
from django.db import IntegrityError
from django.http import HttpResponse, HttpResponseRedirect
from django.utils import timezone
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_http_methods, require_POST

from accounts.i18n import get_lang, html_dir, html_lang, t as _t
from cars.models import Car, SelectedCarsAccess, SelectedCarsOTP
from marketplace.helpers import client_ip, user_agent


COOKIE_NAME = "selected_cars_otp"
COOKIE_SIGNER_SALT = "cars.selected.cookie.v1"
RATE_WINDOW_SECONDS = 60
RATE_MAX_FAILURES = 5
GRID_PAGE_SIZE = 60
OTP_LENGTH = 6


# ----------------------------------------------------------- OTP helpers


def _today_utc() -> date:
    return datetime.now(_tz.utc).date()


def _tomorrow_utc() -> date:
    return _today_utc() + timedelta(days=1)


def _generate_code() -> str:
    """6-digit zero-padded numeric. ~1M space — plenty against the rate-limit."""
    return f"{secrets.randbelow(10 ** OTP_LENGTH):0{OTP_LENGTH}d}"


def _get_or_create_otp_for(day: date, created_by=None) -> SelectedCarsOTP:
    """Return the row for the given UTC date, creating it if missing.

    Uses get_or_create with the unique constraint on valid_date as the
    concurrency guard. A simultaneous request that lost the race will
    fall back to reading the existing row.
    """
    obj, _ = SelectedCarsOTP.objects.get_or_create(
        valid_date=day,
        defaults={"code": _generate_code(), "created_by": created_by},
    )
    return obj


def _rotate_otp_for(day: date, created_by=None) -> SelectedCarsOTP:
    """Force a new code for the given UTC date. Returns the updated row."""
    new_code = _generate_code()
    try:
        obj, created = SelectedCarsOTP.objects.update_or_create(
            valid_date=day,
            defaults={"code": new_code, "created_by": created_by},
        )
    except IntegrityError:
        obj = SelectedCarsOTP.objects.get(valid_date=day)
        obj.code = new_code
        obj.created_by = created_by
        obj.save(update_fields=["code", "created_by"])
    return obj


# ----------------------------------------------------------- Cookie helpers


def _signer() -> TimestampSigner:
    return TimestampSigner(salt=COOKIE_SIGNER_SALT)


def _seconds_until_midnight_utc() -> int:
    now = datetime.now(_tz.utc)
    end = datetime.combine(now.date() + timedelta(days=1), time.min, tzinfo=_tz.utc)
    return max(60, int((end - now).total_seconds()))


def _is_authorized(request) -> bool:
    raw = request.COOKIES.get(COOKIE_NAME)
    if not raw:
        return False
    try:
        value = _signer().unsign(raw, max_age=_seconds_until_midnight_utc() + 60)
    except (BadSignature, SignatureExpired):
        return False
    # value format: "<YYYY-MM-DD>:<code>" — only honor today's UTC date
    try:
        cookie_day, cookie_code = value.split(":", 1)
    except ValueError:
        return False
    today = _today_utc().isoformat()
    if cookie_day != today:
        return False
    try:
        live = SelectedCarsOTP.objects.get(valid_date=_today_utc())
    except SelectedCarsOTP.DoesNotExist:
        return False
    # Staff rotation invalidates outstanding cookies.
    return cookie_code == live.code


def _grant_cookie(response: HttpResponse, code: str) -> None:
    value = f"{_today_utc().isoformat()}:{code}"
    signed = _signer().sign(value)
    response.set_cookie(
        COOKIE_NAME,
        signed,
        max_age=_seconds_until_midnight_utc(),
        httponly=True,
        samesite="Lax",
        secure=False,  # nginx terminates TLS — leave to deploy to harden
    )


# ----------------------------------------------------------- Rate limit


def _is_rate_limited(ip: str | None) -> bool:
    if not ip:
        return False
    since = timezone.now() - timedelta(seconds=RATE_WINDOW_SECONDS)
    fails = SelectedCarsAccess.objects.filter(
        ip_address=ip, attempted_at__gte=since, success=False,
    ).count()
    return fails >= RATE_MAX_FAILURES


def _log_attempt(request, code_tried: str, success: bool) -> None:
    SelectedCarsAccess.objects.create(
        ip_address=client_ip(request),
        user_agent=user_agent(request),
        code_tried=(code_tried or "")[:12],
        success=success,
    )


# ----------------------------------------------------------- Translations


_T_SHIM = {
    "sel_page_title":      {"en": "Selected cars",
                            "ar": "السيارات المختارة"},
    "sel_gate_title":      {"en": "Enter today's access code",
                            "ar": "أدخل رمز الوصول اليومي"},
    "sel_gate_subtitle":   {"en": "This page is for invited buyers. Ask us for today's code.",
                            "ar": "هذه الصفحة مخصصة للمشترين المدعوين. اطلب منا رمز اليوم."},
    "sel_gate_label":      {"en": "Access code",
                            "ar": "رمز الوصول"},
    "sel_gate_submit":     {"en": "Continue",
                            "ar": "متابعة"},
    "sel_gate_bad":        {"en": "Invalid or expired code. Ask us for a fresh one.",
                            "ar": "رمز غير صحيح أو منتهي الصلاحية. اطلب رمزاً جديداً."},
    "sel_gate_locked":     {"en": "Too many attempts. Try again in a minute.",
                            "ar": "محاولات كثيرة. حاول مجدداً بعد دقيقة."},
    "sel_grid_title":      {"en": "Selected cars — handpicked for you",
                            "ar": "سيارات مختارة — منتقاة لك"},
    "sel_grid_sub":        {"en": "Tap any car for full details and current bid.",
                            "ar": "اضغط على أي سيارة لعرض التفاصيل الكاملة والمزايدة الحالية."},
    "sel_empty_h2":        {"en": "No cars selected yet",
                            "ar": "لا توجد سيارات مختارة بعد"},
    "sel_empty_body":      {"en": "Check back later — we're curating the next batch.",
                            "ar": "تحقق لاحقاً — نقوم بانتقاء الدفعة التالية."},
    "sel_view_btn":        {"en": "View details",
                            "ar": "عرض التفاصيل"},
    "sel_logout":          {"en": "Sign out",
                            "ar": "خروج"},
    "sel_buy_now":         {"en": "Buy now",
                            "ar": "اشترِ الآن"},
    "sel_current_bid":     {"en": "Current bid",
                            "ar": "المزايدة الحالية"},
}


def _t_sel(request, key: str) -> str:
    lang = get_lang(request)
    if key in _T_SHIM:
        return _T_SHIM[key].get(lang) or _T_SHIM[key]["en"]
    return _t(request, key) if request is not None else key


# ----------------------------------------------------------- Shared CSS


def _shared_css() -> str:
    return """
*,*::before,*::after{box-sizing:border-box}
body{margin:0;font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Arial,sans-serif;
  background:linear-gradient(180deg,#f5f7fb 0%,#eef2f7 60%);color:#0f172a;line-height:1.5}
.container{max-width:1280px;margin:0 auto;padding:24px}
.head{display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:16px;margin-bottom:24px}
h1{margin:0;font-size:24px;letter-spacing:-.02em}
.subtitle{color:#64748b;font-size:14px;margin-top:4px}
.btn{display:inline-flex;align-items:center;gap:6px;padding:10px 18px;background:#2563eb;color:#fff;border:0;border-radius:8px;
  font-size:14px;font-weight:600;cursor:pointer;text-decoration:none}
.btn:hover{background:#1e40af}
.btn--ghost{background:#fff;color:#2563eb;border:1px solid #e2e8f0;font-weight:500}
.btn--ghost:hover{background:#fff;border-color:#2563eb}
.btn--full{width:100%;justify-content:center}
.gate{max-width:420px;margin:80px auto;padding:32px;background:#fff;border:1px solid #e2e8f0;border-radius:14px;box-shadow:0 1px 3px rgba(15,23,42,.04)}
.gate h1{font-size:22px;margin-bottom:6px}
.gate p{color:#64748b;font-size:14px;margin:0 0 22px}
.gate label{display:block;font-size:12px;text-transform:uppercase;letter-spacing:.06em;color:#475569;font-weight:600;margin-bottom:6px}
.gate input{width:100%;padding:12px 14px;font-size:18px;border:1px solid #cbd5e1;border-radius:8px;
  letter-spacing:.4em;text-align:center;font-variant-numeric:tabular-nums}
.gate input:focus{outline:0;border-color:#2563eb;box-shadow:0 0 0 3px rgba(37,99,235,.15)}
.error{margin:14px 0 0;padding:10px 12px;background:#fee2e2;border:1px solid #fecaca;color:#991b1b;border-radius:8px;font-size:13px}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:18px}
.card{background:#fff;border:1px solid #e2e8f0;border-radius:12px;overflow:hidden;display:flex;flex-direction:column;
  transition:transform .15s,border-color .15s,box-shadow .15s}
.card:hover{transform:translateY(-2px);border-color:#cbd5e1;box-shadow:0 6px 18px rgba(15,23,42,.06)}
.card__media{width:100%;aspect-ratio:4/3;background:#f1f5f9;display:flex;align-items:center;justify-content:center;color:#94a3b8;font-size:12px}
.card__media img{width:100%;height:100%;object-fit:cover}
.card__body{padding:14px;display:flex;flex-direction:column;gap:6px;flex:1}
.card__title{font-size:16px;font-weight:700;letter-spacing:-.01em;color:#0f172a;
  display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
.card__meta{color:#64748b;font-size:13px}
.card__price{font-size:18px;font-weight:700;color:#059669;margin-top:auto}
.card__cta{margin-top:10px;padding:9px 12px;background:#0f172a;color:#fff;text-align:center;border-radius:8px;
  font-size:13px;font-weight:600;text-decoration:none}
.card__cta:hover{background:#1e293b}
.empty{padding:60px 30px;text-align:center;background:#fff;border:1px solid #e2e8f0;border-radius:12px}
.empty h2{font-size:20px;margin:0 0 8px}
.empty p{color:#64748b;margin:0}
.muted{color:#64748b;font-size:13px}
.tablewrap{background:#fff;border:1px solid #e2e8f0;border-radius:12px;overflow:hidden}
table{width:100%;border-collapse:collapse;font-size:14px}
th,td{text-align:left;padding:10px 14px;border-bottom:1px solid #f1f5f9}
th{background:#f8fafc;font-size:12px;text-transform:uppercase;letter-spacing:.06em;color:#475569;font-weight:600}
tr:last-child td{border-bottom:0}
code{background:#f1f5f9;padding:3px 8px;border-radius:4px;font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:13px}
.code-big{font-size:30px;font-weight:700;letter-spacing:.2em;color:#0f172a;font-family:ui-monospace,SFMono-Regular,Menlo,monospace}
.kpi{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:14px;margin-bottom:22px}
.kpi__cell{background:#fff;border:1px solid #e2e8f0;border-radius:10px;padding:14px 16px}
.kpi__label{font-size:11px;text-transform:uppercase;letter-spacing:.06em;color:#64748b;font-weight:600}
.kpi__val{font-size:22px;font-weight:700;margin-top:4px;color:#0f172a}
form.inline{display:inline-block}
[dir=rtl] .gate input{letter-spacing:.4em;text-align:center}
"""


# ----------------------------------------------------------- Card helpers


def _fmt_money(val) -> str:
    """Best-effort numeric format. The Car columns are mostly strings, so be
    liberal with the input. Returns '—' on empty/bad data."""
    if val is None or val == "":
        return "—"
    try:
        n = float(str(val).replace(",", "").replace("$", "").strip())
    except (TypeError, ValueError):
        return str(val)
    if n <= 0:
        return "—"
    return f"${int(n):,}" if n.is_integer() else f"${n:,.2f}"


def _car_year(c: Car) -> str:
    return str(getattr(c, "lcy", "") or getattr(c, "Year", "") or "").strip()


def _car_make(c: Car) -> str:
    return (getattr(c, "mkn", "") or getattr(c, "Make", "") or "").strip()


def _car_model(c: Car) -> str:
    return (getattr(c, "modelGroup", "") or getattr(c, "Model", "") or "").strip()


def _car_title(c: Car) -> str:
    title = (getattr(c, "ld", "") or "").strip()
    if title:
        return title
    parts = [_car_year(c), _car_make(c), _car_model(c)]
    return " ".join(p for p in parts if p) or "—"


def _car_image(c: Car) -> str:
    return getattr(c, "imageH1", "") or getattr(c, "imageL1", "") or ""


def _car_loc(c: Car) -> str:
    return getattr(c, "yn", "") or getattr(c, "BranchName", "") or ""


def _car_price(c: Car) -> tuple[str, str]:
    """Return (label, formatted_value). Prefer Buy Now over current bid."""
    bn = getattr(c, "bnp", None) or getattr(c, "buyNowAmount", None)
    if bn:
        return ("sel_buy_now", _fmt_money(bn))
    return ("sel_current_bid", _fmt_money(getattr(c, "currentBid", None)))


def _car_href(c: Car) -> str:
    """Link to the existing public SEO car-detail page (`car_seo_view`),
    which is registered in `carshisto/urls.py` as `/car/<vin>/<slug>/`.
    The `auction` prefix belongs to the legacy `/root/<auction>-<vin>/<slug>/`
    pattern in `cars.urls`, which is NOT what we want from the public grid.
    """
    vin = (getattr(c, "vin", "") or "").strip()
    slug = (getattr(c, "slug", "") or "").strip()
    if vin and slug:
        return f"/car/{vin}/{slug}/"
    if vin:
        return f"/car/{vin}/"
    return "#"


def _render_card(request, c: Car) -> str:
    img = _car_image(c)
    media = (
        f'<div class="card__media"><img src="{escape(img)}" alt="" loading="lazy"></div>'
        if img else
        '<div class="card__media">No photo</div>'
    )
    price_key, price_val = _car_price(c)
    return (
        f'<a class="card" href="{escape(_car_href(c))}">'
        f'{media}'
        f'<div class="card__body">'
        f'<div class="card__title">{escape(_car_title(c))}</div>'
        f'<div class="card__meta">{escape(_car_loc(c) or "—")}</div>'
        f'<div class="card__price">{escape(_t_sel(request, price_key))}: {price_val}</div>'
        f'<span class="card__cta">{escape(_t_sel(request, "sel_view_btn"))} ›</span>'
        f'</div>'
        f'</a>'
    )


# ----------------------------------------------------------- Page shells


def _wrap_page(request, body: str, title: str) -> str:
    return (
        f'<!doctype html>'
        f'<html lang="{html_lang(request)}" dir="{html_dir(request)}">'
        f'<head>'
        f'<meta charset="utf-8">'
        f'<title>{escape(title)}</title>'
        f'<meta name="robots" content="noindex,nofollow">'
        f'<meta name="viewport" content="width=device-width,initial-scale=1">'
        f'<style>{_shared_css()}</style>'
        f'</head>'
        f'<body><div class="container">{body}</div></body>'
        f'</html>'
    )


def _render_gate(request, *, error: str | None = None) -> HttpResponse:
    err_html = f'<div class="error">{escape(error)}</div>' if error else ""
    body = f"""
<form method="post" action="/selected/login/" class="gate" autocomplete="off">
  <input type="hidden" name="csrfmiddlewaretoken" value="{request.META.get('CSRF_COOKIE','')}">
  <h1>{escape(_t_sel(request, "sel_gate_title"))}</h1>
  <p>{escape(_t_sel(request, "sel_gate_subtitle"))}</p>
  <label for="code">{escape(_t_sel(request, "sel_gate_label"))}</label>
  <input id="code" name="code" type="text" inputmode="numeric" pattern="[0-9]*"
         maxlength="{OTP_LENGTH}" minlength="{OTP_LENGTH}" autofocus required>
  {err_html}
  <button type="submit" class="btn btn--full" style="margin-top:14px">
    {escape(_t_sel(request, "sel_gate_submit"))}
  </button>
</form>
"""
    title = _t_sel(request, "sel_page_title")
    return HttpResponse(_wrap_page(request, body, title))


# ----------------------------------------------------------- Public views


@require_http_methods(["GET"])
def selected_grid(request):
    if not _is_authorized(request):
        # Make sure the CSRF cookie is set so the form POST works.
        from django.middleware.csrf import get_token
        get_token(request)
        return _render_gate(request)

    qs = Car.objects.filter(is_featured=True).order_by("-updated_at")[:GRID_PAGE_SIZE]
    cars = list(qs)

    if not cars:
        body = f"""
<div class="head">
  <div>
    <h1>{escape(_t_sel(request, "sel_grid_title"))}</h1>
    <div class="subtitle">{escape(_t_sel(request, "sel_grid_sub"))}</div>
  </div>
  <form method="post" action="/selected/logout/" class="inline">
    <input type="hidden" name="csrfmiddlewaretoken" value="{request.META.get('CSRF_COOKIE','')}">
    <button type="submit" class="btn btn--ghost">{escape(_t_sel(request, "sel_logout"))}</button>
  </form>
</div>
<div class="empty">
  <h2>{escape(_t_sel(request, "sel_empty_h2"))}</h2>
  <p>{escape(_t_sel(request, "sel_empty_body"))}</p>
</div>
"""
    else:
        cards = "\n".join(_render_card(request, c) for c in cars)
        body = f"""
<div class="head">
  <div>
    <h1>{escape(_t_sel(request, "sel_grid_title"))}</h1>
    <div class="subtitle">{escape(_t_sel(request, "sel_grid_sub"))} · {len(cars)}</div>
  </div>
  <form method="post" action="/selected/logout/" class="inline">
    <input type="hidden" name="csrfmiddlewaretoken" value="{request.META.get('CSRF_COOKIE','')}">
    <button type="submit" class="btn btn--ghost">{escape(_t_sel(request, "sel_logout"))}</button>
  </form>
</div>
<div class="grid">
{cards}
</div>
"""
    title = _t_sel(request, "sel_page_title")
    return HttpResponse(_wrap_page(request, body, title))


@require_POST
@csrf_protect
def selected_login(request):
    ip = client_ip(request)

    if _is_rate_limited(ip):
        _log_attempt(request, "", success=False)
        return _render_gate(request, error=_t_sel(request, "sel_gate_locked"))

    submitted = (request.POST.get("code") or "").strip()
    expected = _get_or_create_otp_for(_today_utc()).code

    if not submitted or submitted != expected:
        _log_attempt(request, submitted, success=False)
        return _render_gate(request, error=_t_sel(request, "sel_gate_bad"))

    _log_attempt(request, submitted, success=True)
    resp = HttpResponseRedirect("/selected/")
    _grant_cookie(resp, expected)
    return resp


@require_POST
@csrf_protect
def selected_logout(request):
    resp = HttpResponseRedirect("/selected/")
    resp.delete_cookie(COOKIE_NAME)
    return resp


# ----------------------------------------------------------- Staff dashboard


def _staff_recent_log(limit: int = 50):
    return list(SelectedCarsAccess.objects.all()[:limit])


@staff_member_required
@require_http_methods(["GET"])
def selected_dashboard(request):
    today_otp = _get_or_create_otp_for(_today_utc())
    tomorrow_otp = _get_or_create_otp_for(_tomorrow_utc())
    featured_count = Car.objects.filter(is_featured=True).count()
    today_attempts = SelectedCarsAccess.objects.filter(
        attempted_at__gte=timezone.now() - timedelta(hours=24),
    )
    today_success = today_attempts.filter(success=True).count()
    today_failed = today_attempts.filter(success=False).count()
    recent = _staff_recent_log()

    _OK_BADGE = '<span style="color:#059669;font-weight:600">OK</span>'
    _FAIL_BADGE = '<span style="color:#b91c1c;font-weight:600">FAIL</span>'

    def _render_attempt_row(a):
        status = _OK_BADGE if a.success else _FAIL_BADGE
        return (
            f"<tr>"
            f"<td class='muted'>{escape(a.attempted_at.strftime('%Y-%m-%d %H:%M:%S'))}</td>"
            f"<td><code>{escape(a.ip_address or '—')}</code></td>"
            f"<td>{status}</td>"
            f"<td><code>{escape(a.code_tried or '')}</code></td>"
            f"<td class='muted' style='max-width:340px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap'>{escape(a.user_agent or '')}</td>"
            f"</tr>"
        )

    rows = "\n".join(_render_attempt_row(a) for a in recent) or '<tr><td colspan="5" style="text-align:center;padding:40px;color:#64748b">No attempts yet.</td></tr>'

    csrf = request.META.get("CSRF_COOKIE", "")
    from django.middleware.csrf import get_token
    get_token(request)

    body = f"""
<div class="head">
  <div>
    <h1>Selected cars — OTP control</h1>
    <div class="subtitle">Public page: <a href="/selected/" target="_blank" rel="noopener">/selected/</a> · Curate cars: mark <em>Featured</em> on each car detail page</div>
  </div>
</div>

<div class="kpi">
  <div class="kpi__cell"><div class="kpi__label">Today's code (UTC {escape(today_otp.valid_date.isoformat())})</div><div class="code-big">{escape(today_otp.code)}</div></div>
  <div class="kpi__cell"><div class="kpi__label">Tomorrow's code (preview)</div><div class="code-big" style="color:#64748b">{escape(tomorrow_otp.code)}</div></div>
  <div class="kpi__cell"><div class="kpi__label">Featured cars</div><div class="kpi__val">{featured_count:,}</div></div>
  <div class="kpi__cell"><div class="kpi__label">Last 24h attempts</div><div class="kpi__val">{today_success:,} <span class="muted" style="font-size:14px">ok</span> · {today_failed:,} <span class="muted" style="font-size:14px">fail</span></div></div>
</div>

<form method="post" action="/root/selected/rotate/" style="margin-bottom:22px">
  <input type="hidden" name="csrfmiddlewaretoken" value="{request.META.get('CSRF_COOKIE','')}">
  <button type="submit" class="btn">Rotate today's code now</button>
  <span class="muted" style="margin-left:10px">Issues a new code immediately. Outstanding cookies are invalidated.</span>
</form>

<div class="tablewrap">
  <table>
    <thead><tr><th>When</th><th>IP</th><th>Result</th><th>Code tried</th><th>User agent</th></tr></thead>
    <tbody>
      {rows}
    </tbody>
  </table>
</div>
"""
    return HttpResponse(_wrap_page(request, body, "Selected cars — OTP control"))


@staff_member_required
@require_POST
@csrf_protect
def selected_dashboard_rotate(request):
    _rotate_otp_for(_today_utc(), created_by=request.user)
    return HttpResponseRedirect("/root/selected/")


# -----------------------------------------------------------------------
# Inline staff toggle: flip Car.is_featured from the public car detail page.
# Used by the floating staff widget injected by cars.seo_views.car_seo_view.
# -----------------------------------------------------------------------


@staff_member_required
@require_POST
@csrf_protect
def toggle_featured(request, vin):
    """Flip Car.is_featured for the given VIN. Staff-only.

    Uses Car.objects.filter(...).update(...) on purpose so we DO NOT
    re-trigger the heavy Car.save() (which scrapes auctions, downloads
    images, etc.). Falls back to '/' if `next` is missing or unsafe.
    """
    from django.utils.http import url_has_allowed_host_and_scheme

    car = Car.objects.only("id", "is_featured", "vin").filter(vin=vin).first()
    if car is None:
        return HttpResponse(
            f"Car with VIN {escape(vin)} not found.", status=404
        )

    new_value = not bool(car.is_featured)
    Car.objects.filter(pk=car.pk).update(is_featured=new_value)

    next_url = (request.POST.get("next") or "").strip() or "/"
    if not url_has_allowed_host_and_scheme(
        next_url,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        next_url = "/"
    return HttpResponseRedirect(next_url)
