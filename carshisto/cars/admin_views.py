"""
Staff-only insights dashboard.

URLs:
  /root/insights/                 — top viewed cars over a window
  /root/insights/car/<vin>/       — recent visits drill-down for a single car

Query params:
  ?window=24h|7d|30d|all   default 7d
  ?bots=hide|show|only     default hide
  ?ref=<host>|NONE         default all referrers
  ?page=N                  default 1
"""
from datetime import timedelta
from html import escape
from urllib.parse import quote

from django.contrib.admin.views.decorators import staff_member_required
from django.db.models import Avg, Count, Max, Min
from django.http import HttpResponse, Http404
from django.utils import timezone

from cars.models import BidCalculatorEvent, Car, CarView

WINDOWS = {
    "1h": timedelta(hours=1),
    "12h": timedelta(hours=12),
    "24h": timedelta(hours=24),
    "7d": timedelta(days=7),
    "30d": timedelta(days=30),
    "all": None,
}
BOT_MODES = {"hide", "show", "only"}
PAGE_SIZE = 50


def _window_label(key: str) -> str:
    return {
        "1h": "Last hour",
        "12h": "Last 12 hours",
        "24h": "Last 24 hours",
        "7d": "Last 7 days",
        "30d": "Last 30 days",
        "all": "All time",
    }.get(key, key)


def _fmt_dt(dt) -> str:
    if not dt:
        return "—"
    delta = timezone.now() - dt
    s = int(delta.total_seconds())
    if s < 60: return f"{s}s ago"
    if s < 3600: return f"{s // 60}m ago"
    if s < 86400: return f"{s // 3600}h ago"
    if s < 86400 * 30: return f"{s // 86400}d ago"
    return dt.strftime("%Y-%m-%d")


def _apply_bot_filter(qs, bots_mode):
    if bots_mode == "hide":
        return qs.filter(is_bot=False)
    if bots_mode == "only":
        return qs.filter(is_bot=True)
    return qs  # show all


def _country_flag(cc):
    if not cc or len(cc) != 2 or not cc.isalpha():
        return ""
    cc = cc.upper()
    return chr(0x1F1E6 + ord(cc[0]) - ord("A")) + chr(0x1F1E6 + ord(cc[1]) - ord("A"))


def _apply_country_filter(qs, country):
    if not country:
        return qs
    if country == "NONE":
        return qs.filter(country_code__isnull=True)
    return qs.filter(country_code=country)


def _apply_ref_filter(qs, ref):
    if not ref:
        return qs
    if ref == "NONE":
        return qs.filter(referrer_host__isnull=True)
    return qs.filter(referrer_host=ref)


def _ref_label(host) -> str:
    """Direct traffic sends no Referer at all; anything else is a real source."""
    return host or "direct / none"


def _referrer_cell(raw) -> str:
    """Referrer as a link only for http(s), so a stored javascript:/data: URL
    from a forged header can never become a clickable payload."""
    raw = (raw or "").strip()
    if not raw:
        return '<span class="muted">direct / none</span>'
    text = escape(raw)
    if raw.lower().startswith(("http://", "https://")):
        return f'<a href="{text}" target="_blank" rel="noreferrer noopener">{text}</a>'
    return text


def _qs(window_key, bots_mode, country, ref, page=None) -> str:
    parts = [
        f"window={quote(window_key)}",
        f"bots={quote(bots_mode)}",
        f"country={quote(country)}",
        f"ref={quote(ref)}",
    ]
    if page is not None:
        parts.append(f"page={page}")
    return "?" + "&amp;".join(parts)


def _parse_params(request):
    window_key = request.GET.get("window", "7d")
    if window_key not in WINDOWS:
        window_key = "7d"
    bots_mode = request.GET.get("bots", "hide")
    if bots_mode not in BOT_MODES:
        bots_mode = "hide"
    country = (request.GET.get("country", "") or "").upper().strip()[:4]
    if country and country != "NONE" and not (len(country) == 2 and country.isalpha()):
        country = ""
    ref = (request.GET.get("ref", "") or "").strip()[:255]
    try:
        page = max(1, int(request.GET.get("page", "1")))
    except ValueError:
        page = 1
    return window_key, bots_mode, country, ref, page


@staff_member_required
def bid_calculator_insights(request):
    window_key = request.GET.get("window", "7d")
    if window_key not in WINDOWS:
        window_key = "7d"
    delta = WINDOWS[window_key]
    qs = BidCalculatorEvent.objects.filter(is_bot=False)
    if delta is not None:
        qs = qs.filter(occurred_at__gte=timezone.now() - delta)

    total_events = qs.count()
    unique_sessions = qs.exclude(session_key__isnull=True).values("session_key").distinct().count()
    active_cars = qs.values("car_id").distinct().count()
    summary = qs.aggregate(
        average_bid=Avg("bid_amount"),
        lowest_bid=Min("bid_amount"),
        highest_bid=Max("bid_amount"),
    )
    car_rows = list(
        qs.values("car_id")
        .annotate(
            events=Count("id"),
            sessions=Count("session_key", distinct=True),
            average_bid=Avg("bid_amount"),
            lowest_bid=Min("bid_amount"),
            highest_bid=Max("bid_amount"),
            last_activity=Max("occurred_at"),
        )
        .order_by("-events")[:50]
    )
    provider_rows = list(
        qs.values("auction")
        .annotate(events=Count("id"), average_bid=Avg("bid_amount"))
        .order_by("-events")
    )
    cars_by_id = {
        car.id: car
        for car in Car.objects.filter(id__in=[row["car_id"] for row in car_rows])
    }

    def money(value):
        return f"${value:,.0f}" if value is not None else "—"

    rows = []
    for row in car_rows:
        car = cars_by_id.get(row["car_id"])
        if not car:
            continue
        title = " ".join(
            str(value).strip()
            for value in (
                getattr(car, "lcy", None) or getattr(car, "Year", None),
                getattr(car, "mkn", None) or getattr(car, "Make", None),
                getattr(car, "modelGroup", None) or getattr(car, "Model", None),
            )
            if value
        ) or "—"
        href = f"/car/{car.vin}/{getattr(car, 'slug', '')}/" if car.vin else "#"
        rows.append(
            f"<tr><td><a href='{escape(href)}' target='_blank' rel='noopener'>"
            f"{escape(title)}</a><br><code>{escape(car.vin or '—')}</code></td>"
            f"<td class='num'>{row['events']:,}</td>"
            f"<td class='num'>{row['sessions']:,}</td>"
            f"<td class='num'>{money(float(row['average_bid']) if row['average_bid'] is not None else None)}</td>"
            f"<td class='num'>{money(float(row['lowest_bid']) if row['lowest_bid'] is not None else None)} – "
            f"{money(float(row['highest_bid']) if row['highest_bid'] is not None else None)}</td>"
            f"<td class='muted'>{_fmt_dt(row['last_activity'])}</td></tr>"
        )

    window_pills = []
    for key in ("24h", "7d", "30d", "all"):
        active = "pill active" if key == window_key else "pill"
        window_pills.append(f"<a class='{active}' href='?window={key}'>{_window_label(key)}</a>")
    body = "".join(rows) or (
        "<tr><td colspan='6' style='text-align:center;padding:40px;color:#64748b'>"
        "No calculator activity in this window yet.</td></tr>"
    )
    provider_body = "".join(
        f"<tr><td>{escape(row['auction'] or 'Unknown')}</td>"
        f"<td class='num'>{row['events']:,}</td>"
        f"<td class='num'>{money(float(row['average_bid']) if row['average_bid'] is not None else None)}</td></tr>"
        for row in provider_rows
    ) or "<tr><td colspan='3'>No provider data.</td></tr>"
    html = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<title>Insights — Bid calculator</title><meta name="robots" content="noindex,nofollow">
<style>{_shared_css()}</style></head><body><div class="container">
<div class="head"><div><h1>Bid calculator insights</h1>
<div class="subtitle">Anonymous calculator intent · {_window_label(window_key)} · bots excluded</div></div>
<a class="btn btn--ghost" href="/root/insights/?window={window_key}">View traffic insights</a></div>
<div class="stats">
<div class="stat"><div class="stat__num">{total_events:,}</div><div class="stat__label">Calculator states</div></div>
<div class="stat"><div class="stat__num">{unique_sessions:,}</div><div class="stat__label">Anonymous sessions</div></div>
<div class="stat"><div class="stat__num">{active_cars:,}</div><div class="stat__label">Cars calculated</div></div>
<div class="stat"><div class="stat__num">{money(float(summary['average_bid']) if summary['average_bid'] is not None else None)}</div><div class="stat__label">Average intended bid</div></div>
</div>
<div class="toolbar"><div class="toolbar__group"><span class="toolbar__label">Window:</span>{''.join(window_pills)}</div></div>
<div class="muted" style="margin-bottom:14px">Bid range: {money(float(summary['lowest_bid']) if summary['lowest_bid'] is not None else None)} – {money(float(summary['highest_bid']) if summary['highest_bid'] is not None else None)}. These are calculator inputs, not confirmed bids.</div>
<h2>By auction provider</h2><div class="tablewrap"><table><thead><tr><th>Provider</th><th class="num">States</th><th class="num">Average intended bid</th></tr></thead><tbody>{provider_body}</tbody></table></div>
<h2>Most active cars</h2>
<div class="tablewrap"><table><thead><tr><th>Car</th><th class="num">States</th><th class="num">Sessions</th><th class="num">Average intended bid</th><th class="num">Range</th><th>Last activity</th></tr></thead><tbody>{body}</tbody></table></div>
</div></body></html>"""
    return HttpResponse(html, content_type="text/html; charset=utf-8")


def _shared_css() -> str:
    return """
*,*::before,*::after{box-sizing:border-box}
body{margin:0;font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Arial,sans-serif;
  background:linear-gradient(180deg,#f5f7fb 0%,#eef2f7 60%);color:#0f172a;line-height:1.5}
.container{max-width:1280px;margin:0 auto;padding:24px}
.head{display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:16px;margin-bottom:24px}
h1{margin:0;font-size:24px;letter-spacing:-.02em}
.subtitle{color:#64748b;font-size:14px;margin-top:4px}
.btn{display:inline-flex;align-items:center;gap:6px;padding:8px 14px;background:#2563eb;color:#fff;border:0;border-radius:8px;
  font-size:14px;font-weight:500;cursor:pointer;text-decoration:none}
.btn:hover{background:#1e40af}
.btn--ghost{background:#fff;color:#2563eb;border:1px solid #e2e8f0}
.btn--ghost:hover{background:#fff;border-color:#2563eb}
.stats{display:grid;grid-template-columns:repeat(4,1fr);gap:16px;margin-bottom:24px}
.stat{background:#fff;border:1px solid #e2e8f0;border-radius:12px;padding:18px}
.stat__num{font-size:24px;font-weight:700;color:#0f172a;letter-spacing:-.02em}
.stat__label{font-size:12px;color:#64748b;text-transform:uppercase;letter-spacing:.06em;margin-top:4px}
.toolbar{display:flex;gap:18px;flex-wrap:wrap;align-items:center;margin-bottom:14px}
.toolbar__group{display:flex;gap:6px;flex-wrap:wrap}
.toolbar__label{font-size:11px;text-transform:uppercase;letter-spacing:.06em;color:#64748b;font-weight:600;align-self:center;margin-right:4px}
.pill{padding:7px 14px;background:#fff;border:1px solid #e2e8f0;border-radius:999px;color:#475569;font-size:13px;text-decoration:none;font-weight:500}
.pill:hover{border-color:#94a3b8;color:#0f172a}
.pill.active{background:#2563eb;border-color:#2563eb;color:#fff}
.tablewrap{background:#fff;border:1px solid #e2e8f0;border-radius:12px;overflow:hidden;box-shadow:0 1px 3px rgba(15,23,42,.04)}
table{width:100%;border-collapse:collapse;font-size:14px}
th,td{text-align:left;padding:10px 14px;border-bottom:1px solid #f1f5f9;vertical-align:middle}
th{background:#f8fafc;font-size:12px;text-transform:uppercase;letter-spacing:.06em;color:#475569;font-weight:600}
tr:last-child td{border-bottom:0}
tr:hover td{background:#fafbfc}
.num{text-align:right;font-variant-numeric:tabular-nums}
.views{font-weight:700;color:#059669}
.muted{color:#64748b;font-size:13px}
code{background:#f1f5f9;padding:2px 6px;border-radius:4px;font-size:12px;color:#0f172a;font-family:ui-monospace,SFMono-Regular,Menlo,monospace}
a{color:#2563eb}
a:hover{color:#1e40af}
.pagination{display:flex;gap:8px;align-items:center;justify-content:center;margin-top:20px}
.pg{padding:7px 14px;background:#fff;border:1px solid #e2e8f0;border-radius:8px;color:#475569;font-size:13px;text-decoration:none;font-weight:500}
.pg:hover{border-color:#2563eb;color:#2563eb}
.pg.disabled{opacity:.5;pointer-events:none}
.pg.current{background:transparent;border:0;color:#0f172a;font-weight:600}
.bot-tag{padding:2px 7px;background:#fef3c7;color:#92400e;border-radius:4px;font-size:11px;font-weight:600;text-transform:uppercase;letter-spacing:.04em}
.human-tag{padding:2px 7px;background:#dcfce7;color:#166534;border-radius:4px;font-size:11px;font-weight:600;text-transform:uppercase;letter-spacing:.04em}
.ua-cell{max-width:340px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:12px;color:#475569}
.ref-cell{max-width:300px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:12px}
"""


@staff_member_required
def insights_dashboard(request):
    window_key, bots_mode, country, ref, page = _parse_params(request)
    delta = WINDOWS[window_key]

    qs = CarView.objects.all()
    if delta is not None:
        qs = qs.filter(viewed_at__gte=timezone.now() - delta)
    qs = _apply_bot_filter(qs, bots_mode)

    # Pills aggregate BEFORE their own filter so every option stays visible
    country_counts = list(
        _apply_ref_filter(qs, ref)
        .values("country_code").annotate(c=Count("id")).order_by("-c")[:12]
    )
    ref_counts = list(
        _apply_country_filter(qs, country)
        .values("referrer_host")
        .annotate(c=Count("id"), ips=Count("ip_address", distinct=True))
        .order_by("-c")[:15]
    )
    qs = _apply_ref_filter(_apply_country_filter(qs, country), ref)

    agg = (
        qs.values("car_id")
        .annotate(
            views=Count("id"),
            distinct_ips=Count("ip_address", distinct=True),
            last_viewed=Max("viewed_at"),
        )
        .order_by("-views")
    )

    total_groups = agg.count()
    offset = (page - 1) * PAGE_SIZE
    rows = list(agg[offset : offset + PAGE_SIZE])

    car_ids = [r["car_id"] for r in rows]
    cars_by_id = {c.id: c for c in Car.objects.filter(id__in=car_ids)}

    total_views = qs.count()
    distinct_cars_window = total_groups
    total_carview_rows = CarView.objects.count()
    bot_views_window = (
        CarView.objects.filter(viewed_at__gte=timezone.now() - delta, is_bot=True).count()
        if delta is not None
        else CarView.objects.filter(is_bot=True).count()
    )

    body_rows = []
    for idx, r in enumerate(rows, start=offset + 1):
        c = cars_by_id.get(r["car_id"])
        if not c:
            body_rows.append(
                f'<tr><td>{idx}</td><td colspan="6">&lt;deleted car id={r["car_id"]}&gt;</td>'
                f'<td class="num">{r["views"]:,}</td><td>{_fmt_dt(r["last_viewed"])}</td></tr>'
            )
            continue

        year = getattr(c, "lcy", None) or getattr(c, "Year", None) or ""
        make = getattr(c, "mkn", None) or getattr(c, "Make", None) or ""
        modelg = getattr(c, "modelGroup", None) or getattr(c, "Model", None) or ""
        title_parts = " ".join(str(x).strip() for x in (year, make, modelg) if x)
        title = (getattr(c, "ld", None) or title_parts or "—").strip()
        loc = getattr(c, "yn", None) or getattr(c, "BranchName", None) or ""
        img = getattr(c, "imageH1", None) or getattr(c, "imageL1", None) or ""
        slug = getattr(c, "slug", None) or "-"
        href = f"/car/{c.vin}/{slug}/" if c.vin and slug else "#"
        thumb_html = (
            f'<img src="{escape(img)}" alt="" loading="lazy" '
            f'style="width:80px;height:54px;object-fit:cover;border-radius:6px;background:#f1f5f9">'
            if img else
            '<div style="width:80px;height:54px;border-radius:6px;background:#f1f5f9"></div>'
        )
        details_href = (
            f"/root/insights/car/{escape(c.vin or '')}/{_qs(window_key, bots_mode, country, ref)}"
            if c.vin else "#"
        )

        body_rows.append(
            f'<tr>'
            f'<td class="num">{idx}</td>'
            f'<td>{thumb_html}</td>'
            f'<td><a href="{escape(href)}" target="_blank" rel="noopener">{escape(title)}</a></td>'
            f'<td><code>{escape(c.vin or "—")}</code></td>'
            f'<td class="muted">{escape(loc)}</td>'
            f'<td class="num views">{r["views"]:,}</td>'
            f'<td class="num">{r["distinct_ips"]:,}</td>'
            f'<td class="muted">{_fmt_dt(r["last_viewed"])}</td>'
            f'<td><a class="pg" href="{details_href}">visits ›</a></td>'
            f'</tr>'
        )

    body_html = "\n".join(body_rows) or (
        '<tr><td colspan="9" style="text-align:center;padding:40px;color:#64748b">'
        "No view data in this window yet. Check back after some traffic.</td></tr>"
    )

    pages = max(1, (total_groups + PAGE_SIZE - 1) // PAGE_SIZE)

    pg_parts = []
    if page > 1:
        pg_parts.append(f'<a class="pg" href="{_qs(window_key, bots_mode, country, ref, page - 1)}">‹ Prev</a>')
    else:
        pg_parts.append('<span class="pg disabled">‹ Prev</span>')
    pg_parts.append(f'<span class="pg current">Page {page} / {pages}</span>')
    if page < pages:
        pg_parts.append(f'<a class="pg" href="{_qs(window_key, bots_mode, country, ref, page + 1)}">Next ›</a>')
    else:
        pg_parts.append('<span class="pg disabled">Next ›</span>')
    pg_html = "".join(pg_parts)

    window_pills = []
    for k in ("1h", "12h", "24h", "7d", "30d", "all"):
        cls = "pill active" if k == window_key else "pill"
        window_pills.append(
            f'<a class="{cls}" href="{_qs(k, bots_mode, country, ref, 1)}">{_window_label(k)}</a>'
        )

    bot_pills = []
    for k, label in (("hide", "Humans only"), ("show", "All traffic"), ("only", "Bots only")):
        cls = "pill active" if k == bots_mode else "pill"
        bot_pills.append(
            f'<a class="{cls}" href="{_qs(window_key, k, country, ref, 1)}">{label}</a>'
        )

    country_pills = []
    cls_all = "pill active" if not country else "pill"
    country_pills.append(
        f'<a class="{cls_all}" href="{_qs(window_key, bots_mode, "", ref, 1)}">All</a>'
    )
    for cc_row in country_counts:
        cc = cc_row["country_code"]
        cnt = cc_row["c"]
        if cc:
            cls = "pill active" if cc == country else "pill"
            label = f"{_country_flag(cc)} {cc} {cnt:,}"
            country_pills.append(
                f'<a class="{cls}" href="{_qs(window_key, bots_mode, cc, ref, 1)}">{label}</a>'
            )
        else:
            cls = "pill active" if country == "NONE" else "pill"
            country_pills.append(
                f'<a class="{cls}" href="{_qs(window_key, bots_mode, "NONE", ref, 1)}">— {cnt:,}</a>'
            )

    ref_pills = []
    cls_all = "pill active" if not ref else "pill"
    ref_pills.append(
        f'<a class="{cls_all}" href="{_qs(window_key, bots_mode, country, "", 1)}">All</a>'
    )
    ref_rows = []
    for r_row in ref_counts:
        host = r_row["referrer_host"]
        key = host or "NONE"
        label = _ref_label(host)
        cls = "pill active" if ref == key else "pill"
        ref_pills.append(
            f'<a class="{cls}" href="{_qs(window_key, bots_mode, country, key, 1)}">'
            f'{escape(label)} {r_row["c"]:,}</a>'
        )
        ref_rows.append(
            f'<tr><td>{escape(label)}</td>'
            f'<td class="num views">{r_row["c"]:,}</td>'
            f'<td class="num">{r_row["ips"]:,}</td>'
            f'<td><a class="pg" href="{_qs(window_key, bots_mode, country, key, 1)}">filter ›</a></td></tr>'
        )
    ref_table_html = "\n".join(ref_rows) or (
        '<tr><td colspan="4" style="text-align:center;padding:20px;color:#64748b">'
        "No referrer data in this window yet.</td></tr>"
    )

    html = f"""<!doctype html>
<html lang="en"><head>
<meta charset="utf-8"><title>Insights — Most viewed cars</title>
<meta name="robots" content="noindex,nofollow">
<style>{_shared_css()}</style>
</head><body>
<div class="container">
<div class="head">
<div>
<h1>Most viewed cars</h1>
<div class="subtitle">{escape(_window_label(window_key))} · {escape(bots_mode)} bots{(" · " + escape(country)) if country else ""}{(" · ref: " + escape(_ref_label(None) if ref == "NONE" else ref)) if ref else ""}</div>
</div>
<div><a class="btn btn--ghost" href="/root/insights/bids/?window={window_key}">Bid calculator</a>
&nbsp;<a class="btn" href="{_qs(window_key, bots_mode, country, ref, page)}">↻ Refresh</a></div>
</div>
<div class="stats">
<div class="stat"><div class="stat__num">{total_views:,}</div><div class="stat__label">Views in window</div></div>
<div class="stat"><div class="stat__num">{distinct_cars_window:,}</div><div class="stat__label">Distinct cars</div></div>
<div class="stat"><div class="stat__num">{bot_views_window:,}</div><div class="stat__label">Bot views (in window)</div></div>
<div class="stat"><div class="stat__num">{total_carview_rows:,}</div><div class="stat__label">Total CarView rows (all-time)</div></div>
</div>
<div class="toolbar">
<div class="toolbar__group"><span class="toolbar__label">Window:</span>{''.join(window_pills)}</div>
<div class="toolbar__group"><span class="toolbar__label">Bots:</span>{''.join(bot_pills)}</div>
</div>
<div class="toolbar">
<div class="toolbar__group"><span class="toolbar__label">Country:</span>{''.join(country_pills)}</div>
</div>
<div class="toolbar">
<div class="toolbar__group"><span class="toolbar__label">Referrer:</span>{''.join(ref_pills)}</div>
</div>
<div class="tablewrap" style="margin-bottom:24px">
<table>
<thead><tr><th>Traffic source (referrer host)</th><th class="num">Views</th><th class="num">IPs</th><th></th></tr></thead>
<tbody>
{ref_table_html}
</tbody>
</table>
</div>
<div class="tablewrap">
<table>
<thead><tr>
<th class="num">#</th><th></th><th>Car</th><th>VIN</th><th>Location</th>
<th class="num">Views</th><th class="num">IPs</th><th>Last viewed</th><th></th>
</tr></thead>
<tbody>
{body_html}
</tbody>
</table>
</div>
<div class="pagination">{pg_html}</div>
</div>
</body></html>
"""
    return HttpResponse(html, content_type="text/html; charset=utf-8")


@staff_member_required
def insights_car_detail(request, vin):
    window_key, bots_mode, country, ref, _ = _parse_params(request)
    delta = WINDOWS[window_key]

    car = Car.objects.filter(vin=vin).first()
    if not car:
        raise Http404(f"No car with VIN {vin}")

    qs = CarView.objects.filter(car=car)
    if delta is not None:
        qs = qs.filter(viewed_at__gte=timezone.now() - delta)
    qs = _apply_bot_filter(qs, bots_mode)

    # Pills aggregate BEFORE their own filter
    country_counts = list(
        _apply_ref_filter(qs, ref)
        .values("country_code").annotate(c=Count("id")).order_by("-c")[:12]
    )
    ref_counts = list(
        _apply_country_filter(qs, country)
        .values("referrer_host").annotate(c=Count("id")).order_by("-c")[:15]
    )
    qs = _apply_ref_filter(_apply_country_filter(qs, country), ref)

    visits = list(qs.order_by("-viewed_at")[:200].values(
        "viewed_at", "ip_address", "user_agent", "is_bot", "session_key", "country_code",
        "referrer",
    ))

    year = getattr(car, "lcy", None) or getattr(car, "Year", None) or ""
    make = getattr(car, "mkn", None) or getattr(car, "Make", None) or ""
    modelg = getattr(car, "modelGroup", None) or getattr(car, "Model", None) or ""
    title_parts = " ".join(str(x).strip() for x in (year, make, modelg) if x)
    title = (getattr(car, "ld", None) or title_parts or "—").strip()
    slug = getattr(car, "slug", None) or "-"
    car_href = f"/car/{car.vin}/{slug}/" if car.vin and slug else "#"

    rows = []
    for v in visits:
        ts = _fmt_dt(v["viewed_at"])
        ts_full = v["viewed_at"].strftime("%Y-%m-%d %H:%M:%S UTC") if v["viewed_at"] else ""
        ip = v["ip_address"] or "—"
        ua = v["user_agent"] or ""
        is_bot = v["is_bot"]
        tag = '<span class="bot-tag">bot</span>' if is_bot else '<span class="human-tag">user</span>'
        sess = (v["session_key"] or "")[:12]
        cc_row = (v.get("country_code") or "")
        cc_html = f"{_country_flag(cc_row)} {cc_row}" if cc_row else "—"
        rows.append(
            f'<tr>'
            f'<td class="muted" title="{escape(ts_full)}">{escape(ts)}</td>'
            f'<td>{tag}</td>'
            f'<td><code>{escape(str(ip))}</code></td>'
            f'<td class="muted">{cc_html}</td>'
            f'<td class="ref-cell" title="{escape(v["referrer"] or "")}">{_referrer_cell(v["referrer"])}</td>'
            f'<td class="ua-cell" title="{escape(ua)}">{escape(ua) or "—"}</td>'
            f'<td class="muted"><code>{escape(sess)}</code></td>'
            f'</tr>'
        )
    body_html = "\n".join(rows) or (
        '<tr><td colspan="7" style="text-align:center;padding:40px;color:#64748b">'
        "No visits in this window/filter combination.</td></tr>"
    )

    window_pills = []
    for k in ("1h", "12h", "24h", "7d", "30d", "all"):
        cls = "pill active" if k == window_key else "pill"
        window_pills.append(
            f'<a class="{cls}" href="{_qs(k, bots_mode, country, ref)}">{_window_label(k)}</a>'
        )
    bot_pills = []
    for k, label in (("hide", "Humans only"), ("show", "All traffic"), ("only", "Bots only")):
        cls = "pill active" if k == bots_mode else "pill"
        bot_pills.append(
            f'<a class="{cls}" href="{_qs(window_key, k, country, ref)}">{label}</a>'
        )
    country_pills = []
    cls_all = "pill active" if not country else "pill"
    country_pills.append(
        f'<a class="{cls_all}" href="{_qs(window_key, bots_mode, "", ref)}">All</a>'
    )
    for cc_row in country_counts:
        cc = cc_row["country_code"]
        cnt = cc_row["c"]
        if cc:
            cls = "pill active" if cc == country else "pill"
            label = f"{_country_flag(cc)} {cc} {cnt:,}"
            country_pills.append(
                f'<a class="{cls}" href="{_qs(window_key, bots_mode, cc, ref)}">{label}</a>'
            )
        else:
            cls = "pill active" if country == "NONE" else "pill"
            country_pills.append(
                f'<a class="{cls}" href="{_qs(window_key, bots_mode, "NONE", ref)}">— {cnt:,}</a>'
            )

    ref_pills = []
    cls_all = "pill active" if not ref else "pill"
    ref_pills.append(
        f'<a class="{cls_all}" href="{_qs(window_key, bots_mode, country, "")}">All</a>'
    )
    for r_row in ref_counts:
        host = r_row["referrer_host"]
        key = host or "NONE"
        cls = "pill active" if ref == key else "pill"
        ref_pills.append(
            f'<a class="{cls}" href="{_qs(window_key, bots_mode, country, key)}">'
            f'{escape(_ref_label(host))} {r_row["c"]:,}</a>'
        )

    html = f"""<!doctype html>
<html lang="en"><head>
<meta charset="utf-8"><title>Visits — {escape(title)}</title>
<meta name="robots" content="noindex,nofollow">
<style>{_shared_css()}</style>
</head><body>
<div class="container">
<div class="head">
<div>
<h1>Visits to {escape(title)}</h1>
<div class="subtitle">VIN <code>{escape(car.vin or '')}</code> · {escape(_window_label(window_key))} · {escape(bots_mode)} bots{(" · " + escape(country)) if country else ""}{(" · ref: " + escape(_ref_label(None) if ref == "NONE" else ref)) if ref else ""}</div>
</div>
<div>
<a class="btn btn--ghost" href="/root/insights/{_qs(window_key, bots_mode, country, ref)}">‹ Back to top viewed</a>
&nbsp;<a class="btn" href="{escape(car_href)}" target="_blank" rel="noopener">View car ›</a>
</div>
</div>
<div class="toolbar">
<div class="toolbar__group"><span class="toolbar__label">Window:</span>{''.join(window_pills)}</div>
<div class="toolbar__group"><span class="toolbar__label">Bots:</span>{''.join(bot_pills)}</div>
</div>
<div class="toolbar">
<div class="toolbar__group"><span class="toolbar__label">Country:</span>{''.join(country_pills)}</div>
</div>
<div class="toolbar">
<div class="toolbar__group"><span class="toolbar__label">Referrer:</span>{''.join(ref_pills)}</div>
</div>
<div class="tablewrap">
<table>
<thead><tr><th>When</th><th>Type</th><th>IP</th><th>Country</th><th>Referrer</th><th>User-Agent</th><th>Session</th></tr></thead>
<tbody>{body_html}</tbody>
</table>
</div>
<div class="muted" style="text-align:center;margin-top:14px;font-size:12px">
Showing up to 200 most recent visits.
</div>
</div>
</body></html>
"""
    return HttpResponse(html, content_type="text/html; charset=utf-8")
