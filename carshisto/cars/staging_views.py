# /var/www/carshisto/cars/staging_views.py
#
# Phase 9B — staging landing page served at /testing/
# Goal: replace the React SPA on the homepage with a fast, SEO-friendly,
# server-rendered static HTML page featuring:
#   - animated US -> Libya shipping hero
#   - "Popular Now" (proxy: high buy-now-price active auctions)
#   - "Latest Arrivals" (recent cars with images)
#   - value props, contact placeholder
#
# No React, no external JS, no external CSS. Single gunicorn-rendered response.
# 5-min Django cache via cache_page decorator.
# noindex,nofollow while at /testing/; remove header on promote-to-/.

from datetime import datetime, timezone, timedelta
from urllib.parse import urlencode

from django.core.cache import cache
from django.db.models import Q, F, Case, When, DateTimeField, Count
from django.http import HttpResponse
from django.utils.html import escape
from django.views.decorators.cache import cache_page

from cars.models import Car


# -----------------------------------------------------------------------------
# Helpers
# -----------------------------------------------------------------------------

def _fmt_price(val):
    try:
        n = int(float(val))
        if n <= 0:
            return None
        return f"${n:,}"
    except (TypeError, ValueError):
        return None


def _title(s):
    """Title-case but preserve common acronyms (AMG, GT, RX, etc.)."""
    if not s:
        return ""
    out = s.strip().title()
    for acr in ("Amg", "Gt", "Rx", "Ls", "Es", "Bmw", "Gmc", "Rav4", "Cr-V", "Cx", "Mkx", "Mkz", "Mkc", "Mdx", "Rdx", "Qx", "Jx", "Ex", "Fx"):
        out = out.replace(acr, acr.upper())
    return out


def _make_model_year(c):
    make = _title((c.mkn or c.Make or "").strip())
    model = _title((c.modelGroup or c.Model or "").strip())
    year = c.lcy or c.Year or ""
    return year, make, model


def _car_url(c):
    vin = escape((c.vin or "").strip())
    slug = escape((c.slug or "").strip())
    if not vin or not slug:
        return "/search"
    return f"/car/{vin}/{slug}/"


def _search_url(**params):
    """Build a /search URL with the React app's expected query params.
    Filters out empty values; URL-encodes safely."""
    clean = {k: v for k, v in params.items() if v}
    if not clean:
        return "/search"
    return "/search?" + urlencode(clean)


def _fmt_count(n):
    try:
        n = int(n)
    except (TypeError, ValueError):
        return ""
    if n >= 1000:
        return f"{n:,}"
    return str(n)


def _car_image(c):
    return (c.imageH1 or c.imageL1 or "").strip()


def _car_card(c, *, large=False):
    year, make, model = _make_model_year(c)
    loc = (c.yn or c.BranchName or "").strip().upper()
    # NOTE: c.orr is the odometer reading, NOT a price. Do not include it here.
    price = _fmt_price(c.bnp) or _fmt_price(c.decimalHighBidAmount) or _fmt_price(c.minimumBidAmount) or "Live bid"
    auction = escape((c.auction or "").strip())
    href = _car_url(c)
    img = _car_image(c)
    img_attr = f' style="background-image:url({escape(img)})"' if img else ''
    cls = "car-card car-card--large" if large else "car-card"
    return f'''<a href="{href}" class="{cls}">
<div class="car-card__media"{img_attr}>
<span class="car-card__badge">{auction or '—'}</span>
</div>
<div class="car-card__body">
<div class="car-card__title">{escape(str(year))} {escape(make)} {escape(model)}</div>
<div class="car-card__meta">
<span class="car-card__loc">{escape(loc) or '&nbsp;'}</span>
<span class="car-card__price">{escape(price)}</span>
</div>
</div>
</a>'''


# -----------------------------------------------------------------------------
# Template
# -----------------------------------------------------------------------------

TEMPLATE = r'''<!DOCTYPE html>
<html lang="__LANG__" dir="__DIR__">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<meta name="robots" content="__ROBOTS__">
<title>__I18N_TITLE__</title>
<link rel="icon" href="/favicon.ico?v=2">
<link rel="apple-touch-icon" href="/apple-touch-icon.png?v=2">
<link rel="preconnect" href="https://cs.copart.com">
<link rel="preconnect" href="https://vis.iaai-inc.com">
<meta name="description" content="__I18N_DESC__">
<style>
*,*::before,*::after{box-sizing:border-box}
html{scroll-behavior:smooth}
body{margin:0;font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,"Helvetica Neue",Arial,sans-serif;background:#0a1929;color:#e7ebf0;line-height:1.5;-webkit-font-smoothing:antialiased}
img{max-width:100%;display:block}
a{color:inherit;text-decoration:none}
h1,h2,h3,h4{font-weight:700;letter-spacing:-.02em;margin:0 0 .4em 0}
.container{max-width:1280px;margin:0 auto;padding:0 24px}

/* Header */
.site-header{position:sticky;top:0;z-index:50;background:rgba(10,25,41,.92);backdrop-filter:blur(12px);border-bottom:1px solid rgba(201,169,97,.12)}
.site-header__inner{display:flex;align-items:center;justify-content:space-between;padding:14px 0}
.brand{display:flex;align-items:center;gap:10px;font-weight:700;font-size:18px;letter-spacing:.02em}
.brand img{width:32px;height:32px;border-radius:8px}
.brand__accent{color:#c9a961}
.main-nav{display:flex;gap:8px;align-items:center}
.main-nav a{padding:8px 14px;border-radius:6px;font-size:14px;color:#b2bac2;transition:all .15s ease}
.main-nav a:hover{color:#c9a961;background:rgba(201,169,97,.08)}
.main-nav .btn-cta{background:#c9a961;color:#0a1929;font-weight:600}
.main-nav .btn-cta:hover{background:#e2c07a;color:#0a1929}

/* Hero */
.hero{position:relative;padding:80px 0 100px;overflow:hidden;background:radial-gradient(ellipse 120% 80% at 50% 0%,rgba(201,169,97,.15) 0%,rgba(10,25,41,0) 60%),#0a1929}
.hero__grid{display:grid;grid-template-columns:1.2fr .8fr;gap:60px;align-items:center}
.hero__eyebrow{display:inline-flex;align-items:center;gap:8px;padding:6px 14px;background:rgba(201,169,97,.1);border:1px solid rgba(201,169,97,.3);border-radius:999px;color:#c9a961;font-size:13px;font-weight:500;margin-bottom:20px}
.hero__eyebrow::before{content:"";width:8px;height:8px;background:#c9a961;border-radius:50%;box-shadow:0 0 12px rgba(201,169,97,.8);animation:pulse 2s ease-in-out infinite}
@keyframes pulse{0%,100%{transform:scale(1);opacity:1}50%{transform:scale(1.3);opacity:.7}}
.hero h1{font-size:clamp(32px,5vw,56px);line-height:1.05;margin:0 0 20px 0}
.hero h1 .accent{background:linear-gradient(135deg,#c9a961 0%,#e2c07a 100%);-webkit-background-clip:text;-webkit-text-fill-color:transparent;background-clip:text}
.hero__sub{font-size:clamp(16px,1.6vw,19px);color:#b2bac2;max-width:540px;margin-bottom:32px}
.hero__cta{display:flex;gap:12px;flex-wrap:wrap}
.btn{display:inline-flex;align-items:center;gap:8px;padding:14px 28px;border-radius:10px;font-size:15px;font-weight:600;transition:all .2s ease;border:0;cursor:pointer}
.btn-primary{background:linear-gradient(135deg,#c9a961 0%,#e2c07a 100%);color:#0a1929;box-shadow:0 4px 20px rgba(201,169,97,.3)}
.btn-primary:hover{transform:translateY(-2px);box-shadow:0 8px 28px rgba(201,169,97,.4)}
.btn-secondary{background:transparent;color:#e7ebf0;border:1px solid rgba(201,169,97,.35)}
.btn-secondary:hover{background:rgba(201,169,97,.08);border-color:#c9a961}

/* Hero map SVG */
.hero__map{position:relative;width:100%;aspect-ratio:1/1;max-width:480px;margin:0 auto}
.hero__map svg{width:100%;height:100%;filter:drop-shadow(0 20px 40px rgba(0,0,0,.4))}
.map-bg{fill:rgba(255,255,255,.03);stroke:rgba(201,169,97,.15);stroke-width:1}
.map-country{fill:rgba(201,169,97,.08);stroke:rgba(201,169,97,.25);stroke-width:.8}
.map-country--active{fill:rgba(201,169,97,.18)}
.map-pin{fill:#c9a961}
.map-pin-glow{fill:#c9a961;opacity:.35;animation:pinPulse 3s ease-in-out infinite}
@keyframes pinPulse{0%,100%{r:4;opacity:.35}50%{r:12;opacity:.05}}
.map-label{fill:#e7ebf0;font-size:9px;font-weight:500;font-family:-apple-system,sans-serif}
.map-label--muted{fill:#8fa3b8}
.map-arc{fill:none;stroke:#c9a961;stroke-width:2;stroke-dasharray:6 8;stroke-linecap:round;animation:dashMove 12s linear infinite}
@keyframes dashMove{to{stroke-dashoffset:-280}}
.map-ship{fill:#c9a961;animation:shipMove 8s ease-in-out infinite}
@keyframes shipMove{0%{offset-distance:0%}100%{offset-distance:100%}}

/* Stats bar */
.stats-bar{background:#132f4c;border-top:1px solid rgba(201,169,97,.1);border-bottom:1px solid rgba(201,169,97,.1);padding:28px 0}
.stats-bar__grid{display:grid;grid-template-columns:repeat(4,1fr);gap:24px;text-align:center}
.stat__num{font-size:clamp(22px,3vw,32px);font-weight:700;color:#c9a961;letter-spacing:-.02em;line-height:1}
.stat__label{font-size:12px;color:#8fa3b8;text-transform:uppercase;letter-spacing:.1em;margin-top:6px}

/* Sections */
.section{padding:80px 0}
.section__head{display:flex;align-items:flex-end;justify-content:space-between;margin-bottom:36px;gap:24px;flex-wrap:wrap}
.section__title{font-size:clamp(24px,3vw,36px);margin:0}
.section__title .sub{display:block;font-size:14px;font-weight:400;color:#8fa3b8;margin-top:6px}
.section__link{color:#c9a961;font-size:14px;font-weight:500;display:inline-flex;align-items:center;gap:6px;transition:gap .2s}
.section__link:hover{gap:10px}

/* Popular searches chips */
.chips{display:flex;flex-wrap:wrap;gap:10px}
.chip{display:inline-flex;align-items:center;gap:10px;padding:10px 16px;background:rgba(201,169,97,.06);border:1px solid rgba(201,169,97,.2);border-radius:999px;color:#e7ebf0;font-size:14px;transition:all .2s ease;white-space:nowrap}
.chip:hover{background:rgba(201,169,97,.15);border-color:#c9a961;transform:translateY(-1px)}
.chip__label{font-weight:500;letter-spacing:.01em}
.chip__count{font-size:12px;color:#c9a961;background:rgba(10,25,41,.5);padding:2px 8px;border-radius:999px;font-weight:500;font-variant-numeric:tabular-nums}
.chip--make{font-weight:600}
.chip--make .chip__label{color:#c9a961}

/* Car cards */
.car-grid{display:grid;gap:20px}
.car-grid--popular{grid-template-columns:repeat(3,1fr)}
.car-grid--latest{grid-template-columns:repeat(4,1fr)}
.car-card{display:block;background:#132f4c;border:1px solid rgba(201,169,97,.08);border-radius:14px;overflow:hidden;transition:all .25s ease;position:relative}
.car-card:hover{transform:translateY(-4px);border-color:rgba(201,169,97,.35);box-shadow:0 20px 40px rgba(0,0,0,.3)}
.car-card__media{aspect-ratio:16/10;background:#0a1929 center/cover no-repeat;position:relative}
.car-card--large .car-card__media{aspect-ratio:4/3}
.car-card__badge{position:absolute;top:12px;left:12px;padding:4px 10px;background:rgba(10,25,41,.75);backdrop-filter:blur(8px);color:#c9a961;font-size:11px;font-weight:600;border-radius:4px;text-transform:uppercase;letter-spacing:.08em}
.car-card__body{padding:16px}
.car-card__title{font-size:15px;font-weight:600;color:#e7ebf0;margin-bottom:8px;line-height:1.3;overflow:hidden;text-overflow:ellipsis;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;min-height:2.6em}
.car-card--large .car-card__title{font-size:17px}
.car-card__meta{display:flex;justify-content:space-between;align-items:center;font-size:13px;gap:8px}
.car-card__loc{color:#8fa3b8;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;flex:1}
.car-card__price{color:#c9a961;font-weight:700;white-space:nowrap}

/* Why Albayan */
.why{background:linear-gradient(180deg,#0a1929 0%,#132f4c 100%)}
.why__grid{display:grid;grid-template-columns:repeat(4,1fr);gap:24px}
.why__card{padding:28px;background:rgba(19,47,76,.6);border:1px solid rgba(201,169,97,.1);border-radius:14px;transition:border-color .2s}
.why__card:hover{border-color:rgba(201,169,97,.3)}
.why__icon{width:48px;height:48px;display:flex;align-items:center;justify-content:center;background:rgba(201,169,97,.12);border-radius:12px;margin-bottom:16px;color:#c9a961}
.why__title{font-size:17px;margin:0 0 8px 0;color:#e7ebf0}
.why__text{font-size:14px;color:#8fa3b8;margin:0;line-height:1.55}

/* Final CTA */
.cta-final{padding:100px 0;text-align:center;background:radial-gradient(ellipse at center,rgba(201,169,97,.1) 0%,#0a1929 70%)}
.cta-final h2{font-size:clamp(26px,3.5vw,40px);margin-bottom:16px}
.cta-final p{font-size:17px;color:#b2bac2;max-width:560px;margin:0 auto 32px}

/* Footer */
.site-footer{background:#0a1929;border-top:1px solid rgba(201,169,97,.12);padding:60px 0 30px;color:#8fa3b8;font-size:14px}
.site-footer__grid{display:grid;grid-template-columns:2fr 1fr 1fr 1fr;gap:40px;margin-bottom:40px}
.site-footer h4{color:#e7ebf0;font-size:14px;margin:0 0 16px 0;text-transform:uppercase;letter-spacing:.08em}
.site-footer ul{list-style:none;padding:0;margin:0;line-height:2}
.site-footer a:hover{color:#c9a961}
.site-footer__bottom{padding-top:28px;border-top:1px solid rgba(201,169,97,.08);display:flex;justify-content:space-between;flex-wrap:wrap;gap:16px;font-size:13px;color:#6a7989}
.staging-banner{background:linear-gradient(90deg,#c9a961,#e2c07a);color:#0a1929;text-align:center;padding:8px 0;font-size:13px;font-weight:600;letter-spacing:.02em}

@media(max-width:900px){
  .hero__grid{grid-template-columns:1fr;gap:40px}
  .hero__map{max-width:360px}
  .stats-bar__grid{grid-template-columns:repeat(2,1fr)}
  .car-grid--popular{grid-template-columns:repeat(2,1fr)}
  .car-grid--latest{grid-template-columns:repeat(2,1fr)}
  .why__grid{grid-template-columns:repeat(2,1fr)}
  .site-footer__grid{grid-template-columns:1fr 1fr}
  .main-nav{gap:4px}
  .main-nav a{padding:6px 10px;font-size:13px}
  .main-nav a:not(.btn-cta):not(.lang-switcher a){display:none}.main-nav .lang-switcher{display:flex}
}
@media(max-width:540px){
  .car-grid--popular,.car-grid--latest{grid-template-columns:1fr}
  .site-footer__grid{grid-template-columns:1fr}
}

/* IT4_HYBRID_LIGHT_BAND_START */
/* Hybrid re-skin: convert content sections to light theme matching /search */
#popular-searches{background:#ffffff}
#popular{background:#f8fafc}
#latest{background:#ffffff}
#popular-searches,#popular,#latest{color:#0f172a}
#popular-searches .section__title,
#popular .section__title,
#latest .section__title{color:#0f172a}
#popular-searches .section__title .sub,
#popular .section__title .sub,
#latest .section__title .sub{color:#64748b}
#popular-searches .section__link,
#popular .section__link,
#latest .section__link{color:#2563eb}
#popular-searches .section__link:hover,
#popular .section__link:hover,
#latest .section__link:hover{color:#1e40af}
/* Light chips */
#popular-searches .chip{background:#ffffff;border:1px solid #e2e8f0;color:#0f172a;box-shadow:0 1px 3px rgba(15,23,42,.04)}
#popular-searches .chip:hover{background:#ffffff;border-color:#2563eb;color:#0f172a;box-shadow:0 4px 14px rgba(37,99,235,.12)}
#popular-searches .chip__count{color:#2563eb;background:rgba(37,99,235,.08)}
#popular-searches .chip--make .chip__label{color:#2563eb}
/* Light vehicle cards (match React /search VehicleCard) */
#popular .car-card,#latest .car-card{background:#ffffff;border:1px solid rgba(15,23,42,.06);border-radius:16px;box-shadow:0 4px 16px rgba(0,0,0,.06)}
#popular .car-card:hover,#latest .car-card:hover{transform:translateY(-4px);border-color:rgba(37,99,235,.2);box-shadow:0 12px 32px rgba(15,23,42,.1)}
#popular .car-card__media,#latest .car-card__media{background-color:#f1f5f9}
#popular .car-card__title,#latest .car-card__title{color:#0f172a;text-transform:uppercase;font-size:14px;letter-spacing:.02em}
#popular .car-card--large .car-card__title,#latest .car-card--large .car-card__title{font-size:16px}
#popular .car-card__loc,#latest .car-card__loc{color:#64748b}
#popular .car-card__price,#latest .car-card__price{color:#059669}
#popular .car-card__badge,#latest .car-card__badge{background:rgba(255,255,255,.95);color:#0f172a;border:1px solid rgba(15,23,42,.08);backdrop-filter:none;font-weight:600}
/* IT4_HYBRID_LIGHT_BAND_END */
</style>
</head>
<body>
__STAGING_BANNER__

<header class="site-header">
<div class="container site-header__inner">
<a href="/" class="brand">
<img src="/logo192.png" alt="Albayan">
<span>Albayan <span class="brand__accent">Auctions</span></span>
</a>
<nav class="main-nav">
<a href="/search">__I18N_NAV_SEARCH__</a>
<a href="https://www.facebook.com/albayanunited" target="_blank" rel="noopener">__I18N_NAV_CONTACT__</a>
<a href="/login">__I18N_NAV_LOGIN__</a>
<a href="/search" class="btn-cta">__I18N_NAV_BROWSE__</a>
__I18N_LANG_SWITCHER__
</nav>
</div>
</header>

<main>
<section class="hero">
<div class="container hero__grid">
<div>
<span class="hero__eyebrow">__I18N_HERO_EYEBROW__</span>
<h1>__I18N_HERO_H1__</h1>
<p class="hero__sub">__I18N_HERO_SUB__</p>
<div class="hero__cta">
<a href="/search" class="btn btn-primary">__I18N_HERO_CTA_BROWSE__</a>
<a href="#contact" class="btn btn-secondary">__I18N_HERO_CTA_TALK__</a>
</div>
</div>
<div class="hero__map">
<svg viewBox="0 0 500 500" aria-hidden="true">
<!-- Ocean background ring -->
<circle cx="250" cy="250" r="230" class="map-bg"/>
<circle cx="250" cy="250" r="180" class="map-bg" opacity=".5"/>
<!-- USA silhouette (simplified) -->
<path class="map-country map-country--active" d="M80 200 Q90 180 120 175 L170 168 L200 160 L240 158 L260 155 L270 165 L265 175 L250 180 L240 190 L230 210 L215 225 L185 240 L150 245 L120 242 L95 230 Q75 215 80 200 Z"/>
<text x="165" y="205" text-anchor="middle" class="map-label">__I18N_MAP_USA__</text>
<!-- USA source ports: TX, GA, MD -->
<circle cx="150" cy="230" r="4" class="map-pin"/>
<circle cx="150" cy="230" r="4" class="map-pin-glow"/>
<text x="150" y="250" text-anchor="middle" class="map-label map-label--muted">TX</text>
<circle cx="205" cy="238" r="4" class="map-pin"/>
<circle cx="205" cy="238" r="4" class="map-pin-glow" style="animation-delay:.6s"/>
<text x="205" y="258" text-anchor="middle" class="map-label map-label--muted">GA</text>
<circle cx="240" cy="205" r="4" class="map-pin"/>
<circle cx="240" cy="205" r="4" class="map-pin-glow" style="animation-delay:1.2s"/>
<text x="253" y="200" class="map-label map-label--muted">MD</text>
<!-- Libya silhouette -->
<path class="map-country map-country--active" d="M355 268 L395 262 L425 270 L432 290 L425 310 L420 335 L395 340 L370 335 L360 315 L352 290 Z"/>
<text x="392" y="305" text-anchor="middle" class="map-label">__I18N_MAP_LIBYA__</text>
<!-- Libya destination port: Al-Khums -->
<circle cx="395" cy="282" r="5" class="map-pin"/>
<circle cx="395" cy="282" r="5" class="map-pin-glow" style="animation-delay:.3s"/>
<text x="395" y="272" text-anchor="middle" class="map-label map-label--muted">__I18N_MAP_PORT__</text>
<!-- Arc USA -> Al-Khums -->
<path class="map-arc" d="M 220 230 Q 300 100 395 282"/>
<!-- Moving ship marker on arc -->
<circle r="5" fill="#e2c07a" stroke="#0a1929" stroke-width="2" style="offset-path:path('M 220 230 Q 300 100 395 282');offset-rotate:auto;animation:shipMove 9s linear infinite"/>
</svg>
</div>
</div>
</section>

<section class="stats-bar">
<div class="container stats-bar__grid">
<div><div class="stat__num">3M+</div><div class="stat__label">__I18N_STAT_VEHICLES__</div></div>
<div><div class="stat__num">108K+</div><div class="stat__label">__I18N_STAT_LIVE__</div></div>
<div><div class="stat__num">2</div><div class="stat__label">__I18N_STAT_HOUSES__</div></div>
<div><div class="stat__num">USA → LY</div><div class="stat__label">__I18N_STAT_EXPORT__</div></div>
</div>
</section>

<section class="section" id="popular-searches" style="padding-bottom:48px">
<div class="container">
<div class="section__head">
<h2 class="section__title">__I18N_POP_SEARCHES_TITLE__<span class="sub">__I18N_POP_SEARCHES_SUB__</span></h2>
<a href="/search" class="section__link">__I18N_POP_SEARCHES_LINK__</a>
</div>
<div class="chips" style="margin-bottom:18px">
__POPULAR_MAKES__
</div>
<div class="chips">
__POPULAR_MODELS__
</div>
</div>
</section>

<section class="section" id="popular" style="padding-top:32px">
<div class="container">
<div class="section__head">
<h2 class="section__title">__I18N_POP_NOW_TITLE__<span class="sub">__I18N_POP_NOW_SUB__</span></h2>
<a href="/search?sort=top" class="section__link">__I18N_POP_NOW_LINK__</a>
</div>
<div class="car-grid car-grid--popular">
__POPULAR_CARS__
</div>
</div>
</section>

<section class="section" id="latest">
<div class="container">
<div class="section__head">
<h2 class="section__title">__I18N_LATEST_TITLE__<span class="sub">__I18N_LATEST_SUB__</span></h2>
<a href="/search" class="section__link">__I18N_LATEST_LINK__</a>
</div>
<div class="car-grid car-grid--latest">
__LATEST_CARS__
</div>
</div>
</section>

<section class="section why">
<div class="container">
<div class="section__head" style="justify-content:center;text-align:center;flex-direction:column;align-items:center">
<h2 class="section__title" style="text-align:center">__I18N_WHY_TITLE__</h2>
<p style="color:#8fa3b8;max-width:600px;margin:0">__I18N_WHY_SUB__</p>
</div>
<div class="why__grid">
<div class="why__card">
<div class="why__icon"><svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M22 16.92v3a2 2 0 0 1-2.18 2 19.79 19.79 0 0 1-8.63-3.07 19.5 19.5 0 0 1-6-6 19.79 19.79 0 0 1-3.07-8.67A2 2 0 0 1 4.11 2h3a2 2 0 0 1 2 1.72 12.84 12.84 0 0 0 .7 2.81 2 2 0 0 1-.45 2.11L8.09 9.91a16 16 0 0 0 6 6l1.27-1.27a2 2 0 0 1 2.11-.45 12.84 12.84 0 0 0 2.81.7A2 2 0 0 1 22 16.92z"/></svg></div>
<h3 class="why__title">__I18N_WHY1_TITLE__</h3>
<p class="why__text">__I18N_WHY1_TEXT__</p>
</div>
<div class="why__card">
<div class="why__icon"><svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="1" y="3" width="15" height="13"/><polygon points="16 8 20 8 23 11 23 16 16 16 16 8"/><circle cx="5.5" cy="18.5" r="2.5"/><circle cx="18.5" cy="18.5" r="2.5"/></svg></div>
<h3 class="why__title">__I18N_WHY2_TITLE__</h3>
<p class="why__text">__I18N_WHY2_TEXT__</p>
</div>
<div class="why__card">
<div class="why__icon"><svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 10c0 7-9 13-9 13s-9-6-9-13a9 9 0 0 1 18 0z"/><circle cx="12" cy="10" r="3"/></svg></div>
<h3 class="why__title">__I18N_WHY3_TITLE__</h3>
<p class="why__text">__I18N_WHY3_TEXT__</p>
</div>
<div class="why__card">
<div class="why__icon"><svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 2L2 7l10 5 10-5-10-5z"/><path d="M2 17l10 5 10-5"/><path d="M2 12l10 5 10-5"/></svg></div>
<h3 class="why__title">__I18N_WHY4_TITLE__</h3>
<p class="why__text">__I18N_WHY4_TEXT__</p>
</div>
</div>
</div>
</section>

<section class="cta-final" id="contact">
<div class="container">
<h2>__I18N_CTA_TITLE__</h2>
<p>__I18N_CTA_SUB__</p>
<div class="hero__cta" style="justify-content:center">
<a href="/search" class="btn btn-primary">__I18N_CTA_BROWSE__</a>
<a href="https://www.facebook.com/albayanunited" target="_blank" rel="noopener" class="btn btn-secondary">__I18N_CTA_CONTACT__</a>
</div>
</div>
</section>
</main>

<footer class="site-footer">
<div class="container">
<div class="site-footer__grid">
<div>
<a href="/" class="brand" style="margin-bottom:16px">
<img src="/logo192.png" alt="Albayan">
<span>Albayan <span class="brand__accent">Auctions</span></span>
</a>
<p style="margin:12px 0 0 0;max-width:320px">__I18N_FOOTER_BRAND_SUB__</p>
</div>
<div>
<h4>__I18N_FOOTER_BROWSE__</h4>
<ul>
<li><a href="/search">__I18N_FOOTER_BROWSE_ALL__</a></li>
<!-- Crawlable entry point into the /inventory/ hubs: every other browse link
     here is under /search or a query string, both disallowed in robots.txt. -->
<li><a href="/inventory/">__I18N_FOOTER_BROWSE_INVENTORY__</a></li>
<li><a href="/search?auction=Copart">Copart</a></li>
<li><a href="/search?auction=Iaai">IAAI</a></li>
<li><a href="/sitemap.xml">__I18N_FOOTER_BROWSE_SITEMAP__</a></li>
</ul>
</div>
<div>
<h4>__I18N_FOOTER_COMPANY__</h4>
<ul>
<li><a href="https://www.facebook.com/albayanunited" target="_blank" rel="noopener">__I18N_FOOTER_CONTACT_US__</a></li>
<li><a href="/legal-disclaimer">__I18N_FOOTER_LEGAL__</a></li>
<li><a href="/fair-use">__I18N_FOOTER_FAIR_USE__</a></li>
</ul>
</div>
<div>
<h4>__I18N_FOOTER_CONTACT__</h4>
<ul>
<li>📱 <a href="https://wa.me/218917939333" target="_blank" rel="noopener">+218 91 793 9333</a></li>
<li>📱 <a href="https://wa.me/218910280334" target="_blank" rel="noopener">+218 91 028 0334</a></li>
<li>✉️ <a href="mailto:info@al-bayan.ly">info@al-bayan.ly</a></li>
<li>📍 <span style="color:#6a7989">__I18N_FOOTER_LOCATION__</span></li>
</ul>
</div>
</div>
<div class="site-footer__bottom">
<div>© __YEAR__ Albayan Auctions. __I18N_FOOTER_RIGHTS__</div>
<div>__I18N_FOOTER_MADE__</div>
</div>
</div>
</footer>

</body>
</html>
'''


# -----------------------------------------------------------------------------
# Views
# -----------------------------------------------------------------------------


POPULAR_BY_VIEWS_CACHE_KEY = "popular_now_by_views_v1"
POPULAR_BY_VIEWS_TTL = 6 * 3600  # 6 hours


def _fetch_popular_by_views(*, days=7, limit=12):
    """Return a list of car IDs ordered by view count over the last `days`.
    Cached for 6 hours. Returns [] silently on any failure."""
    cached = cache.get(POPULAR_BY_VIEWS_CACHE_KEY)
    if cached is not None:
        return cached
    try:
        from .models import CarView
        from django.utils import timezone as _tz
        cutoff = _tz.now() - timedelta(days=days)
        rows = (
            CarView.objects
            .filter(viewed_at__gte=cutoff)
            .values("car_id")
            .annotate(c=Count("id"))
            .order_by("-c")[:limit]
        )
        result = [r["car_id"] for r in rows]
    except Exception:
        result = []
    cache.set(POPULAR_BY_VIEWS_CACHE_KEY, result, POPULAR_BY_VIEWS_TTL)
    return result

def _fetch_cars():
    """Fetch Popular Now and Latest Arrivals cars in one trip each.

    Popular Now ranking: prefers cars ranked by 7-day view count (cached 6h).
    Falls back to bnp DESC, then orr DESC, until 6 cars are picked. This way
    the section works on day 1 (no view data) and gradually shifts to
    view-driven once traffic accrues.
    """
    base = (
        Car.objects
        .filter(auction__isnull=False, imageH1__isnull=False)
        .exclude(imageH1="")
        .exclude(vin__isnull=True).exclude(vin="")
        .exclude(mkn__isnull=True).exclude(mkn="")
    )

    # 1. View-ranked cars (preferred when CarView has data)
    view_ids = _fetch_popular_by_views(days=7, limit=12)
    popular = []
    if view_ids:
        # Preserve view-rank order
        cars_by_id = {c.pk: c for c in base.filter(pk__in=view_ids)}
        popular = [cars_by_id[i] for i in view_ids if i in cars_by_id][:6]

    # 2. Fill from bnp DESC if we still need more
    if len(popular) < 6:
        existing = {c.id for c in popular}
        bnp_fill = list(
            base.filter(bnp__isnull=False, bnp__gt=0)
                .exclude(id__in=existing)
                .order_by("-bnp", "-created_at")[:6 - len(popular)]
        )
        popular += bnp_fill

    # 3. Fill from orr DESC if we still need more
    if len(popular) < 6:
        existing = {c.id for c in popular}
        orr_fill = list(
            base.filter(orr__gt=0)
                .exclude(id__in=existing)
                .order_by("-orr", "-created_at")[:6 - len(popular)]
        )
        popular += orr_fill

    # Latest Arrivals (plain created_at DESC, use new index)
    latest = list(
        base.exclude(id__in=[c.id for c in popular])
            .order_by("-created_at")[:12]
    )

    return popular, latest
POPULAR_SEARCHES_CACHE_KEY = "popular_searches_v1"
POPULAR_SEARCHES_TTL = 6 * 3600  # 6 hours


def _compute_popular_searches(*, makes_limit=10, models_limit=12):
    """Run the actual GROUP BY aggregates. ~9s cold on 3M rows; do not call directly.
    Use _fetch_popular_searches which wraps this in a 6h cache."""
    base = (
        Car.objects
        .filter(auction__isnull=False)
        .exclude(mkn__isnull=True).exclude(mkn="")
    )

    top_makes = list(
        base.values("mkn")
            .annotate(c=Count("id"))
            .order_by("-c")[:makes_limit]
    )

    top_models = list(
        base.exclude(modelGroup__isnull=True).exclude(modelGroup="")
            .values("mkn", "modelGroup")
            .annotate(c=Count("id"))
            .order_by("-c")[:models_limit]
    )

    return (top_makes, top_models)


def _fetch_popular_searches(*, force_refresh=False):
    """6-hour cached aggregate. Top makes/models change slowly in a 3M row inventory,
    so we tolerate up to 6h staleness in exchange for not hitting Postgres on every
    page render. The cron prewarmer keeps this filled.
    """
    if force_refresh:
        result = _compute_popular_searches()
        cache.set(POPULAR_SEARCHES_CACHE_KEY, result, POPULAR_SEARCHES_TTL)
        return result

    cached = cache.get(POPULAR_SEARCHES_CACHE_KEY)
    if cached is not None:
        return cached

    result = _compute_popular_searches()
    cache.set(POPULAR_SEARCHES_CACHE_KEY, result, POPULAR_SEARCHES_TTL)
    return result


def _make_chip(mkn, count, *, is_make=True, model=None):
    label_make = _title((mkn or "").strip())
    label_model = _title((model or "").strip()) if model else ""
    label = f"{label_make} {label_model}".strip() if model else label_make
    href = _search_url(mkn=(mkn or "").strip().upper(),
                       modelGroup=(model or "").strip().upper() if model else "")
    cnt = _fmt_count(count)
    cls = "chip chip--make" if is_make else "chip"
    cnt_html = f'<span class="chip__count">{cnt}</span>' if cnt else ""
    return (
        f'<a href="{escape(href)}" class="{cls}" rel="nofollow">'
        f'<span class="chip__label">{escape(label)}</span>'
        f'{cnt_html}'
        '</a>'
    )


# -----------------------------------------------------------------------------
# i18n: EN/AR translations + lang detection
# -----------------------------------------------------------------------------

LANG_STRINGS = {
    "en": {
        "title":             "Albayan Auctions — Premium Copart & IAAI Vehicles Shipped to Libya",
        "desc":              "Live Copart and IAAI auction inventory, shipped from the USA to Al-Khums, Libya. Browse 3M+ vehicles, bid on active auctions, and export your next car with Albayan.",
        "nav_search":        "Search",
        "nav_contact":       "Contact",
        "nav_login":         "Login",
        "nav_browse":        "Browse Now",
        "hero_eyebrow":      "Live auctions — 108,000+ vehicles",
        "hero_h1":           'Premium American<br>auction vehicles,<br><span class="accent">shipped to Libya.</span>',
        "hero_sub":          "Your trusted gateway to Copart and IAAI — over 3 million vehicles in our database, expert export handling, and end-to-end shipping from US ports (TX, GA, MD) to Al-Khums, Libya.",
        "hero_cta_browse":   "Browse Live Auctions →",
        "hero_cta_talk":     "Talk to an expert",
        "map_usa":           "USA",
        "map_libya":         "LIBYA",
        "map_port":          "AL-KHUMS",
        "stat_vehicles":     "Vehicles in Database",
        "stat_live":         "Live Auctions",
        "stat_houses":       "Major Auction Houses",
        "stat_export":       "Full Export Handling",
        "pop_searches_title":"Popular searches",
        "pop_searches_sub":  "Most-listed makes and models in our inventory — click to browse",
        "pop_searches_link": "Advanced search →",
        "pop_now_title":     "Popular Now",
        "pop_now_sub":       "Active auctions attracting the highest bids",
        "pop_now_link":      "See all bidding activity →",
        "latest_title":      "Latest Arrivals",
        "latest_sub":        "Fresh inventory added in the last 24 hours",
        "latest_link":       "Browse all inventory →",
        "why_title":         "Why buyers choose Albayan",
        "why_sub":           "End-to-end auction and export expertise — you bid, we handle the rest.",
        "why1_title":        "Live bid support",
        "why1_text":         "Place bids on active Copart and IAAI auctions with transparent pricing and real-time updates.",
        "why2_title":        "End-to-end shipping",
        "why2_text":         "Container shipping from US ports (TX, GA, MD) to Al-Khums, Libya — we handle paperwork, customs, and delivery.",
        "why3_title":        "Track everything",
        "why3_text":         "See your vehicle's status at every step — won, paid, shipped, cleared customs, delivered.",
        "why4_title":        "Trusted for years",
        "why4_text":         "Hundreds of Libyan buyers have used Albayan to source their dream vehicles from American auctions.",
        "cta_title":         "Ready to bid on your next vehicle?",
        "cta_sub":           "Browse 108,000+ live auctions and let our team handle the shipping and paperwork.",
        "cta_browse":        "Start browsing",
        "cta_contact":       "Contact our experts",
        "footer_brand_sub":  "Libya's premier gateway to American auction vehicles — buy, ship, and export with confidence.",
        "footer_browse":     "Browse",
        "footer_browse_all": "All auctions",
        "footer_browse_inventory": "Inventory by make",
        "footer_browse_sitemap": "Sitemap",
        "footer_company":    "Company",
        "footer_contact_us": "Contact us",
        "footer_legal":      "Legal",
        "footer_fair_use":   "Fair use",
        "footer_contact":    "Contact",
        "footer_location":   "Tripoli, Libya",
        "footer_rights":     "All rights reserved.",
        "footer_made":       "Made in Libya 🇱🇾",
    },
    "ar": {
        "title":             "البيان للمزادات — سيارات كوبارت Iaai تشحن إلى ليبيا",
        "desc":              "مخزون مزادات كوبارت Iaai الحي، يُشحن من الولايات المتحدة إلى ميناء الخمس، ليبيا. تصفح أكثر من 3 مليون سيارة، شارك في المزادات المباشرة، واستورد سيارتك التالية مع البيان.",
        "nav_search":        "بحث",
        "nav_contact":       "تواصل معنا",
        "nav_login":         "تسجيل الدخول",
        "nav_browse":        "تصفح الآن",
        "hero_eyebrow":      "مزادات حية — أكثر من 108,000 سيارة",
        "hero_h1":           'سيارات مزادات<br>أمريكية،<br><span class="accent">تُشحن إلى ليبيا.</span>',
        "hero_sub":          "بوابتك الموثوقة إلى كوبارت Iaai — أكثر من 3 مليون سيارة في قاعدة بياناتنا، خبرة في إجراءات التصدير، وشحن متكامل من الموانئ الأمريكية (TX, GA, MD) إلى ميناء الخمس، ليبيا.",
        "hero_cta_browse":   "تصفح المزادات الحية ←",
        "hero_cta_talk":     "تحدث مع خبير",
        "map_usa":           "الولايات المتحدة",
        "map_libya":         "ليبيا",
        "map_port":          "الخمس",
        "stat_vehicles":     "سيارة في قاعدة البيانات",
        "stat_live":         "مزادات مباشرة",
        "stat_houses":       "أبرز دور المزادات",
        "stat_export":       "خدمة تصدير شاملة",
        "pop_searches_title":"البحث الشائع",
        "pop_searches_sub":  "أكثر الماركات والموديلات إدراجاً في مخزوننا — اضغط للاستعراض",
        "pop_searches_link": "بحث متقدم ←",
        "pop_now_title":     "الأكثر مشاهدة",
        "pop_now_sub":       "مزادات نشطة تجذب أعلى المزايدات",
        "pop_now_link":      "عرض كل النشاط ←",
        "latest_title":      "أحدث الوافدين",
        "latest_sub":        "مخزون جديد أُضيف خلال آخر 24 ساعة",
        "latest_link":       "تصفح كل المخزون ←",
        "why_title":         "لماذا يختار المشترون البيان؟",
        "why_sub":           "خبرة شاملة في المزادات والتصدير — أنت تزايد، ونحن نتولى الباقي.",
        "why1_title":        "دعم المزايدة الحية",
        "why1_text":         "ضع مزايداتك على مزادات كوبارت Iaai النشطة بأسعار شفافة وتحديثات فورية.",
        "why2_title":        "شحن متكامل",
        "why2_text":         "شحن بالحاويات من الموانئ الأمريكية (TX, GA, MD) إلى ميناء الخمس، ليبيا — نتولى الأوراق والجمارك والتسليم.",
        "why3_title":        "تتبع كل خطوة",
        "why3_text":         "تابع حالة سيارتك في كل خطوة — فزت، دفعت، شُحنت، خُلصت من الجمارك، سُلمت.",
        "why4_title":        "ثقة سنوات طويلة",
        "why4_text":         "اعتمد مئات المشترين الليبيين على البيان لاستيراد سياراتهم المفضلة من المزادات الأمريكية.",
        "cta_title":         "هل أنت مستعد للمزايدة على سيارتك التالية؟",
        "cta_sub":           "تصفح أكثر من 108,000 مزاد حي ودع فريقنا يتولى الشحن والإجراءات.",
        "cta_browse":        "ابدأ التصفح",
        "cta_contact":       "تواصل مع خبرائنا",
        "footer_brand_sub":  "البوابة الأولى في ليبيا لسيارات المزادات الأمريكية — اشترِ، اشحن، وصدّر بثقة.",
        "footer_browse":     "تصفح",
        "footer_browse_all": "كل المزادات",
        "footer_browse_inventory": "المخزون حسب الماركة",
        "footer_browse_sitemap": "خريطة الموقع",
        "footer_company":    "الشركة",
        "footer_contact_us": "تواصل معنا",
        "footer_legal":      "قانوني",
        "footer_fair_use":   "الاستخدام العادل",
        "footer_contact":    "للتواصل",
        "footer_location":   "طرابلس، ليبيا",
        "footer_rights":     "جميع الحقوق محفوظة.",
        "footer_made":       "صُنع في ليبيا 🇱🇾",
    },
}

LANG_COOKIE = "albayan_lang"
SUPPORTED_LANGS = ("en", "ar")


def _t(lang, key):
    """Translate. Falls back to EN if key missing in target lang."""
    return LANG_STRINGS.get(lang, LANG_STRINGS["en"]).get(
        key, LANG_STRINGS["en"].get(key, "")
    )


def _detect_lang(request):
    """Resolve lang from ?lang= query param, then cookie, default 'en'.
    Returns (lang, set_cookie) where set_cookie is True if a query param
    was provided (and the cookie should be persisted)."""
    q = (request.GET.get("lang") or "").strip().lower()
    if q in SUPPORTED_LANGS:
        return q, True
    cookie = request.COOKIES.get(LANG_COOKIE, "").strip().lower()
    if cookie in SUPPORTED_LANGS:
        return cookie, False
    return "ar", False


def _lang_switcher_html(current_lang):
    """Inline switcher widget injected into the nav."""
    en_style = "color:#c9a961;background:rgba(201,169,97,.12);" if current_lang == "en" else "color:#b2bac2;"
    ar_style = "color:#c9a961;background:rgba(201,169,97,.12);" if current_lang == "ar" else "color:#b2bac2;"
    return (
        '<div class="lang-switcher" style="display:flex;gap:4px;align-items:center;margin-left:6px;font-size:13px;font-weight:600">'
        f'<a href="?lang=en" style="padding:6px 10px;border-radius:6px;{en_style}" rel="nofollow">EN</a>'
        f'<a href="?lang=ar" style="padding:6px 10px;border-radius:6px;{ar_style}" rel="nofollow">عربي</a>'
        '</div>'
    )


# Single-line minimal RTL CSS (block injected into <style>)
RTL_CSS_BLOCK = (
    "[dir=\"rtl\"] body{text-align:right}"
    "[dir=\"rtl\"] .hero__sub{margin-left:auto;margin-right:0}"
    "[dir=\"rtl\"] .section__head{flex-direction:row-reverse}"
    "[dir=\"rtl\"] .car-card__meta{flex-direction:row-reverse}"
    "[dir=\"rtl\"] .site-footer__bottom{flex-direction:row-reverse}"
    "[dir=\"rtl\"] .lang-switcher{flex-direction:row-reverse;margin-left:0;margin-right:6px}"
    "[dir=\"rtl\"] .stats-bar__grid{direction:rtl}"
    "[dir=\"rtl\"] .why__grid{direction:rtl}"
    "[dir=\"rtl\"] .car-grid{direction:rtl}"
    "[dir=\"rtl\"] .chips{direction:rtl}"
    "[dir=\"rtl\"] .main-nav{flex-direction:row-reverse}"
)


def _render(html_body_banner, robots_meta, *, lang="en"):
    popular, latest = _fetch_cars()
    popular_html = "".join(_car_card(c, large=True) for c in popular)
    latest_html = "".join(_car_card(c) for c in latest)

    top_makes, top_models = _fetch_popular_searches()
    makes_html = "".join(
        _make_chip(row["mkn"], row["c"], is_make=True)
        for row in top_makes
    )
    models_html = "".join(
        _make_chip(row["mkn"], row["c"], is_make=False, model=row["modelGroup"])
        for row in top_models
    )

    year = datetime.now(timezone.utc).year
    direction = "rtl" if lang == "ar" else "ltr"

    html = TEMPLATE
    # Structural placeholders
    html = (
        html
        .replace("__LANG__", lang)
        .replace("__DIR__", direction)
        .replace("__STAGING_BANNER__", html_body_banner)
        .replace("__POPULAR_MAKES__", makes_html)
        .replace("__POPULAR_MODELS__", models_html)
        .replace("__POPULAR_CARS__", popular_html)
        .replace("__LATEST_CARS__", latest_html)
        .replace("__YEAR__", str(year))
        .replace("__ROBOTS__", robots_meta)
        .replace("__I18N_LANG_SWITCHER__", _lang_switcher_html(lang))
    )

    # i18n string placeholders
    for key in LANG_STRINGS["en"].keys():
        token = "__I18N_" + key.upper() + "__"
        html = html.replace(token, _t(lang, key))

    # Inject minimal RTL CSS (no-op for LTR; harmless to always include)
    html = html.replace("</style>", RTL_CSS_BLOCK + "</style>", 1)

    return html


# Cache rendered HTML per (view, lang) for 5 minutes — replaces @cache_page
# so that EN and AR are stored under separate keys.
_LANDING_CACHE_TTL = 300


def _cached_render(*, banner, robots_meta, lang, cache_prefix):
    """Render and cache per-lang. Cache key: '{prefix}_{lang}'."""
    key = f"{cache_prefix}_{lang}"
    html = cache.get(key)
    if html is None:
        html = _render(banner, robots_meta, lang=lang)
        cache.set(key, html, _LANDING_CACHE_TTL)
    return html


def staging_landing_view(request):
    lang, set_cookie = _detect_lang(request)
    banner = (
        '<div class="staging-banner">'
        'STAGING PREVIEW — this is the proposed new homepage. '
        '<a href="/" style="color:#0a1929;text-decoration:underline">View current site</a>'
        '</div>'
    )
    html = _cached_render(
        banner=banner,
        robots_meta="noindex, nofollow",
        lang=lang,
        cache_prefix="staging_landing_html",
    )
    resp = HttpResponse(html, content_type="text/html; charset=utf-8")
    resp["X-Robots-Tag"] = "noindex, nofollow"
    resp["Cache-Control"] = "public, max-age=300"
    resp["Content-Language"] = lang
    resp["Vary"] = "Cookie"
    if set_cookie:
        resp.set_cookie(
            LANG_COOKIE, lang,
            max_age=60 * 60 * 24 * 365,  # 1 year
            samesite="Lax",
            secure=True,
        )
    return resp


def home_landing_view(request):
    """Production-ready homepage (for when /testing/ promotes to /).
    Same template, no staging banner, no noindex."""
    lang, set_cookie = _detect_lang(request)
    html = _cached_render(
        banner="",
        robots_meta="index, follow",
        lang=lang,
        cache_prefix="home_landing_html",
    )
    resp = HttpResponse(html, content_type="text/html; charset=utf-8")
    resp["Cache-Control"] = "public, max-age=300"
    resp["Content-Language"] = lang
    resp["Vary"] = "Cookie"
    if set_cookie:
        resp.set_cookie(
            LANG_COOKIE, lang,
            max_age=60 * 60 * 24 * 365,
            samesite="Lax",
            secure=True,
        )
    return resp
