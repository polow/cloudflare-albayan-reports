import os
import json
import re
from urllib.parse import quote
import html as html_lib
from datetime import datetime
from django.http import HttpResponse, HttpResponsePermanentRedirect
from django.conf import settings
from django.utils.text import slugify
from cars.models import Car
from cars.views import _log_car_view
from cars.price_history import price_history

INDEX_HTML_PATH = os.path.join(settings.REACT_APP_DIR, 'index.html')
SITE_URL = getattr(settings, 'SITE_URL', 'https://al-bayan.ly')





def _to_float(val):
    """Safely convert string/number to float"""
    try:
        if val is None:
            return 0.0
        return float(str(val).replace(',', '').strip())
    except (ValueError, TypeError):
        return 0.0


def _get_current_price(car):
    """Return best available price across Copart & IAAI"""
    auction = (car.auction or '').lower()

    # --- Copart ---
    # currentBid / buyTodayBid come from the dynamic bid endpoint and stay
    # right after the sale; hb / bnp are the static fallbacks.
    copart_bid = _to_float(getattr(car, 'currentBid', 0)) or _to_float(getattr(car, 'hb', 0))
    copart_buy = _to_float(getattr(car, 'buyTodayBid', 0)) or _to_float(getattr(car, 'bnp', 0))

    # --- IAAI ---
    iaai_bid = _to_float(getattr(car, 'decimalHighBidAmount', 0))
    iaai_buy = _to_float(getattr(car, 'minimumBidAmount', 0))

    # Priority logic:
    # 1. Current bid (live signal)
    # 2. Buy now / minimum bid

    if auction == 'copart':
        if copart_bid > 0:
            return copart_bid, "Current bid"
        if copart_buy > 0:
            return copart_buy, "Buy now"

    elif auction == 'iaai':
        if iaai_bid > 0:
            return iaai_bid, "Current bid"
        if iaai_buy > 0:
            return iaai_buy, "Buy now"

    # Fallback (in case auction missing/mixed data)
    if copart_bid > 0 or iaai_bid > 0:
        return max(copart_bid, iaai_bid), "Current bid"

    if copart_buy > 0 or iaai_buy > 0:
        return max(copart_buy, iaai_buy), "Buy now"

    return 0.0, None






_cache = {'mtime': 0, 'html': ''}

def _read_index_html():
    try:
        mtime = os.path.getmtime(INDEX_HTML_PATH)
    except OSError:
        return ''
    if mtime != _cache['mtime']:
        with open(INDEX_HTML_PATH, 'r', encoding='utf-8') as f:
            _cache['html'] = f.read()
        _cache['mtime'] = mtime
    return _cache['html']


def _esc(s):
    if s is None:
        return ''
    return html_lib.escape(str(s), quote=True)


_BOOL_YES = frozenset({'true', 'yes', 'y', 't', '1'})
_BOOL_NO = frozenset({'false', 'no', 'n', 'f', '0'})


def _yes_no(s):
    low = s.strip().lower()
    if low in _BOOL_YES:
        return 'Yes'
    if low in _BOOL_NO:
        return 'No'
    return s


def _reserve_text(car):
    """Copart tells us whether the seller's reserve price has been reached."""
    raw = str(getattr(car, 'sellerReserveMet', '') or '').strip().lower()
    if raw in _BOOL_YES:
        return 'Met'
    if raw in _BOOL_NO:
        return 'Not met'
    return ''


def _money(v):
    amount = _to_float(str(v or '').lstrip('$'))
    return f'${amount:,.0f}' if amount > 0 else ''


def _code_text(s):
    """Provider status codes such as ``ON_APPROVAL`` -> ``On Approval``."""
    s = s.replace('_', ' ').strip()
    return s.title() if s.isupper() else s


def _fmt_date(v):
    if not v:
        return None
    if isinstance(v, datetime):
        dt = v
    else:
        try:
            dt = datetime.fromisoformat(str(v).strip().replace('Z', '+00:00'))
        except ValueError:
            return None
    return dt


def _date_text(dt):
    return f'{dt:%b} {dt.day}, {dt.year}' if dt else ''


def _section(heading, rows):
    rows = [(k, v) for k, v in rows if v]
    if not rows:
        return ''
    return (
        f'<section><h2>{_esc(heading)}</h2><dl>'
        + ''.join(f'<div><dt>{_esc(k)}</dt><dd>{_esc(v)}</dd></div>' for k, v in rows)
        + '</dl></section>'
    )


def _history_section(history):
    """Price timeline: the newest row of a sold lot is a last known price."""
    if not history:
        return ''
    rows = ''.join(
        ('<tr class="seo-history-latest">' if row['is_latest'] else '<tr>')
        + f'<td>{_esc(row["recorded_at_text"])}</td>'
        + f'<td>{_esc(_money(row["current_bid"]) or "-")}</td>'
        + f'<td>{_esc(_money(row["buy_now"]) or "-")}</td>'
        + f'<td>{_esc(row["label"])}</td></tr>'
        for row in history
    )
    return (
        '<section><h2>Price history</h2>'
        '<table><thead><tr><th>Observed at</th><th>Bid</th>'
        '<th>Buy now</th><th></th></tr></thead>'
        f'<tbody>{rows}</tbody></table>'
        '<p>Times shown in Libya local time (UTC+2).</p>'
        '</section>'
    )



def _auction_record_title(record):
    parts = [
        _first(record.lcy, record.Year),
        _nice(_first(record.mkn, record.Make)),
        _nice(_first(record.modelGroup, record.Model)),
        _nice(_first(record.Series)),
    ]
    return ' '.join(part for part in parts if part) or 'Vehicle listing'


def _auction_record_number(record):
    auction = str(record.auction or '').lower()
    stock_number = _first(record.StockNumber)
    lot_url = _first(record.lot_number)

    if auction == 'iaai' and stock_number:
        return stock_number

    match = re.search(r'/lot/(\d+)|/VehicleDetail/(\d+)', lot_url, re.I)
    if match:
        return match.group(1) or match.group(2)

    return stock_number or lot_url or str(record.pk)


def _auction_record_url(record):
    vin_part = quote(str(record.vin or ''), safe='')
    slug = str(record.slug or '')
    path = f'/car/{vin_part}/'
    if slug:
        path += f'{quote(slug, safe="")}/'
    return f'{path}?record_id={record.pk}'


def _auction_records_section(records, primary_record, current_record):
    """Render a crawlable primary listing and the full same-VIN lot history."""
    if len(records) < 2 or primary_record is None:
        return ''

    ordered_records = [primary_record] + [
        record for record in records if record.pk != primary_record.pk
    ]

    primary_sold = False  # The newest record is the only available listing.
    primary_status = 'Sold' if primary_sold else 'For sale'
    primary_status_class = 'sold' if primary_sold else 'live'
    primary_heading = 'Main available listing'
    primary_auction = {
        'copart': 'Copart',
        'iaai': 'IAAI',
    }.get(str(primary_record.auction or '').lower(),
          _first(primary_record.auction))
    primary_number = _auction_record_number(primary_record)
    primary_location = _first(
        primary_record.yn, primary_record.BranchName
    )
    primary_url = _auction_record_url(primary_record)

    rows = []
    for record in ordered_records:
        sold = record.pk != primary_record.pk
        status = 'Sold' if sold else 'For sale'
        status_class = 'sold' if sold else 'live'
        auction = {
            'copart': 'Copart',
            'iaai': 'IAAI',
        }.get(str(record.auction or '').lower(),
              _first(record.auction))
        number = _auction_record_number(record)
        location = _first(record.yn, record.BranchName)
        url = _auction_record_url(record)

        role_labels = []
        if record.pk == primary_record.pk:
            role_labels.append('Main listing')
        if record.pk == current_record.pk:
            role_labels.append('Selected record')
        role = ' · '.join(role_labels) or 'Auction history'
        row_classes = []
        if record.pk == primary_record.pk:
            row_classes.append('seo-record-primary')
        if record.pk == current_record.pk:
            row_classes.append('seo-record-selected')
        class_attr = (
            f' class="{_esc(" ".join(row_classes))}"'
            if row_classes else ''
        )

        rows.append(
            f'<tr{class_attr}>'
            f'<td>{_esc(auction)}</td>'
            f'<td>{_esc(number)}</td>'
            f'<td>{_esc(location or "-")}</td>'
            f'<td><span class="seo-status seo-status--{status_class}">'
            f'{_esc(status)}</span></td>'
            f'<td>{_esc(role)}</td>'
            f'<td><a class="seo-record-link" href="{_esc(url)}">'
            'View record</a></td>'
            '</tr>'
        )

    return (
        '<div class="seo-auction-records">'
        '<section class="seo-primary-listing">'
        f'<h2>{_esc(primary_heading)}</h2>'
        f'<p><strong>{_esc(_auction_record_title(primary_record))}</strong></p>'
        f'<p><span class="seo-status seo-status--{primary_status_class}">'
        f'{_esc(primary_status)}</span>'
        f' · {_esc(primary_auction)}'
        f' · Lot / stock {_esc(primary_number)}'
        f'{(" · " + _esc(primary_location)) if primary_location else ""}'
        '</p>'
        f'<p><a class="seo-record-link" href="{_esc(primary_url)}">'
        'Open main listing</a></p>'
        '</section>'
        '<section class="seo-auction-history">'
        f'<h2>Auction history ({len(records)} records)</h2>'
        '<p>Known auction records associated with this vehicle VIN, across '
        'Copart and IAAI.</p>'
        '<div class="seo-records-wrap">'
        '<table class="seo-records-table">'
        '<thead><tr><th>Auction</th><th>Lot / stock</th><th>Location</th>'
        '<th>Status</th><th>Record</th><th>Action</th></tr></thead>'
        f'<tbody>{"".join(rows)}</tbody>'
        '</table></div></section></div>'
    )


# Styles for the server-rendered detail block. It is visible until the React
# page has loaded the same lot (CarDetailPage removes it), so it doubles as
# the first-paint content for humans and as the crawlable page for bots.
_DETAIL_CSS = (
    '<style id="seo-detail-css">'
    '#seo-detail{max-width:72rem;margin:0 auto;padding:16px;'
    'font:15px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,Arial,sans-serif;color:#0f172a}'
    '#seo-detail h1{font-size:1.5rem;line-height:1.3;margin:0 0 .5rem}'
    '#seo-detail h2{font-size:1.125rem;margin:1.25rem 0 .5rem;padding-bottom:.25rem;'
    'border-bottom:1px solid #e2e8f0}'
    '#seo-detail p{margin:.5rem 0}'
    '#seo-detail dl{display:grid;grid-template-columns:repeat(auto-fill,minmax(280px,1fr));'
    'gap:4px 24px;margin:0}'
    '#seo-detail dl>div{display:flex;justify-content:space-between;gap:12px;'
    'padding:4px 0;border-bottom:1px dashed #e2e8f0}'
    '#seo-detail dt{color:#64748b}'
    '#seo-detail dd{margin:0;font-weight:600;text-align:right}'
    '#seo-detail .seo-gallery{display:flex;gap:8px;overflow-x:auto;margin:.75rem 0}'
    '#seo-detail .seo-gallery img{height:150px;width:auto;border-radius:6px;flex:0 0 auto}'
    '#seo-detail .seo-status{display:inline-block;padding:2px 10px;border-radius:999px;'
    'font-weight:700;font-size:13px;margin-right:8px}'
    '#seo-detail .seo-status--sold{background:#fee2e2;color:#991b1b}'
    '#seo-detail .seo-status--live{background:#dcfce7;color:#166534}'
    '#seo-detail table{border-collapse:collapse;width:100%;font-size:14px}'
    '#seo-detail th,#seo-detail td{text-align:left;padding:6px 8px;'
    'border-bottom:1px solid #e2e8f0}'
    '#seo-detail th{color:#64748b;font-weight:600}'
    '#seo-detail td{font-weight:600}'
    '#seo-detail tr.seo-history-latest td{background:#f8fafc}'
    '#seo-detail .seo-primary-listing{margin:1rem 0;padding:12px;'
    'border:1px solid #cbd5e1;border-radius:10px;background:#f8fafc}'
    '#seo-detail .seo-primary-listing h2{margin-top:0}'
    '#seo-detail .seo-primary-listing a,#seo-detail .seo-record-link{'
    'color:#1d4ed8;text-decoration:underline}'
    '#seo-detail .seo-records-wrap{width:100%;overflow-x:auto;'
    '-webkit-overflow-scrolling:touch}'
    '#seo-detail .seo-records-table{min-width:620px}'
    '#seo-detail tr.seo-record-primary td{background:#f0fdf4}'
    '#seo-detail tr.seo-record-selected td{'
    'box-shadow:inset 0 0 0 1px #93c5fd}'
    '</style>'
)


SSR_IMAGE_SLOTS = 8

SSR_FIELDS = (
    'vin', 'slug', 'auction', 'is_featured', 'lotSold', 'saleStatus',
    'auctionStatusDescription', 'slfg', 'LocationOffsiteSaleInd',
    # identity
    'lcy', 'mkn', 'modelGroup', 'lmg', 'ld', 'Year', 'Make', 'Model', 'Series',
    # body, colours, odometer
    'bstl', 'bodyStyleName', 'vehTypDesc', 'VehicleClass', 'InventoryType',
    'clr', 'ExteriorColor', 'InteriorColor', 'orr', 'ord', 'ODOValue',
    'ODOBrand', 'ODOUoM', 'CountryOfOrigin',
    # engine, drivetrain, operating condition
    'egn', 'EngineInformation', 'EngineSize', 'EngineInfo', 'DisplLiters',
    'cy', 'Cylinders', 'CylindersDesc', 'ft', 'FuelTypeDesc', 'tmtp',
    'Transmission', 'TransmissionDesc', 'drv', 'DriveLineTypeDesc',
    'hk', 'Keys', 'KeyFOB', 'lcd', 'StartsDesc', 'RunAndDrive',
    'CatalyticConverter', 'AirbagState',
    # damage and valuation
    'dd', 'sdd', 'PrimaryDamageDesc', 'SecondaryDamageDesc', 'LossTypeDesc',
    'rc', 'EstRepairCost', 'la', 'ActualCashValue', 'VehicleCondition',
    'VehicleGrade',
    # title
    'td', 'tgd', 'Title', 'TitleSaleDoc', 'TitleBrand', 'TitleCode',
    'TitleState', 'TitleStateName', 'TitleNotes', 'CertState',
    # sale
    'lot_number', 'StockNumber', 'hb', 'bnp', 'decimalHighBidAmount',
    'minimumBidAmount', 'startBid', 'buyNowAmount', 'timedAuctionInd',
    'timedAuctionCloseTime', 'ad', 'AuctionDateTime', 'scn', 'ProviderName',
    'Origin',
    # location
    'yn', 'BranchName', 'locCity', 'locState', 'City', 'State', 'Zip',
) + tuple(
    f'image{kind}{i}' for i in range(1, SSR_IMAGE_SLOTS + 1) for kind in ('H', 'L')
)


def _first(*values):
    """First value that is a real, non-placeholder string."""
    for v in values:
        if v is None:
            continue
        s = str(v).strip()
        if s and s.lower() not in ('none', 'nan', 'null'):
            return s
    return ''


def _nice(s):
    """Copart shouts ("FRONT END", "SALVAGE CERTIFICATE"); IAAI mostly does
    not. Title-case all-caps phrases but leave short codes (AWD, GAS) alone."""
    return s.title() if s.isupper() and len(s) > 3 else s


class CarDetail:
    """Provider-neutral view of a ``Car`` row for the server-rendered page.

    Copart and IAAI store the same facts under different columns (``dd`` vs
    ``PrimaryDamageDesc``, ``hk`` vs ``Keys``, ``ad`` vs ``AuctionDateTime``
    ...). Every attribute here picks the first populated source, so the page
    renders the same sections for both auctions and only shows what the
    provider actually supplied.
    """

    def __init__(self, car):
        self.car = car
        auction = (car.auction or '').lower()
        self.auction_name = {'copart': 'Copart', 'iaai': 'IAAI'}.get(auction, '')
        self.sold = bool(car.lotSold)

        self.year = _first(car.lcy, car.Year)
        self.make = _first(car.mkn, car.Make).title()
        self.model = _first(car.modelGroup, car.Model).title()
        self.trim = self._trim(car)
        self.name = re.sub(
            r'\s+', ' ', f'{self.year} {self.make} {self.model} {self.trim}'
        ).strip()

        self.body = _nice(_first(car.bstl, car.bodyStyleName))
        self.vehicle_type = _nice(_first(car.vehTypDesc, car.VehicleClass, car.InventoryType))
        self.color = _nice(_first(car.clr, car.ExteriorColor))
        self.interior_color = _nice(_first(car.InteriorColor))
        self.country = _first(car.CountryOfOrigin)

        self.odometer = int(_to_float(car.orr or car.ODOValue or 0))
        odo_unit = _first(car.ODOUoM) or 'mi'
        odo_brand = _first(car.ord, car.ODOBrand)
        self.odometer_text = ''
        if self.odometer:
            self.odometer_text = f'{self.odometer:,} {odo_unit}'
            if odo_brand:
                self.odometer_text += f' ({odo_brand.title()})'

        self.engine = _first(car.egn, car.EngineInformation, car.EngineSize, car.EngineInfo)
        self.displacement = _first(car.DisplLiters)
        if self.displacement and not self.displacement.upper().rstrip().endswith('L'):
            self.displacement += ' L'
        if not self.engine:
            self.engine = self.displacement
        self.cylinders = _first(car.cy, car.CylindersDesc, car.Cylinders)
        self.fuel = _nice(_first(car.ft, car.FuelTypeDesc))
        self.transmission = _nice(_first(car.tmtp, car.Transmission, car.TransmissionDesc))
        self.drive = _nice(_first(car.drv, car.DriveLineTypeDesc))
        self.keys = _yes_no(_first(car.hk, car.Keys))
        self.key_fob = _yes_no(_first(car.KeyFOB))
        self.condition = _nice(_first(car.lcd, car.StartsDesc))
        self.runs_drives = _yes_no(_first(car.RunAndDrive))
        self.catalytic = _first(car.CatalyticConverter)
        self.airbags = _first(car.AirbagState)

        self.primary_damage = _nice(_first(car.dd, car.PrimaryDamageDesc))
        self.secondary_damage = _nice(_first(car.sdd, car.SecondaryDamageDesc))
        self.loss_type = _first(car.LossTypeDesc)
        self.est_repair = _money(_first(car.rc, car.EstRepairCost))
        self.acv = _money(_first(car.la, car.ActualCashValue))
        self.vehicle_condition = _nice(_first(car.VehicleCondition))
        self.grade = _first(car.VehicleGrade)

        self.title_type = _nice(_first(car.td, car.TitleSaleDoc, car.Title))
        self.title_group = _nice(_first(car.tgd))
        self.title_brand = _nice(_first(car.TitleBrand))
        self.title_code = _first(car.TitleCode)
        self.title_state = _first(car.TitleStateName, car.TitleState)
        self.title_notes = _first(car.TitleNotes)
        self.cert_state = _first(car.CertState)

        seller = _first(car.ProviderName, car.scn)
        self.seller = '' if '*' in seller else seller
        self.seller_type = _first(car.Origin)

        # Copart rows store the whole lot URL in this column, e.g.
        # "https://www.copart.com/lot/91492905"; IAAI rows a VehicleDetail URL.
        lot_number = _first(car.lot_number)
        lot_digits = re.search(r'/lot/(\d+)|/VehicleDetail/(\d+)', lot_number)
        if lot_digits:
            lot_number = lot_digits.group(1) or lot_digits.group(2)
        self.lot_number = lot_number
        stock = _first(car.StockNumber)
        self.stock_number = stock if stock != self.lot_number else ''

        self.price, self.price_label = _get_current_price(car)
        if self.sold and self.price_label == 'Current bid':
            self.price_label = 'Final bid'
        self.buy_now = _money(_first(car.buyTodayBid, car.bnp, car.buyNowAmount))
        self.reserve_met = _reserve_text(car)
        self.minimum_bid = _money(car.minimumBidAmount)
        self.start_bid = _money(car.startBid)
        self.auction_date = _fmt_date(car.ad or car.AuctionDateTime)
        self.timed_close = _fmt_date(car.timedAuctionCloseTime) if car.timedAuctionInd else None
        status = _first(car.saleStatus, car.auctionStatusDescription)
        if self.sold:
            self.sale_status = 'Sold'
        elif status:
            self.sale_status = _code_text(status)
        else:
            self.sale_status = 'Live auction'

        self.location = _first(car.yn, car.BranchName)
        city = _first(car.locCity, car.City)
        state = _first(car.locState, car.State)
        self.city_state = ', '.join(p for p in (city, state) if p)
        zip_code = _first(car.Zip)
        if self.city_state and zip_code:
            self.city_state += f' {zip_code}'
        self.sub_lot = car.is_sub_lot

        self.images = []
        for i in range(1, SSR_IMAGE_SLOTS + 1):
            u = _first(getattr(car, f'imageH{i}'), getattr(car, f'imageL{i}'))
            if u:
                self.images.append(u)

        self.price_history = price_history(car)

        self.summary = self._summary()

    @staticmethod
    def _trim(car):
        series = _first(car.Series)
        if series:
            return series.title() if len(series) > 3 else series
        # Copart's lot description is "<year> <make> <model group> <trim>";
        # whatever follows the tokens we already know is the trim.
        ld = _first(car.ld).upper().split()
        known = f'{_first(car.lcy)} {_first(car.mkn)} {_first(car.lmg, car.modelGroup)}'.upper().split()
        if not ld or len(ld) <= len(known) or ld[:len(known)] != known:
            return ''
        trim = ' '.join(ld[len(known):])
        return trim.title() if len(trim) > 3 else trim

    def _summary(self):
        if not self.name:
            return ''
        where = f' at {self.location}' if self.location else ''
        via = f' on {self.auction_name}' if self.auction_name else ''
        sentences = [
            f'{"Sold" if self.sold else "Listed"}{via}{where}: {self.name}'
            + (f' ({self.body.lower()})' if self.body else '') + '.'
        ]
        if self.odometer_text:
            sentences.append(f'Odometer reads {self.odometer_text}.')
        if self.primary_damage:
            dmg = f'Primary damage {self.primary_damage}'
            if self.secondary_damage:
                dmg += f', secondary damage {self.secondary_damage}'
            if self.loss_type:
                dmg += f' ({self.loss_type} loss)'
            sentences.append(dmg + '.')
        if self.condition or self.runs_drives:
            cond = self.condition
            if self.runs_drives == 'Yes':
                cond = f'{cond}, runs and drives' if cond else 'Runs and drives'
            sentences.append(cond.capitalize() + '.')
        title = self.title_type or self.title_group
        if title:
            sentences.append(f'Title: {title}' + (f' ({self.title_state})' if self.title_state else '') + '.')
        if self.price > 0 and self.price_label:
            sentences.append(f'{self.price_label} ${int(self.price):,}.')
        if self.sold:
            sentences.append('This lot has been sold; the listing is kept as an auction record.')
        elif self.auction_date:
            sentences.append(f'Auction date {_date_text(self.auction_date)}.')
        return ' '.join(sentences)

    def sections(self):
        price_text = f'${int(self.price):,}' if self.price > 0 and self.price_label else ''
        return [
            ('Car details', [
                ('VIN', self.car.vin),
                ('Year', self.year),
                ('Make', self.make),
                ('Model', self.model),
                ('Trim / series', self.trim),
                ('Body style', self.body),
                ('Vehicle type', self.vehicle_type),
                ('Exterior color', self.color),
                ('Interior color', self.interior_color),
                ('Odometer', self.odometer_text),
                ('Country of origin', self.country),
            ]),
            ('Engine & drivetrain', [
                ('Engine', self.engine),
                ('Displacement', self.displacement if self.displacement != self.engine else ''),
                ('Cylinders', self.cylinders),
                ('Fuel type', self.fuel),
                ('Transmission', self.transmission),
                ('Drivetrain', self.drive),
            ]),
            ('Damage & condition', [
                ('Primary damage', self.primary_damage),
                ('Secondary damage', self.secondary_damage),
                ('Loss type', self.loss_type),
                ('Condition', self.condition),
                ('Runs & drives', self.runs_drives),
                ('Keys', self.keys),
                ('Key fob', self.key_fob),
                ('Airbags', self.airbags),
                ('Catalytic converter', self.catalytic),
                ('Vehicle condition', self.vehicle_condition),
                ('Grade', self.grade),
                ('Est. repair cost', self.est_repair),
                ('Actual cash value', self.acv),
            ]),
            ('Title & documents', [
                ('Title type', self.title_type),
                ('Title group', self.title_group if self.title_group != self.title_type else ''),
                ('Title brand', self.title_brand),
                ('Title code', self.title_code),
                ('Title state', self.title_state),
                ('Certificate state', self.cert_state),
                ('Title notes', self.title_notes),
            ]),
            ('Auction & sale', [
                ('Auction', self.auction_name),
                ('Lot number', self.lot_number),
                ('Stock number', self.stock_number),
                ('Sale status', self.sale_status),
                ('Seller reserve', self.reserve_met),
                ('Auction date', _date_text(self.auction_date)),
                ('Timed auction closes', _date_text(self.timed_close)),
                (self.price_label or 'Price', price_text),
                ('Buy now', self.buy_now),
                ('Minimum bid', self.minimum_bid),
                ('Starting bid', self.start_bid),
                ('Seller', self.seller),
                ('Seller type', self.seller_type),
            ]),
            ('Location & pickup', [
                ('Auction yard', self.location),
                ('City / state', self.city_state),
                ('Sub-lot / offsite location', 'Yes - extra inland pickup fee applies' if self.sub_lot else ''),
            ]),
        ]

    def render_html(self, title_text, auction_records=None, primary_record=None):
        status_cls = 'sold' if self.sold else 'live'
        status_text = (
            f'Sold at {self.auction_name}' if self.sold else f'For sale at {self.auction_name}'
        ).strip()
        gallery = ''
        if self.images:
            gallery = '<div class="seo-gallery">' + ''.join(
                f'<img src="{_esc(u)}" alt="{_esc(f"{self.name} - photo {i}")}"'
                + (' loading="lazy"' if i > 1 else '') + '/>'
                for i, u in enumerate(self.images, start=1)
            ) + '</div>'
        body = _auction_records_section(
            auction_records or [], primary_record, self.car
        )
        body += ''.join(_section(h, rows) for h, rows in self.sections())
        body += _history_section(self.price_history)
        return (
            f'{_DETAIL_CSS}<article id="seo-detail" data-vin="{_esc(self.car.vin)}">'
            f'<h1>{_esc(title_text)}</h1>'
            f'<p><span class="seo-status seo-status--{status_cls}">{_esc(status_text)}</span>'
            f'<span>VIN {_esc(self.car.vin)}</span></p>'
            f'<p>{_esc(self.summary)}</p>'
            f'{gallery}{body}</article>'
        )


def car_seo_view(request, vin, slug=''):
    html = _read_index_html()
    if not html:
        return HttpResponse('Not available', status=503)

    # A record_id selector distinguishes relisted lots sharing VIN + slug.
    cars_for_vin = Car.objects.filter(vin=vin)
    record_id = (request.GET.get('record_id') or '').strip()
    selected_by_id = False
    car = None

    if record_id.isdigit() and slug:
        car = (
            cars_for_vin.filter(pk=int(record_id), slug=slug)
            .only(*SSR_FIELDS)
            .first()
        )
        selected_by_id = car is not None

    # Legacy links without a valid selector resolve deterministically.
    if not car and slug:
        car = (
            cars_for_vin.filter(slug=slug)
            .only(*SSR_FIELDS)
            .order_by('-created_at', '-id')
            .first()
        )

    if not car:
        car = (
            cars_for_vin.only(*SSR_FIELDS)
            .order_by('-created_at', '-id')
            .first()
        )

    if not car:
        # Serve the SPA shell (React Router renders its own 404 UI) but with a
        # real 404 status + noindex, so search engines drop the URL instead of
        # reporting it as a soft 404.
        response = HttpResponse(html, status=404)
        response['Content-Type'] = 'text/html; charset=utf-8'
        response['X-Robots-Tag'] = 'noindex, follow'
        response['Cache-Control'] = 'public, max-age=3600'
        return response

    # Collapse duplicate URLs for the same lot: the route accepts any slug and
    # an optional trailing slash, so /car/<vin>/<anything> and
    # /car/<vin>/<slug> (no slash) all served 200 with identical content.
    # Redirect everything to the one canonical form.
    if car.slug and (slug != car.slug or vin != car.vin or not request.path.endswith('/')):
        target = f'/car/{car.vin}/{car.slug}/'
        if selected_by_id:
            target += f'?record_id={car.pk}'
        return HttpResponsePermanentRedirect(target)

    # Iter6: log SSR view (covers direct /car/<vin>/<slug>/ hits, including
    # bots that don't execute JS to call /root/api/<vin>/<slug>/ later).
    # Cache dedupe in _log_car_view prevents double-counting.
    _log_car_view(request, car)

    d = CarDetail(car)
    year, make, model, location = d.year, d.make, d.model, d.location
    odometer = d.odometer
    price, price_label = d.price, d.price_label
    body, color, interior_color = d.body, d.color, d.interior_color
    transmission, engine, fuel, drive = d.transmission, d.engine, d.fuel, d.drive
    primary_damage, title_brand = d.primary_damage, d.title_brand
    sold = d.sold

    db_slug = car.slug or slug
    canonical = f"{SITE_URL}/car/{vin}/{db_slug}/"

    sale_word = 'Sold' if sold else 'for sale'
    title_text = f"{d.name} {sale_word} - {location} | Albayan Auction"
    title_text = re.sub(r'\s+', ' ', title_text).strip(' -|')

    desc_parts = [d.name, 'Sold' if sold else '']
    if odometer:
        desc_parts.append(f"{int(odometer):,} mi")
    if location:
        desc_parts.append(location)
    if price > 0 and price_label:
        desc_parts.append(f"{price_label} ${int(price):,}")
    if primary_damage:
        desc_parts.append(f"{primary_damage} damage")
    if title_brand:
        desc_parts.append(title_brand)
    if transmission:
        desc_parts.append(transmission)

    tail = (
        "Auction history and specs from Copart/IAAI." if sold
        else "Buy and export from Copart/IAAI to Libya."
    )
    description = " - ".join(p for p in desc_parts if p)
    # Keep the meta description concise (~160 chars) while always ending with
    # the export call-to-action.
    while len(desc_parts) > 1 and len(description) + 3 + len(tail) > 160:
        desc_parts.pop()
        description = " - ".join(p for p in desc_parts if p)
    desc_parts.append(tail)
    description = " - ".join(p for p in desc_parts if p)

    images = d.images

    engine_spec = None
    if engine or d.cylinders or d.displacement:
        engine_spec = {
            "@type": "EngineSpecification",
            "name": engine or None,
            "engineDisplacement": d.displacement or None,
            "fuelType": fuel or None,
        }
        engine_spec = {k: v for k, v in engine_spec.items() if v}
    damages = ', '.join(p for p in (primary_damage, d.secondary_damage) if p)
    jsonld = {
        "@context": "https://schema.org/",
        "@type": "Vehicle",
        "name": title_text,
        "description": d.summary or description,
        "sku": d.lot_number or None,
        "vehicleIdentificationNumber": vin,
        "modelDate": str(year) if year else None,
        "manufacturer": make or None,
        "brand": {"@type": "Brand", "name": make} if make else None,
        "model": model or None,
        "vehicleModelDate": str(year) if year else None,
        "vehicleConfiguration": d.trim or body or None,
        "bodyType": body or None,
        "color": color or None,
        "vehicleInteriorColor": interior_color or None,
        "vehicleTransmission": transmission or None,
        "fuelType": fuel or None,
        "driveWheelConfiguration": drive or None,
        "vehicleEngine": engine_spec,
        "knownVehicleDamages": damages or None,
        "itemCondition": (
            "https://schema.org/DamagedCondition" if damages
            else "https://schema.org/UsedCondition"
        ),
        "url": canonical,
        "image": images or None,
    }
    if odometer:
        jsonld["mileageFromOdometer"] = {"@type": "QuantitativeValue", "value": int(odometer), "unitCode": "SMI"}
    if price > 0 or sold:
        jsonld["offers"] = {
            "@type": "Offer",
            "priceCurrency": "USD",
            "price": str(int(price)) if price > 0 else None,
            "availability": (
                "https://schema.org/SoldOut" if sold
                else "https://schema.org/InStock"
            ),
            "url": canonical,
            "seller": {
                "@type": "Organization",
                "name": d.auction_name or "Auto Auction",
            }
        }
        jsonld["offers"] = {k: v for k, v in jsonld["offers"].items() if v}
    jsonld = {k: v for k, v in jsonld.items() if v not in (None, '', [])}
    jsonld_str = json.dumps(jsonld, ensure_ascii=False)

    new_title = f"<title>{_esc(title_text)}</title>"
    new_meta_desc = f'<meta name="description" content="{_esc(description)}"/>'
    canonical_link = f'<link rel="canonical" href="{_esc(canonical)}"/>'

    og_parts = [
        f'<meta property="og:title" content="{_esc(title_text)}"/>',
        f'<meta property="og:description" content="{_esc(description)}"/>',
        f'<meta property="og:url" content="{_esc(canonical)}"/>',
        '<meta property="og:type" content="product"/>',
        f'<meta name="twitter:card" content="summary_large_image"/>',
        f'<meta name="twitter:title" content="{_esc(title_text)}"/>',
        f'<meta name="twitter:description" content="{_esc(description)}"/>',
    ]
    if images:
        og_parts.append(f'<meta property="og:image" content="{_esc(images[0])}"/>')
        og_parts.append(f'<meta name="twitter:image" content="{_esc(images[0])}"/>')
    og_block = ''.join(og_parts)

    jsonld_script = f'<script type="application/ld+json">{jsonld_str}</script>'

    # Breadcrumbs up into the /inventory/ hubs (cars.hub_views). These are the
    # detail page's only outgoing internal links, and the hub pages are the
    # only ones linking back down, so the pair is what keeps these URLs out of
    # "Discovered - currently not indexed".
    crumbs = [('Inventory', '/inventory/')]
    make_slug = slugify(make)
    if make_slug:
        crumbs.append((make, f'/inventory/{make_slug}/'))
        model_slug = slugify(model)
        if model_slug:
            crumbs.append((model, f'/inventory/{make_slug}/{model_slug}/'))
    crumb_nav = (
        '<nav id="seo-breadcrumbs" style="font:13px/1.4 system-ui,-apple-system,'
        '\'Segoe UI\',Roboto,Arial,sans-serif;color:#64748b;padding:8px 16px">'
        + ' \u203a '.join(
            f'<a href="{_esc(url)}" style="color:#2563eb;text-decoration:none">'
            f'{_esc(label)}</a>' for label, url in crumbs)
        + '</nav>'
    )
    crumb_jsonld = {
        "@context": "https://schema.org",
        "@type": "BreadcrumbList",
        "itemListElement": [
            {"@type": "ListItem", "position": i, "name": label,
             "item": SITE_URL + url}
            for i, (label, url) in enumerate(crumbs, start=1)
        ] + [
            {"@type": "ListItem", "position": len(crumbs) + 1,
             "name": title_text, "item": canonical}
        ],
    }
    jsonld_script += (
        '<script type="application/ld+json">'
        + json.dumps(crumb_jsonld, ensure_ascii=False)
        + '</script>'
    )

    # A VIN may have several Copart/IAAI records. Prefer the newest
    # unsold record as the main listing; if all are sold, use the newest.
    auction_records = list(
        Car.objects.filter(vin=car.vin)
        .only(
            'id', 'vin', 'slug', 'auction', 'lot_number', 'StockNumber',
            'lotSold', 'created_at', 'yn', 'BranchName', 'lcy', 'Year',
            'mkn', 'Make', 'modelGroup', 'Model', 'Series',
        )
        .order_by('-created_at', '-id')
    )
    primary_record = auction_records[0] if auction_records else car
    detail_block = d.render_html(
        title_text,
        auction_records=auction_records,
        primary_record=primary_record,
    )

    out = re.sub(r'<title>[^<]*</title>', new_title, html, count=1)
    if re.search(r'<meta\s+name="description"[^>]*/?>', out):
        out = re.sub(r'<meta\s+name="description"[^>]*/?>', new_meta_desc, out, count=1)
    else:
        out = out.replace('<head>', f'<head>{new_meta_desc}', 1)

    head_inject = canonical_link + og_block + jsonld_script
    out = out.replace('</head>', f'{head_inject}</head>', 1)

    # The detail block is real page content (not <noscript>): Google renders
    # JS and ignores <noscript>, and it also gives visitors a first paint
    # before the React bundle and the API round-trip finish. It sits after the
    # React root so it never shifts the hydrated UI, and CarDetailPage removes
    # it once the same lot has loaded client-side.
    out = re.sub(r'<noscript>[^<]*JavaScript[^<]*</noscript>', '', out, count=1)
    if re.search(r'<div id="root"></div>', out):
        out = re.sub(r'(<div id="root"></div>)', lambda m: m.group(1) + detail_block, out, count=1)
    else:
        out = out.replace('</body>', f'{detail_block}</body>', 1)

    # Staff-only widget: inline 'Mark as featured' control. Server-rendered
    # as a static banner right after <body> so mobile users see it pinned at
    # the very top of the page (no scroll-follow). A tiny inline script
    # below moves it next to the React-rendered <h1> on desktop so it sits
    # beside the car name instead of stacking above. Anonymous / non-staff
    # visitors get nothing extra.
    out = re.sub(r'(<body[^>]*>)', r'\1' + crumb_nav, out, count=1)

    staff_widget = _staff_feature_widget(request, vin, bool(getattr(car, 'is_featured', False)))
    if staff_widget:
        out = re.sub(r'(<body[^>]*>)', r'\1' + staff_widget, out, count=1)
        # The reposition script must run AFTER the React bundle script tag is
        # parsed (so the page has been hydrated by the time we poll for h1).
        # Putting it just before </body> guarantees that ordering.
        if '</body>' in out:
            out = out.replace('</body>', f'{_STAFF_WIDGET_JS}</body>', 1)
        else:
            out = out + _STAFF_WIDGET_JS

    # The public "Order Carfax report" call-to-action is rendered inside the
    # React car-detail page (see carhisto-react CarDetailPage) so it appears on
    # client-side navigation too, not only on a full server load.

    response = HttpResponse(out)
    response['Content-Type'] = 'text/html; charset=utf-8'
    if staff_widget:
        # Page now contains a per-user CSRF token and toggle UI; do NOT let
        # Cloudflare/edge caches serve it to other visitors.
        response['Cache-Control'] = 'private, no-store'
        response['Vary'] = 'Cookie'
    else:
        # Public vehicle HTML must be revalidated before browser reuse.
        response['Cache-Control'] = 'public, no-cache, must-revalidate'
    response['X-Robots-Tag'] = (
        'index, follow' if is_indexable(car) else 'noindex, follow'
    )
    return response


# Paths React Router renders as real pages (see carhisto-react AppRoutes.js).
# Everything else falls through to its "*" route, which renders NotFoundPage.
SPA_ROUTES = frozenset({
    '/search',
    '/advanced-search',
    '/search-test',
    '/legal-disclaimer',
    '/fair-use',
})


def spa_fallback_view(request):
    """Serve the React shell, with a 404 status for paths that have no route.

    Returning 200 for every unknown path makes Google report the SPA shell as a
    soft 404 and keeps dead URLs in the index, so unmatched paths get a real
    404 plus ``noindex`` while still rendering React's NotFoundPage.
    """
    html = _read_index_html()
    if not html:
        return HttpResponse('Not available', status=503)

    path = request.path.rstrip('/') or '/'
    known = path == '/' or path in SPA_ROUTES
    response = HttpResponse(html, status=200 if known else 404)
    response['Content-Type'] = 'text/html; charset=utf-8'
    if known:
        response['Cache-Control'] = 'public, max-age=300'
    else:
        response['X-Robots-Tag'] = 'noindex, follow'
        response['Cache-Control'] = 'public, max-age=3600'
    return response


def is_indexable(car):
    """Whether a car detail page should be offered to search engines.

    Sold lots stay indexable - the page renders them as sold and keeps the
    auction record. Only rows with no identifiable vehicle (an empty scrape
    with neither a make nor a model) are excluded, so the sitemap and the
    ``X-Robots-Tag`` header agree.
    """
    return bool(car.mkn or car.Make or car.modelGroup or car.Model)


_STAFF_WIDGET_CSS = (
    '<style id="staff-feature-widget-css">'
    '#staff-feature-widget{box-sizing:border-box;display:flex;align-items:center;'
    'gap:10px;flex-wrap:wrap;background:#fff;border:1px solid #e2e8f0;'
    'border-radius:10px;padding:8px 12px;margin:12px 16px;'
    'box-shadow:0 2px 8px rgba(15,23,42,.06);'
    'font:13px/1.4 system-ui,-apple-system,"Segoe UI",Roboto,Arial,sans-serif;'
    'color:#0f172a}'
    '#staff-feature-widget__row{display:flex;align-items:center;justify-content:space-between;'
    'gap:12px;flex-wrap:wrap;margin-top:1rem}'
    '#staff-feature-widget__row > h1{margin-top:0 !important}'
    '#staff-feature-widget.is-inline{margin:0;flex:0 0 auto}'
    '</style>'
)

# Pure-JS reposition: on viewports >= 768px we move the widget next to the
# React-rendered <h1> so it sits beside the car name. On smaller viewports
# it stays where the server placed it (a static banner at the top).
_STAFF_WIDGET_JS = (
    '<script id="staff-feature-widget-js">'
    '(function(){'
    'try{'
    'if(window.matchMedia && !window.matchMedia("(min-width:768px)").matches)return;'
    'var tries=0;'
    'function mv(){'
    'var w=document.getElementById("staff-feature-widget");'
    'if(!w)return false;'
    'if(w.dataset.moved==="1")return true;'
    'var h1=document.querySelector("main h1, #root h1, h1");'
    'if(!h1||!h1.parentNode)return false;'
    'var row=document.createElement("div");'
    'row.id="staff-feature-widget__row";'
    'h1.parentNode.insertBefore(row,h1);'
    'row.appendChild(h1);'
    'w.classList.add("is-inline");'
    'row.appendChild(w);'
    'w.dataset.moved="1";'
    'return true;'
    '}'
    'if(mv())return;'
    'var iv=setInterval(function(){if(mv()||++tries>80)clearInterval(iv);},100);'
    '}catch(e){}'
    '})();'
    '</script>'
)


def _staff_feature_widget(request, vin, is_featured):
    """Return HTML for the inline 'Mark as featured' control, or '' for
    non-staff visitors.

    The widget renders as a normal block-level element at the very top of
    <body> (no `position: fixed`) so it does not move while the user
    scrolls. On viewports >= 768px a small inline script moves the widget
    next to the React-rendered <h1> so it sits beside the car name; on
    narrower viewports it stays as a static banner above the React UI.
    """
    user = getattr(request, 'user', None)
    if not (user is not None and user.is_authenticated and user.is_staff):
        return ''
    from django.middleware.csrf import get_token
    csrf_token = get_token(request)
    current_url = request.get_full_path()

    if is_featured:
        badge_text = '★ Featured'
        badge_bg = '#fef3c7'
        badge_border = '#f59e0b'
        badge_color = '#78350f'
        button_label = 'Unmark featured'
    else:
        badge_text = '☆ Not featured'
        badge_bg = '#f1f5f9'
        badge_border = '#cbd5e1'
        badge_color = '#0f172a'
        button_label = 'Mark as featured'
    button_bg = '#0f172a'

    safe_vin = _esc(vin)
    safe_csrf = _esc(csrf_token)
    safe_next = _esc(current_url)
    return (
        f'{_STAFF_WIDGET_CSS}'
        f'<div id="staff-feature-widget" data-vin="{safe_vin}">'
        f'<span style="color:#64748b;font-size:11px;text-transform:uppercase;'
        f'letter-spacing:.06em;font-weight:600">Staff</span>'
        f'<span style="background:{badge_bg};border:1px solid {badge_border};'
        f'color:{badge_color};padding:3px 10px;border-radius:999px;'
        f'font-weight:700;font-size:12px;white-space:nowrap">{badge_text}</span>'
        f'<form method="POST" action="/root/cars/{safe_vin}/toggle-featured/" '
        f'style="margin:0;display:inline-flex">'
        f'<input type="hidden" name="csrfmiddlewaretoken" value="{safe_csrf}">'
        f'<input type="hidden" name="next" value="{safe_next}">'
        f'<button type="submit" style="background:{button_bg};color:#fff;'
        f'border:0;padding:6px 12px;border-radius:6px;cursor:pointer;'
        f'font-weight:600;font-size:12px;white-space:nowrap">{_esc(button_label)}</button>'
        f'</form>'
        f'</div>'
    )
