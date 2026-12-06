"""
Phase 7A views: minimal login + logout + dashboard skeleton.
Later phases add: ledger, cars list, car detail, profile, password reset.
"""
import logging
from decimal import Decimal
from functools import wraps
from html import escape

from django.contrib.auth import authenticate, login as auth_login, logout as auth_logout
from django.core.exceptions import PermissionDenied, SuspiciousOperation
from django.http import Http404
from django.contrib.auth.decorators import login_required
from django.db.models import Sum
from django.http import HttpResponse, HttpResponseRedirect
from django.middleware.csrf import get_token
from django.shortcuts import redirect
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from accounts.models import ClientCar, LedgerEntry, LoginAttempt

logger = logging.getLogger(__name__)


def _client_ip(request):
    """Same logic as cars.views._client_ip — Cloudflare-aware."""
    for header in ("HTTP_CF_CONNECTING_IP", "HTTP_X_FORWARDED_FOR", "REMOTE_ADDR"):
        v = (request.META.get(header) or "").strip()
        if v:
            return v.split(",")[0].strip()
    return None


def _safe_redirect(request, fallback="/account/"):
    """Redirect to ?next= if it's safe, else fallback."""
    nxt = request.POST.get("next") or request.GET.get("next") or ""
    if nxt and url_has_allowed_host_and_scheme(
        nxt, allowed_hosts={request.get_host()}, require_https=request.is_secure(),
    ):
        return HttpResponseRedirect(nxt)
    return redirect(fallback)


def _safe(handler):
    """Wrap a view in try/except so unhandled errors render a friendly 500."""
    @wraps(handler)
    def inner(request, *args, **kwargs):
        try:
            return handler(request, *args, **kwargs)
        except (Http404, PermissionDenied, SuspiciousOperation):
            raise
        except Exception:
            logger.exception("accounts view error: %s", handler.__name__)
            return HttpResponse(
                _error_html("Something went wrong. Please try again or contact support."),
                content_type="text/html; charset=utf-8",
                status=500,
            )
    return inner


# ---------------------------------------------------------------------- CSS

def _shared_css() -> str:
    return """
*,*::before,*::after{box-sizing:border-box}
body{margin:0;font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Arial,sans-serif;
  background:linear-gradient(180deg,#f5f7fb 0%,#eef2f7 60%);color:#0f172a;line-height:1.5;min-height:100vh}
.container{max-width:960px;margin:0 auto;padding:24px}
.head{display:flex;align-items:center;justify-content:space-between;gap:16px;margin-bottom:24px;flex-wrap:wrap}
h1{margin:0;font-size:24px;letter-spacing:-.02em}
h2{font-size:13px;margin:24px 0 10px;color:#475569;text-transform:uppercase;letter-spacing:.06em}
.btn{display:inline-flex;align-items:center;gap:6px;padding:9px 14px;background:#2563eb;color:#fff;border:0;border-radius:8px;
  font-size:14px;font-weight:500;cursor:pointer;text-decoration:none}
.btn:hover{background:#1e40af}
.btn--ghost{background:#fff;color:#2563eb;border:1px solid #e2e8f0}
.btn--ghost:hover{background:#fff;border-color:#2563eb}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:16px;margin-bottom:24px}
.card{background:#fff;border:1px solid #e2e8f0;border-radius:12px;padding:18px}
.card__num{font-size:24px;font-weight:700;color:#0f172a;letter-spacing:-.02em}
.card__label{font-size:12px;color:#64748b;text-transform:uppercase;letter-spacing:.06em;margin-top:4px}
ul.cars{padding:0;list-style:none;margin:0}
ul.cars li{padding:14px;background:#fff;border:1px solid #e2e8f0;border-radius:8px;margin-bottom:8px;display:flex;
  justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap}
code{background:#f1f5f9;padding:2px 6px;border-radius:4px;font-size:12px;font-family:ui-monospace,SFMono-Regular,Menlo,monospace}
.muted{color:#64748b;font-size:13px}
.lf{max-width:380px;margin:60px auto;background:#fff;border:1px solid #e2e8f0;border-radius:12px;padding:28px;
  box-shadow:0 4px 16px rgba(15,23,42,.04)}
.lf h1{font-size:20px;margin-bottom:6px}
.lf .sub{color:#64748b;font-size:13px;margin-bottom:18px}
.lf label{display:block;font-size:12px;color:#475569;font-weight:600;margin-bottom:4px;
  text-transform:uppercase;letter-spacing:.04em}
.lf input{width:100%;padding:10px 12px;border:1px solid #e2e8f0;border-radius:6px;font-size:14px;margin-bottom:14px}
.lf input:focus{outline:none;border-color:#2563eb;box-shadow:0 0 0 3px rgba(37,99,235,.1)}
.lf button{width:100%;padding:11px 14px;background:#2563eb;color:#fff;border:0;border-radius:6px;font-size:15px;
  font-weight:500;cursor:pointer}
.lf button:hover{background:#1e40af}
.err{padding:10px 12px;background:#fee2e2;color:#991b1b;border-radius:6px;font-size:13px;margin-bottom:14px;border:1px solid #fecaca}
.empty{text-align:center;padding:40px 24px;background:#fff;border:1px dashed #cbd5e1;border-radius:8px;color:#64748b;font-size:14px}

/* --- Phase 7F2: auth-card layout (login + password-reset pages) --- */
main.auth{min-height:100vh;display:flex;align-items:center;justify-content:center;padding:24px}
.auth-card{width:100%;max-width:420px;background:#fff;border:1px solid #e2e8f0;border-radius:12px;
  padding:32px 28px;box-shadow:0 4px 16px rgba(15,23,42,.04)}
.auth-card h1{font-size:22px;margin:0 0 6px;letter-spacing:-.01em}
.auth-card .muted{color:#64748b;font-size:13px;margin:0 0 18px}
.auth-card form label{display:block;font-size:12px;color:#475569;font-weight:600;
  margin:14px 0 4px;text-transform:uppercase;letter-spacing:.04em}
.auth-card form input{width:100%;padding:10px 12px;border:1px solid #e2e8f0;border-radius:6px;
  font-size:14px;display:block}
.auth-card form input:focus{outline:none;border-color:#2563eb;box-shadow:0 0 0 3px rgba(37,99,235,.1)}
.btn--full{width:100%;justify-content:center;padding:11px 14px;font-size:15px;border-radius:6px}
.auth-card .err{padding:10px 12px;background:#fee2e2;color:#991b1b;border-radius:6px;
  font-size:13px;margin:0 0 14px;border:1px solid #fecaca}
@media (max-width:480px){.auth-card{padding:24px 18px;border-radius:10px}}
"""


def _error_html(msg: str) -> str:
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Error</title>
<meta name="robots" content="noindex,nofollow"><style>{_shared_css()}</style></head>
<body><div class="container"><div class="empty">{escape(msg)}</div></div></body></html>"""


# ---------------------------------------------------------------------- LOGIN

@require_http_methods(["GET", "POST"])
@never_cache
def login_view(request):
    if request.user.is_authenticated:
        return _safe_redirect(request, fallback="/account/")

    error = None
    username = ""
    next_url = request.GET.get("next", "") or request.POST.get("next", "")

    if request.method == "POST":
        username = (request.POST.get("username") or "").strip()
        password = request.POST.get("password") or ""
        ip = _client_ip(request)
        ua = (request.META.get("HTTP_USER_AGENT", "") or "")[:400]

        # Basic rate limit: 5 failures from same IP in 15 min -> block
        try:
            recent_fails = LoginAttempt.objects.filter(
                ip=ip,
                success=False,
                attempted_at__gte=timezone.now() - timezone.timedelta(minutes=15),
            ).count()
        except Exception:
            recent_fails = 0
        if recent_fails >= 5:
            error = "Too many failed attempts. Try again in 15 minutes."
            try:
                LoginAttempt.objects.create(
                    username=username, ip=ip, success=False, user_agent=ua,
                )
            except Exception:
                pass
        else:
            user = authenticate(request, username=username, password=password)
            try:
                LoginAttempt.objects.create(
                    username=username, ip=ip, success=bool(user), user_agent=ua,
                )
            except Exception:
                logger.exception("LoginAttempt write failed")
            if user is not None:
                if not user.is_active:
                    error = "This account is disabled. Contact support."
                else:
                    auth_login(request, user)
                    return _safe_redirect(request, fallback="/account/")
            else:
                error = "Invalid username or password."

    csrf_token = get_token(request)
    err_html = f'<div class="err">{escape(error)}</div>' if error else ""
    next_input = (
        f'<input type="hidden" name="next" value="{escape(next_url)}">' if next_url else ""
    )

    html = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<title>Sign in — al-bayan.ly</title>
<meta name="robots" content="noindex,nofollow">
<meta name="viewport" content="width=device-width,initial-scale=1">
<style>{_shared_css()}</style></head>
<body><div class="container">
<div data-lang-switcher="login" style="max-width:380px;margin:60px auto 12px;text-align:center;font-size:13px;color:#6b7280"><a href="?lang=en" style="margin:0 8px;text-decoration:none;color:#3b82f6">EN</a>·<a href="?lang=ar" style="margin:0 8px;text-decoration:none;color:#3b82f6">عربي</a></div>
<form class="lf" method="post" action="/account/login/">
<input type="hidden" name="csrfmiddlewaretoken" value="{csrf_token}">
{next_input}
<h1>Sign in</h1>
<div class="sub">Client portal · al-bayan.ly</div>
{err_html}
<label for="u">Username</label>
<input id="u" name="username" autocomplete="username" autofocus required value="{escape(username)}">
<label for="p">Password</label>
<input id="p" name="password" type="password" autocomplete="current-password" required>
<button type="submit">{_t(request, 'login_button')}</button>
<div style="margin-top:14px;text-align:center;font-size:13px"><a href="/account/password-reset/" style="color:#3b82f6;text-decoration:none">{_t(request, 'login_forgot')}</a></div>
<div class="muted" style="text-align:center;margin-top:14px;font-size:12px">
{_t(request, 'login_help')}
</div>
</form>
</div></body></html>"""
    return HttpResponse(html, content_type="text/html; charset=utf-8")


login_view = _safe(login_view)


# --------------------------------------------------------------------- LOGOUT

@require_http_methods(["GET", "POST"])
@never_cache
def logout_view(request):
    auth_logout(request)
    return redirect("/account/login/")


# ------------------------------------------------------------------ DASHBOARD

@login_required(login_url="/account/login/")
@never_cache
def dashboard_view(request):
    user = request.user

    balance = (
        LedgerEntry.objects
        .filter(client=user, is_void=False)
        .aggregate(s=Sum("amount"))["s"]
        or Decimal("0")
    )

    car_links = (
        ClientCar.objects.filter(client=user)
        .select_related("car")
        .order_by("-assigned_at")
    )
    total_cars = car_links.count()

    cars_html_parts = []
    for cl in car_links[:25]:
        c = cl.car
        if not c:
            continue
        year = getattr(c, "lcy", None) or getattr(c, "Year", None) or ""
        make = getattr(c, "mkn", None) or getattr(c, "Make", None) or ""
        modelg = getattr(c, "modelGroup", None) or getattr(c, "Model", None) or ""
        title_parts = " ".join(str(x).strip() for x in (year, make, modelg) if x)
        title = (getattr(c, "ld", None) or title_parts or "—").strip()
        slug = getattr(c, "slug", None) or "-"
        href = (
            f"/account/cars/{c.pk}/"  # detail page comes in Phase 7C
        )
        cars_html_parts.append(
            f'<li>'
            f'<div><strong>{escape(title)}</strong> <code>{escape(c.vin or "")}</code></div>'
            f'<a class="btn btn--ghost" href="{href}">{_t(request, "dash_open")} ›</a>'
            f'</li>'
        )

    cars_block = (
        '<ul class="cars">' + "".join(cars_html_parts) + "</ul>"
        if cars_html_parts else
        '<div class="empty">' + _t(request, "dash_empty") + '</div>'
    )

    csrf_token = get_token(request)
    display_name = (user.first_name or user.username).strip() or user.username

    html = f"""<!doctype html>
<html lang="{_html_lang(request)}" dir="{_html_dir(request)}"><head><meta charset="utf-8">
<title>{_t(request, "dash_title")} — al-bayan.ly</title>
<meta name="robots" content="noindex,nofollow">
<meta name="viewport" content="width=device-width,initial-scale=1">
<style>{_shared_css()}</style></head>
<body dir="{_html_dir(request)}"><div class="container">
<div class="head">
<div>
<h1>{_t(request, "dash_hello")} {escape(display_name)}</h1>
<div class="muted">{_t(request, "client_portal")} · al-bayan.ly</div>
</div>
<form method="post" action="/account/logout/" style="margin:0">
<input type="hidden" name="csrfmiddlewaretoken" value="{csrf_token}">
<button type="submit" class="btn btn--ghost">{_t(request, "nav_signout")}</button>
</form>
</div>
<div class="cards">
<div class="card"><div class="card__num">${balance:,.2f}</div><div class="card__label">{_t(request, "dash_balance")}</div></div>
<div class="card"><div class="card__num">{total_cars}</div><div class="card__label">{_t(request, "dash_cars_card")}</div></div>
</div>
<h2>{_t(request, "dash_your_cars")} · <a href="/account/cars/" style="font-size:14px;font-weight:normal;color:#2563eb">{_t(request, "dash_view_all")} ›</a></h2>
{cars_block}

</div></body></html>"""
    return HttpResponse(html, content_type="text/html; charset=utf-8")


dashboard_view = _safe(dashboard_view)


# ============================================================ PASSWORD RESET (client-facing)

import secrets as _pr_secrets
from datetime import timedelta as _pr_timedelta
from django.utils import timezone as _pr_tz
from django.contrib.auth import get_user_model as _pr_get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as _PRValidationError
from accounts.models import PasswordResetToken
from accounts.i18n import t as _t, get_lang as _get_lang, html_dir as _html_dir, html_lang as _html_lang


def _password_reset_layout(title: str, body: str, request, flash: str = "") -> str:
    css = _shared_css()
    flash_html = flash or ""
    return f"""<!doctype html>
<html lang="{_html_lang(request)}" dir="{_html_dir(request)}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(title)} · al-bayan.ly</title>
<style>{css}</style>
</head>
<body>
<main class="auth">
<div class="auth-card">
<h1 style="margin:0 0 8px">{escape(title)}</h1>
{flash_html}
{body}
<div style="margin-top:20px;text-align:center;font-size:13px">
<a href="/account/login/" class="muted">‹ {_t(request, "pr_back_to_signin")}</a>
</div>
</div>
</main>
</body>
</html>"""


@never_cache
@require_http_methods(["GET", "POST"])
@_safe
def password_reset_request_view(request):
    if request.user.is_authenticated:
        return redirect("/account/")

    flash = ""
    if request.method == "POST":
        email = (request.POST.get("email") or "").strip().lower()
        if not email:
            flash = f'<div class="flash flash--err">{_t(request, "pr_email_required")}</div>'
        else:
            User = _pr_get_user_model()
            user = User.objects.filter(email__iexact=email, is_active=True, is_staff=False).first()
            if user:
                # invalidate previous unused tokens for this user
                PasswordResetToken.objects.filter(
                    user=user, used_at__isnull=True
                ).update(used_at=_pr_tz.now())
                _tok_kwargs = {
                    "user": user,
                    "token": _pr_secrets.token_urlsafe(48),
                    "expires_at": _pr_tz.now() + _pr_timedelta(hours=24),
                }
                # Add optional fields if model has them (across schema variants)
                _tok_field_names = {f.name for f in PasswordResetToken._meta.get_fields()}
                if "issued_by" in _tok_field_names:
                    _tok_kwargs["issued_by"] = None
                if "created_by" in _tok_field_names:
                    _tok_kwargs["created_by"] = None
                if "via" in _tok_field_names:
                    _tok_kwargs["via"] = "self_serve"
                # delivery field has default="email" — let it kick in.
                # (Model uses CHOICES so the staff path passes "staff"; for
                # self-serve we just use the default.)
                tok = PasswordResetToken.objects.create(**_tok_kwargs)
                _ip = (request.META.get("HTTP_X_FORWARDED_FOR", "").split(",")[0].strip()
                       or request.META.get("REMOTE_ADDR", "?"))
                logger.info(
                    "password_reset_self_serve user=%s token_pk=%d ip=%s",
                    user.username, tok.pk, _ip,
                )
                # No email infrastructure yet (Phase 7G); staff sees the link in admin
                # via /root/clients/<pk>/. Token is shown in flash for now in non-prod.
            # Always say the same thing — no user enumeration.
            return HttpResponse(
                _password_reset_layout(
                    _t(request, "pr_check_title"),
                    f'<p>{_t(request, "pr_check_body")}</p>'
                    f'<p class="muted" style="font-size:13px;margin-top:14px">'
                    f'{_t(request, "pr_check_contact")} '
                    f'<a href="mailto:info@al-bayan.ly">info@al-bayan.ly</a>.</p>',
                    request,
                ),
                content_type="text/html; charset=utf-8",
            )

    csrf = get_token(request)
    body = f"""
<p class="muted">{_t(request, "pr_intro")}</p>
<form method="post" novalidate>
<input type="hidden" name="csrfmiddlewaretoken" value="{csrf}">
<label>{_t(request, "pr_email_label")}</label>
<input type="email" name="email" autofocus required autocomplete="email" placeholder="you@example.com">
<button type="submit" class="btn btn--full" style="margin-top:14px">{_t(request, "pr_send_button")}</button>
</form>
"""
    return HttpResponse(
        _password_reset_layout(_t(request, "pr_title"), body, request, flash),
        content_type="text/html; charset=utf-8",
    )


@never_cache
@require_http_methods(["GET", "POST"])
@_safe
def password_reset_confirm_view(request, token: str):
    if request.user.is_authenticated:
        return redirect("/account/")

    tok = PasswordResetToken.objects.filter(token=token).select_related("user").first()
    now = _pr_tz.now()

    invalid_reason = None
    if not tok:
        invalid_reason = _t(request, "pr_link_invalid")
    elif tok.used_at is not None:
        invalid_reason = _t(request, "pr_link_used")
    elif tok.expires_at < now:
        invalid_reason = _t(request, "pr_link_expired")

    if invalid_reason:
        body = f"""
<div class="flash flash--err">{escape(invalid_reason)}</div>
<p style="margin-top:14px">
<a href="/account/password-reset/" class="btn btn--full">{_t(request, "pr_request_new")}</a>
</p>
"""
        return HttpResponse(
            _password_reset_layout(_t(request, "pr_invalid_link"), body, request),
            content_type="text/html; charset=utf-8",
        )

    flash = ""
    if request.method == "POST":
        pw1 = request.POST.get("password") or ""
        pw2 = request.POST.get("password2") or ""
        if pw1 != pw2:
            flash = f'<div class="flash flash--err">{_t(request, "pr_password_mismatch")}</div>'
        elif len(pw1) < 10:
            flash = f'<div class="flash flash--err">{_t(request, "pr_password_too_short")}</div>'
        elif pw1.isdigit():
            flash = f'<div class="flash flash--err">{_t(request, "pr_password_all_digits")}</div>'
        else:
            try:
                validate_password(pw1, user=tok.user)
            except _PRValidationError as e:
                flash = f'<div class="flash flash--err">{escape("; ".join(e.messages))}</div>'
            else:
                tok.user.set_password(pw1)
                tok.user.save(update_fields=["password"])
                tok.used_at = now
                tok.save(update_fields=["used_at"])
                _ip = (request.META.get("HTTP_X_FORWARDED_FOR", "").split(",")[0].strip()
                       or request.META.get("REMOTE_ADDR", "?"))
                logger.info(
                    "password_reset_completed user=%s token_pk=%d ip=%s",
                    tok.user.username, tok.pk, _ip,
                )
                request.session["flash"] = _t(request, "pr_success_flash")
                return redirect("/account/login/")

    csrf = get_token(request)
    body = f"""
<p class="muted">{_t(request, "pr_setting_for")} <strong>{escape(tok.user.username)}</strong>.</p>
<form method="post" novalidate>
<input type="hidden" name="csrfmiddlewaretoken" value="{csrf}">
<label>{_t(request, "pr_new_password")}</label>
<input type="password" name="password" autofocus required minlength="10" autocomplete="new-password">
<label style="margin-top:10px">{_t(request, "pr_confirm_password")}</label>
<input type="password" name="password2" required minlength="10" autocomplete="new-password">
<p class="muted" style="font-size:12px;margin-top:8px">{_t(request, "pr_help")}</p>
<button type="submit" class="btn btn--full" style="margin-top:14px">{_t(request, "pr_set_button")}</button>
</form>
"""
    return HttpResponse(
        _password_reset_layout(_t(request, "pr_set_title"), body, request, flash),
        content_type="text/html; charset=utf-8",
    )
