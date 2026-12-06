import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import Slider from 'react-slick';
import { Truck, Ship, DollarSign } from 'lucide-react';
import 'slick-carousel/slick/slick.css';
import 'slick-carousel/slick/slick-theme.css';

import shipFees from '../data/ship_fees.json';
import { getCars, recordBidCalculatorEvent } from '../api';
import VehicleCard from '../VehicleCard';
import { getCurrentBid, getBuyNow, getReserveStatus, isTimedAuction, getStartBid } from '../utils/bid';
import { useTimeLeft } from '../utils/useTimeLeft';

// --- Constants ---
const portStateMap = {
  Savannah: 'GA',
  Texas: 'TX',
  California: 'CA',
  Seattle: 'WA',
  'New York': 'NY',
  Baltimore: 'MD',
};

const getStateCode = (portName) =>
  Object.entries(portStateMap).find(([key]) => portName.includes(key))?.[1] || '';

const copartBrackets = [
  { max: 99.99, fee: 146 }, { max: 199.99, fee: 220 }, { max: 299.99, fee: 255 },
  { max: 349.99, fee: 280 }, { max: 399.99, fee: 295 }, { max: 449.99, fee: 320 },
  { max: 499.99, fee: 330 }, { max: 549.99, fee: 355 }, { max: 599.99, fee: 365 },
  { max: 699.99, fee: 380 }, { max: 799.99, fee: 405 }, { max: 899.99, fee: 425 },
  { max: 999.99, fee: 440 }, { max: 1199.99, fee: 480 }, { max: 1299.99, fee: 500 },
  { max: 1399.99, fee: 515 }, { max: 1499.99, fee: 530 }, { max: 1599.99, fee: 555 },
  { max: 1699.99, fee: 570 }, { max: 1799.99, fee: 590 }, { max: 1999.99, fee: 610 },
  { max: 2399.99, fee: 645 }, { max: 2499.99, fee: 680 }, { max: 2999.99, fee: 715 },
  { max: 3499.99, fee: 760 }, { max: 3999.99, fee: 810 }, { max: 4499.99, fee: 870 },
  { max: 4999.99, fee: 895 }, { max: 5499.99, fee: 920 }, { max: 5999.99, fee: 945 },
  { max: 6499.99, fee: 990 }, { max: 6999.99, fee: 1010 }, { max: 7499.99, fee: 1045 },
  { max: 7999.99, fee: 1065 }, { max: 8499.99, fee: 1105 }, { max: 8999.99, fee: 1125 },
  { max: 9499.99, fee: 1125 }, { max: 9999.99, fee: 1125 }, { max: 11499.99, fee: 1155 },
  { max: 11999.99, fee: 1165 }, { max: 12499.99, fee: 1180 }, { max: 14999.99, fee: 1195 },
];

const iaaiBuyerBrackets = [
  { max: 49.99, fee: 1 },
  { max: 99.99, fee: 1 },
  { max: 199.99, fee: 25 },
  { max: 299.99, fee: 60 },
  { max: 349.99, fee: 85 },
  { max: 399.99, fee: 100 },
  { max: 449.99, fee: 125 },
  { max: 499.99, fee: 135 },
  { max: 549.99, fee: 145 },
  { max: 599.99, fee: 155 },
  { max: 699.99, fee: 170 },
  { max: 799.99, fee: 195 },
  { max: 899.99, fee: 215 },
  { max: 999.99, fee: 230 },
  { max: 1199.99, fee: 250 },
  { max: 1299.99, fee: 270 },
  { max: 1399.99, fee: 285 },
  { max: 1499.99, fee: 300 },
  { max: 1599.99, fee: 315 },
  { max: 1699.99, fee: 330 },
  { max: 1799.99, fee: 350 },
  { max: 1999.99, fee: 370 },
  { max: 2399.99, fee: 390 },
  { max: 2499.99, fee: 425 },
  { max: 2999.99, fee: 460 },
  { max: 3499.99, fee: 505 },
  { max: 3999.99, fee: 555 },
  { max: 4499.99, fee: 600 },
  { max: 4999.99, fee: 650 },
  { max: 5499.99, fee: 650 },
  { max: 5999.99, fee: 675 },
  { max: 6499.99, fee: 700 },
  { max: 6999.99, fee: 700 },
  { max: 7499.99, fee: 755 },
  { max: 7999.99, fee: 755 },
  { max: 8499.99, fee: 820 },
  { max: 9999.99, fee: 820 },
  { max: 14999.99, fee: 850 }
];

const iaaiLiveBidBrackets = [
  { max: 99.99, fee: 0 },
  { max: 499.99, fee: 50 },
  { max: 999.99, fee: 65 },
  { max: 1499.99, fee: 85 },
  { max: 1999.99, fee: 95 },
  { max: 3999.99, fee: 110 },
  { max: 5999.99, fee: 125 },
  { max: 7999.99, fee: 145 },
  { max: Infinity, fee: 160 }
];

const getBracketFee = (num, brackets) => {
  for (const { max, fee } of brackets) {
    if (num <= max) return fee;
  }
  return 0;
};


const calculateAuctionFee = (num, auction) => {
  if (!num || num <= 0) return 0;

  if (auction === 'Iaai') {
    // IAAI High Volume account:
    // $15,000 and above = 6% total fees
    if (num >= 15000) {
      return num * 0.06;
    }

    const buyerFee = getBracketFee(num, iaaiBuyerBrackets);
    const liveBidFee = getBracketFee(num, iaaiLiveBidBrackets);

    return buyerFee + liveBidFee + 105 + 15 + 20;
  }

  for (const { max, fee } of copartBrackets) {
    if (num <= max) return fee;
  }

  return 310 + num * 0.06;
};


const bodyStyles = [
  { label: 'Sedan', value: 'SEDAN' },
  { label: 'SUV', value: 'SUV' },
  { label: 'Pickup', value: 'PICKUP' },
  { label: 'Oversized Pickup', value: 'OVERSIZED PICKUP' },
  { label: 'Motor cycle', value: 'MOTORCYCLE' },
];


const SHIPPING_PREVIEW_LIFTED_PICKUP_IMAGE = 'https://offroadarmor.com/wp-content/uploads/2023/03/toyota-16-tundra-white-fd-studio-773n2_1.jpg';

// Images are limited to the staff-only preview. The standard pickup photo is
// the exact 2000-2006 Tundra image supplied by the site owner.
const SHIPPING_PREVIEW_BODY_STYLES = [
  { value: 'SEDAN', image: '/assets/shipping/sedan-medium.webp', alt: 'Sedan / medium SUV' },
  { value: 'SUV', image: '/assets/shipping/large-suv.webp', alt: 'Large SUV' },
  { value: 'PICKUP', image: 'https://www.0-60specs.com/storage/photos-resized/tests/toyota-tundra-limited-trd-access-cab-62-ft-bed-2002.webp', alt: 'Toyota Tundra 2002 access cab', external: true },
  { value: 'OVERSIZED PICKUP', image: '/assets/shipping/oversized-pickup.webp', alt: 'Oversized pickup' },
  { value: 'MOTORCYCLE', image: '/assets/shipping/motorcycle.webp', alt: 'Motorcycle' },
];

const VALID_BODY_STYLES = bodyStyles.map((b) => b.value);

const normalizeBodyStyle = (raw) => {
  if (!raw) return 'SEDAN';
  const upper = String(raw).toUpperCase();
  return VALID_BODY_STYLES.includes(upper) ? upper : 'SEDAN';
};

// --- Lot URL whitelist ---
const SAFE_LOT_HOSTS = new Set([
  'copart.com',
  'www.copart.com',
  'iaai.com',
  'www.iaai.com',
]);

const sanitizeLotLink = (raw) => {
  if (!raw) return null;
  let urlString = String(raw).trim();
  if (!/^https?:\/\//i.test(urlString)) return null;
  try {
    const url = new URL(urlString);
    if (url.protocol !== 'https:' && url.protocol !== 'http:') return null;
    if (!SAFE_LOT_HOSTS.has(url.hostname)) return null;
    return url.toString();
  } catch (e) {
    return null;
  }
};

// --- Yard normalization ---
const normalizeYardName = (ynRaw) => {
  if (!ynRaw) return null;
  const logisticsKeys = Object.keys(shipFees.logistics);
  const target = ynRaw.toUpperCase().replace(/\s+/g, '');
  // 1. Exact full-key match (state + city)
  for (const key of logisticsKeys) {
    if (key.toUpperCase().replace(/\s+/g, '') === target) return key;
  }
  // 2. Exact city-suffix match only (no substring fallthrough — prevents
  //    "ARLINGTON" matching "EARLINGTON" etc.)
  const suffix = ynRaw.split(' - ')[1]?.trim().toUpperCase().replace(/\s+/g, '');
  if (!suffix) return null;
  for (const key of logisticsKeys) {
    const keySuffix = key.split(' - ')[1]?.trim().toUpperCase().replace(/\s+/g, '');
    if (keySuffix === suffix) return key;
  }
  return null;
};


// Preview-only IAAI yard normalization. Preserve an existing state suffix
// (even if BranchState conflicts); otherwise append a valid two-letter state.
const resolvePreviewShippingYard = (car) => {
  const raw = (car?.yn && String(car.yn).trim()) || car?.BranchName || '';
  const branch = String(raw).trim();
  if (!branch) return null;
  if (String(car?.auction || '').toLowerCase() === 'copart') return branch;
  if (/\([A-Z]{2}\)\s*$/i.test(branch)) return branch;
  const state = String(car?.BranchState ?? '').trim().toUpperCase();
  return /^[A-Z]{2}$/.test(state) ? `${branch} (${state})` : branch;
};

// Apply the owner's loading rules to known models in the private preview.
// Unknown models continue to use the source body-style value or Sedan default.
const resolvePreviewDefaultBodyStyle = (car) => {
  const vehicle = `${car?.Make || car?.mkn || ''} ${car?.Model || car?.modelGroup || car?.model || ''}`.toUpperCase();
  if (/\bTUNDRA\b/.test(vehicle)) {
    const year = Number(car?.Year ?? car?.lcy);
    if (year >= 2000 && year <= 2006) return 'PICKUP';
    if (year >= 2007) return 'OVERSIZED PICKUP';
  }
  if (/\b(SPORTAGE|SORENTO|SANTA FE|FORTE|AVALON)\b/.test(vehicle)) return 'SEDAN';
  if (/\b(TAHOE|SUBURBAN|EXPLORER|EXPEDITION)\b/.test(vehicle)) return 'SUV';
  return normalizeBodyStyle(car?.bstl);
};

// Libyan bank fee on an outgoing wire, expressed in LYD per transferred USD.
const WIRE_TRANSFER_FEE_LYD_PER_USD = 0.30;

// Extra inland pickup charged when the car sits away from the main yard: a
// Copart sub-lot or an IAAI offsite sale (car.is_sub_lot).
const SUB_LOT_INLAND_FEE_USD = 50;

// --- Shipping estimate ---
const getShippingEstimate = (yardRaw, bodyStyle, isSubLot = false, isLiftedPickup = false) => {
  const logistics = shipFees.logistics;
  const ports = shipFees.port;
  const normalizedYard = normalizeYardName(yardRaw);
  if (!normalizedYard || !bodyStyle) return [];

  const normalizedBody = bodyStyle.toUpperCase();
  let inlandRates;
  let seaBodyKey;
  let addSeaExtra = 0;

  if (normalizedBody === 'OVERSIZED PICKUP') {
    inlandRates = logistics[normalizedYard]?.inlandShipping?.PICKUP;
    seaBodyKey = 'PICKUP';
    addSeaExtra = isLiftedPickup ? 400 : 200;
  } else if (normalizedBody === 'MOTORCYCLE') {
    inlandRates = logistics[normalizedYard]?.inlandShipping?.SEDAN;
    seaBodyKey = null;
  } else {
    inlandRates = logistics[normalizedYard]?.inlandShipping?.[normalizedBody];
    seaBodyKey = normalizedBody;
  }

  if (!inlandRates) return [];

  const addInlandExtra = isSubLot ? SUB_LOT_INLAND_FEE_USD : 0;
  const portsToCheck = Object.keys(ports);
  const results = [];
  for (const portName of portsToCheck) {
    const stateCode = getStateCode(portName);
    if (!stateCode) continue;
    const baseInland = Number(inlandRates[stateCode]);
    const sea = seaBodyKey === null
      ? 0
      : Number(ports[portName]?.seaShipping?.[seaBodyKey]) + addSeaExtra;
    const seaOk = seaBodyKey === null
      ? Object.prototype.hasOwnProperty.call(ports[portName]?.seaShipping ?? {}, 'SEDAN')
      : Number.isFinite(sea) && sea > 0;
    if (Number.isFinite(baseInland) && baseInland > 0 && seaOk) {
      const inland = baseInland + addInlandExtra;
      results.push({ port: portName, inland, sea, total: inland + sea });
    }
  }
  return results;
};

// --- Arrows ---
const arrowStyle = {
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'center',
  width: '40px',
  height: '40px',
  borderRadius: '50%',
  background: '#2563eb',
  color: '#fff',
  fontSize: '20px',
  cursor: 'pointer',
  boxShadow: '0 0 10px rgba(0,0,0,0.2)',
  zIndex: 10,
};

const ArrowButton = ({ onClick, rtl, direction, label }) => (
  <button
    type="button"
    onClick={onClick}
    aria-label={label}
    className={`hidden sm:flex absolute ${
      direction === 'next' ? (rtl ? 'left-2' : 'right-2') : rtl ? 'right-2' : 'left-2'
    } top-1/2 -translate-y-1/2 hover:bg-blue-700 transition`}
    style={arrowStyle}
  >
    <svg
      xmlns="http://www.w3.org/2000/svg"
      width="20"
      height="20"
      fill="none"
      viewBox="0 0 24 24"
      stroke="currentColor"
      strokeWidth="3"
      style={{
        transform:
          (direction === 'next' && rtl) || (direction === 'prev' && !rtl)
            ? undefined
            : 'scaleX(-1)',
      }}
    >
      <path
        strokeLinecap="round"
        strokeLinejoin="round"
        d={direction === 'next' ? 'M9 5l7 7-7 7' : 'M15 19l-7-7 7-7'}
      />
    </svg>
  </button>
);

const getAuctionRecordNumber = (record) => {
  const auction = String(record?.auction || '').toLowerCase();
  const stockNumber = String(record?.StockNumber || '').trim();
  const lotUrl = String(record?.lot_number || '').trim();

  if (auction === 'iaai' && stockNumber) return stockNumber;

  const match = lotUrl.match(/\/lot\/(\d+)|\/VehicleDetail\/(\d+)/i);
  return (match && (match[1] || match[2])) || stockNumber || lotUrl ||
    String(record?.id ?? '—');
};

const getAuctionRecordTitle = (record, t) => {
  const parts = [
    record?.lcy ?? record?.Year,
    record?.mkn ?? record?.Make,
    record?.modelGroup ?? record?.Model,
    record?.Series,
  ].map((value) => String(value ?? '').trim()).filter(Boolean);

  return parts.join(' ') || `${t('Vehicle record', 'Vehicle record')} ${record?.id ?? ''}`.trim();
};

const getAuctionRecordPath = (record) => {
  const vin = encodeURIComponent(String(record?.vin || ''));
  const slug = encodeURIComponent(String(record?.slug || ''));
  const id = encodeURIComponent(String(record?.id ?? ''));
  return `/car/${vin}/${slug}/?record_id=${id}`;
};

const getAuctionRecordName = (record, t) => {
  const auction = String(record?.auction || '').toLowerCase();
  if (auction === 'iaai') return 'IAAI';
  if (auction === 'copart') return 'Copart';
  return record?.auction || t('Auction', 'Auction');
};

// --- Main component ---
const VehicleDetails = ({ car, priceHistory = [], auctionRecords = [], shippingUiPreview = false }) => {
  const { t, i18n } = useTranslation();
  const navigate = useNavigate();

  const formatCurrency = useMemo(
    () => (value, currency = 'USD') =>
      new Intl.NumberFormat(i18n.language || 'en', {
        style: 'currency',
        currency,
        minimumFractionDigits: 2,
      }).format(Number.isFinite(Number(value)) ? Number(value) : 0),
    [i18n.language]
  );
  const formatObservedAt = useMemo(
    () => (value) => {
      const date = new Date(value);
      if (Number.isNaN(date.getTime())) return '';
      return new Intl.DateTimeFormat(i18n.language || 'en', {
        dateStyle: 'medium',
        timeStyle: 'short',
      }).format(date);
    },
    [i18n.language]
  );
  const timed = isTimedAuction(car);
  const sold = !!car?.lotSold;
  const recordHistory = Array.isArray(auctionRecords) ? auctionRecords : [];
  // API records are newest-first. The newest alone is available.
  const primaryRecord = recordHistory[0] || null;
  const orderedRecordHistory = primaryRecord
    ? [
        primaryRecord,
        ...recordHistory.filter(
          (record) => String(record.id) !== String(primaryRecord.id)
        ),
      ]
    : recordHistory;
  const currentBid = getCurrentBid(car);
  const lastSalePrice = Number(car?.last_sale_price) || 0;
  const startBid = getStartBid(car);
  const buyNow = getBuyNow(car);
  const reserveStatus = getReserveStatus(car);
  const history = Array.isArray(priceHistory) ? priceHistory.slice(0, 5) : [];
  const bidTimeLeft = useTimeLeft(
    timed && car?.timedAuctionCloseTime
      ? car.timedAuctionCloseTime
      : (car?.ad || car?.AuctionDateTime)
  );
  const timedCloseDate = useMemo(() => {
    if (!timed || !car?.timedAuctionCloseTime) return null;
    const date = new Date(car.timedAuctionCloseTime);
    if (Number.isNaN(date.getTime())) return null;
    return new Intl.DateTimeFormat(i18n.language || 'en', {
      dateStyle: 'medium',
      timeStyle: 'short',
    }).format(date);
  }, [car?.timedAuctionCloseTime, i18n.language, timed]);

  const [bid, setBid] = useState(0);
  const [bodyStyle, setBodyStyle] = useState(() => normalizeBodyStyle(car?.bstl));
  const [isLiftedPickup, setIsLiftedPickup] = useState(false);
  const [exchangeRate, setExchangeRate] = useState('8.0');
  const [includeOfficeFee, setIncludeOfficeFee] = useState(false);
  const [similarCars, setSimilarCars] = useState([]);
  const [currentSlide, setCurrentSlide] = useState(0);
  const [isMobile, setIsMobile] = useState(
    typeof window !== 'undefined' ? window.innerWidth <= 768 : false
  );

  const sliderRef = useRef(null);
  const scrollContainerRef = useRef(null);
  const lastTrackedCalculatorRef = useRef(null);

  // Body style might change if car prop changes
  useEffect(() => {
    setBodyStyle(
      shippingUiPreview
        ? resolvePreviewDefaultBodyStyle(car)
        : normalizeBodyStyle(car?.bstl)
    );
  }, [car?.bstl, car?.id, car?.Make, car?.Model, car?.mkn, car?.modelGroup, shippingUiPreview]);

  useEffect(() => {
    if (bodyStyle !== 'OVERSIZED PICKUP') setIsLiftedPickup(false);
  }, [bodyStyle]);

  useEffect(() => {
    const handleResize = () => {
      sliderRef.current?.slickGoTo(0);
      setIsMobile(window.innerWidth <= 768);
    };
    window.addEventListener('resize', handleResize);
    return () => window.removeEventListener('resize', handleResize);
  }, []);

  // Fetch similar vehicles — depend only on the fields used
  const carMake = car?.mkn || car?.Make;
  const carModel = car?.modelGroup || car?.model || car?.Model;
  const carVin = car?.vin;

  useEffect(() => {
    if (!carMake && !carModel) return undefined;
    const controller = new AbortController();
    let cancelled = false;

    getCars({
      filters: { mkn: carMake, modelGroup: carModel, page_size: 10 },
      signal: controller.signal,
    })
      .then((data) => {
        if (cancelled) return;
        const results = Array.isArray(data?.results) ? data.results : data;
        const filtered = (Array.isArray(results) ? results : [])
          .filter((c) => c.vin !== carVin)
          .slice(0, 10);
        setSimilarCars(filtered);
      })
      .catch((err) => {
        if (err?.name === 'CanceledError' || err?.name === 'AbortError') return;
        // eslint-disable-next-line no-console
        console.error('Failed to load similar cars:', err);
      });

    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [carMake, carModel, carVin]);

  // Mobile scroll → currentSlide
  useEffect(() => {
    if (!isMobile) return undefined;
    const el = scrollContainerRef.current;
    if (!el) return undefined;
    let raf = null;
    const onScroll = () => {
      if (raf) cancelAnimationFrame(raf);
      raf = requestAnimationFrame(() => {
        const containerRect = el.getBoundingClientRect();
        let bestIdx = 0;
        let bestDist = Infinity;
        Array.from(el.children).forEach((child, i) => {
          const r = child.getBoundingClientRect();
          const dist = Math.abs(r.left - containerRect.left);
          if (dist < bestDist) {
            bestDist = dist;
            bestIdx = i;
          }
        });
        setCurrentSlide(bestIdx);
      });
    };
    el.addEventListener('scroll', onScroll, { passive: true });
    return () => {
      el.removeEventListener('scroll', onScroll);
      if (raf) cancelAnimationFrame(raf);
    };
  }, [isMobile, similarCars]);

  // Lot link
  const lotNumberRaw = car?.lot_number || car?.lotNumber || '';
  const safeLotUrl = sanitizeLotLink(lotNumberRaw);

  // Auction fee + base cost
  const fee = useMemo(
    () => calculateAuctionFee(Number(bid) || 0, car?.auction),
    [bid, car?.auction]
  );

  const officeFeeMap = useMemo(() => ({ Copart: 150, Iaai: 150 }), []);
  const officeFee = useMemo(
    () => (includeOfficeFee ? officeFeeMap[car?.auction] ?? 0 : 0),
    [includeOfficeFee, car?.auction, officeFeeMap]
  );

  const baseCost = (Number(bid) || 0) + (fee || 0) + (officeFee || 0);

  useEffect(() => {
    const bidAmount = Number(bid) || 0;
    if (!car?.id || bidAmount <= 0 || !Number.isFinite(baseCost)) return undefined;

    const snapshot = {
      bid: Math.round(bidAmount * 100) / 100,
      total: Math.round(baseCost * 100) / 100,
      exchangeRate,
      bodyStyle,
      officeFeeIncluded: includeOfficeFee,
    };
    const previous = lastTrackedCalculatorRef.current;
    const bidChangedEnough = !previous || Math.abs(snapshot.bid - previous.bid) >= 25;
    const optionsChanged =
      !previous ||
      snapshot.exchangeRate !== previous.exchangeRate ||
      snapshot.bodyStyle !== previous.bodyStyle ||
      snapshot.officeFeeIncluded !== previous.officeFeeIncluded;
    if (!bidChangedEnough && !optionsChanged) return undefined;

    const timer = window.setTimeout(() => {
      lastTrackedCalculatorRef.current = snapshot;
      recordBidCalculatorEvent({
        car_id: car.id,
        bid_amount: snapshot.bid,
        total_usd: snapshot.total,
        exchange_rate: Number(exchangeRate) || null,
        body_style: bodyStyle,
        office_fee_included: includeOfficeFee,
      }).catch(() => {});
    }, 1000);
    return () => window.clearTimeout(timer);
  }, [baseCost, bid, bodyStyle, car?.id, exchangeRate, includeOfficeFee]);

  const isSubLot = Boolean(car?.is_sub_lot ?? car?.slfg);

  const previewShippingYard = shippingUiPreview ? resolvePreviewShippingYard(car) : null;

  const validPorts = useMemo(() => {
    const yard = shippingUiPreview ? previewShippingYard : (car?.yn ?? car?.BranchName);
    return [...getShippingEstimate(
      yard,
      bodyStyle,
      isSubLot,
      Boolean(shippingUiPreview && isLiftedPickup)
    )].sort((a, b) => a.total - b.total);
  }, [car?.yn, car?.BranchName, car?.BranchState, car?.auction, bodyStyle, isSubLot, isLiftedPickup, previewShippingYard, shippingUiPreview]);

  const minTotal = useMemo(
    () => (validPorts.length ? Math.min(...validPorts.map((p) => p.total)) : 0),
    [validPorts]
  );

  // Libyan bank wire transfer fee, charged per transferred dollar and shown as
  // its own line so the LYD total is fully itemized.
  const toLYD = (usd) => {
    const rate = parseFloat(exchangeRate);
    if (!Number.isFinite(rate) || rate <= 0) return { converted: 0, wireFee: 0, total: 0 };
    const converted = usd * rate;
    const wireFee = usd * WIRE_TRANSFER_FEE_LYD_PER_USD;
    return { converted, wireFee, total: converted + wireFee };
  };

  const incrementBid = useCallback(
    (amount) => setBid((prev) => Math.round(((Number(prev) || 0) + amount) * 100) / 100),
    []
  );
  const decrementBid = useCallback(
    (amount) =>
      setBid((prev) => Math.max(0, Math.round(((Number(prev) || 0) - amount) * 100) / 100)),
    []
  );

  const handleGoBack = () => {
    navigate('/');
  };

  return (
    <div className="space-y-6">
      <button type="button" className="go-back-btn" onClick={handleGoBack}>
        <span aria-hidden="true">←</span> {t('GoBack', 'Go Back')}
      </button>

      <section className="flex flex-col md:flex-row gap-4 items-start md:items-center border-b pb-4">
        <div className="flex-1 grid grid-cols-1 sm:grid-cols-2 gap-y-1 text-sm md:text-base">
          <p>
            <strong>{t('VIN', 'VIN')}:</strong> {car?.vin || '-'}
          </p>
          <p>
            <strong>{t('Lot number', 'Lot number')}:</strong>{' '}
            {safeLotUrl ? (
              <a
                href={safeLotUrl}
                target="_blank"
                rel="noopener noreferrer"
                className="text-blue-600 underline"
              >
                {lotNumberRaw}
              </a>
            ) : (
              lotNumberRaw || '—'
            )}
          </p>
          <p>
            <strong>{t('Year', 'Year')}:</strong> {car?.lcy ?? car?.Year ?? '-'}
          </p>
          <p>
            <strong>{t('Make', 'Make')}:</strong> {car?.mkn ?? car?.Make ?? '-'}
          </p>
          <p>
            <strong>{t('Model', 'Model')}:</strong>{' '}
            {car?.modelGroup ?? car?.model ?? car?.Model ?? '-'}
          </p>
          <p>
            <strong>{t('Location', 'Location')}:</strong>{' '}
            <span className="font-mono text-sm">
              {shippingUiPreview
                ? (previewShippingYard || '—')
                : (car?.auction === 'Copart'
                    ? (car?.yn || '—')
                    : (car?.BranchName || car?.yn || '—'))}
            </span>
          </p>
          {buyNow > 0 && (
            <p>
              <strong>{t('BuyNow', 'Buy now')}:</strong> {formatCurrency(buyNow)}
            </p>
          )}
        </div>
      </section>

      {recordHistory.length > 1 && primaryRecord && (
        <section
          aria-labelledby="auction-history-heading"
          className="mb-6 rounded-xl border border-slate-200 bg-white p-4 shadow-sm"
        >
          <div className="mb-4">
            <h2 id="auction-history-heading" className="text-xl font-bold text-slate-900">
              {t('Vehicle auction history', 'Vehicle auction history')}
            </h2>
            <p className="mt-1 text-sm text-slate-600">
              {t('Auction history record count', { count: recordHistory.length, vin: car?.vin, defaultValue: '{{count}} known Copart and IAAI records for VIN {{vin}}.' })}
            </p>
          </div>

          <div className="mb-4 rounded-lg border border-slate-200 bg-slate-50 p-3">
            <p className="text-xs font-bold uppercase tracking-wide text-slate-500">
              {t('Primary available listing', 'Primary available listing')}
            </p>
            <h3 className="mt-1 text-lg font-semibold text-slate-900">
              {getAuctionRecordTitle(primaryRecord, t)}
            </h3>
            <div className="mt-2 flex flex-wrap items-center gap-2 text-sm">
              <span
                className="rounded-full bg-green-100 px-2.5 py-1 font-semibold text-green-800"
              >
                {t('For sale', 'For sale')}
              </span>
              <span className="text-slate-700">
                {getAuctionRecordName(primaryRecord, t)} · Lot / stock{' '}
                {getAuctionRecordNumber(primaryRecord)}
              </span>
              {(primaryRecord.yn || primaryRecord.BranchName) && (
                <span className="text-slate-600">
                  · {primaryRecord.yn || primaryRecord.BranchName}
                </span>
              )}
            </div>
            <a
              href={getAuctionRecordPath(primaryRecord)}
              className="mt-3 inline-block font-semibold text-blue-700 underline"
            >
              {t('Open main listing', 'Open main listing')}
            </a>
          </div>

          <details className="detail-history-dropdown mt-3 rounded-lg border border-slate-200 bg-white">
            <summary className="cursor-pointer select-none px-4 py-3 font-semibold text-slate-700">
              {t('History', 'History')} ({recordHistory.length})
            </summary>
            <div className="border-t border-slate-200 p-3">
          <div className="overflow-x-auto">
            <table className="w-full min-w-[680px] border-collapse text-left text-sm">
              <thead>
                <tr className="border-b border-slate-200 bg-slate-50 text-slate-600">
                  <th scope="col" className="px-3 py-2 font-semibold">{t('Auction', 'Auction')}</th>
                  <th scope="col" className="px-3 py-2 font-semibold">{t('Lot / stock', 'Lot / stock')}</th>
                  <th scope="col" className="px-3 py-2 font-semibold">{t('Location', 'Location')}</th>
                  <th scope="col" className="px-3 py-2 font-semibold">{t('Status', 'Status')}</th>
                  <th scope="col" className="px-3 py-2 font-semibold">{t('Record', 'Record')}</th>
                  <th scope="col" className="px-3 py-2 font-semibold">{t('Action', 'Action')}</th>
                </tr>
              </thead>
              <tbody>
                {orderedRecordHistory.map((record) => {
                  const isPrimary =
                    String(record.id) === String(primaryRecord.id);
                  const isSelected =
                    String(record.id) === String(car?.id);
                  const recordSold = String(record.id) !== String(primaryRecord.id);

                  return (
                    <tr
                      key={record.id}
                      className={
                        isSelected
                          ? 'border-b border-blue-200 bg-blue-50'
                          : isPrimary
                            ? 'border-b border-slate-200 bg-green-50'
                            : 'border-b border-slate-200'
                      }
                    >
                      <td className="whitespace-nowrap px-3 py-3">
                        {getAuctionRecordName(record, t)}
                      </td>
                      <td className="whitespace-nowrap px-3 py-3 font-medium">
                        {getAuctionRecordNumber(record)}
                      </td>
                      <td className="px-3 py-3">
                        {record.yn || record.BranchName || '—'}
                      </td>
                      <td className="whitespace-nowrap px-3 py-3">
                        <span
                          className={
                            recordSold
                              ? 'rounded-full bg-red-100 px-2 py-1 text-xs font-semibold text-red-800'
                              : 'rounded-full bg-green-100 px-2 py-1 text-xs font-semibold text-green-800'
                          }
                        >
                          {recordSold ? t('Sold', 'Sold') : t('For sale', 'For sale')}
                        </span>
                      </td>
                      <td className="whitespace-nowrap px-3 py-3 text-slate-600">
                        {isSelected
                          ? t('Selected record', 'Selected record')
                          : isPrimary
                            ? t('Main listing', 'Main listing')
                            : t('Auction history', 'Auction history')}
                      </td>
                      <td className="whitespace-nowrap px-3 py-3">
                        <a
                          href={getAuctionRecordPath(record)}
                          aria-current={isSelected ? 'page' : undefined}
                          className="font-semibold text-blue-700 underline"
                        >
                          {isSelected ? t('Current record', 'Current record') : t('View record', 'View record')}
                        </a>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          <p className="mt-3 text-xs text-slate-500">
            {t('Auction records explanation', 'Listings are separate auction records. A matching VIN does not mean the lot numbers or sale statuses are the same.')}
          </p>
            </div>
          </details>
        </section>
      )}

      {(currentBid > 0 || lastSalePrice > 0 || startBid > 0 || timed) && (
        <section className="bg-gray-50 rounded-lg p-4 mb-6 border">
          <h3 className="font-semibold mb-3 text-lg text-gray-800">
            {t('BidInformation', 'Bid Information')}
          </h3>
          <div className="space-y-2 text-sm md:text-base">
            {currentBid > 0 && (
              <div className="flex justify-between">
                <span className="text-gray-600">
                  {sold
                    ? t('LastKnownPrice', 'Last known price')
                    : t('CurrentBid', 'Current bid')}
                </span>
                <span className="font-bold">{formatCurrency(currentBid)}</span>
              </div>
            )}
            {sold && car?.auction === 'Copart' && lastSalePrice > 0 && (
              <div className="flex justify-between">
                <span className="text-gray-600">
                  {t('LastSalePrice', 'Last sale price')}
                </span>
                <span className="font-bold">{formatCurrency(lastSalePrice)}</span>
              </div>
            )}
            {buyNow > 0 && (
              <div className="flex justify-between">
                <span className="text-gray-600">
                  {sold ? t('LastBuyNow', 'Last buy now offer') : t('BuyNow', 'Buy now')}
                </span>
                <span className="font-bold">{formatCurrency(buyNow)}</span>
              </div>
            )}
            {reserveStatus && (
              <div className="flex justify-between">
                <span className="text-gray-600">{t('SellerReserve', 'Seller reserve')}</span>
                <span
                  className={`font-bold ${
                    reserveStatus === 'met' ? 'text-green-700' : 'text-amber-700'
                  }`}
                >
                  {reserveStatus === 'met'
                    ? t('ReserveMet', 'Reserve met')
                    : t('ReserveNotMet', 'Reserve not met')}
                </span>
              </div>
            )}
            {timed && startBid > 0 && (
              <div className="flex justify-between">
                <span className="text-gray-600">{t('StartingBid', 'Starting bid')}</span>
                <span className="font-bold">{formatCurrency(startBid)}</span>
              </div>
            )}
            {timed && (
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="text-gray-600">{t('AuctionIn', 'Auction in')}</span>
                <span>
                  <span className="inline-block bg-blue-700 text-white rounded px-2 py-1 text-xs font-semibold mr-2">
                    {t('TimedAuction', 'Timed auction')}
                  </span>
                  <span className="font-bold">{bidTimeLeft}</span>
                  {timedCloseDate && <span className="text-gray-500 ml-2">({timedCloseDate})</span>}
                </span>
              </div>
            )}
          </div>
        </section>
      )}

      {history.length > 0 && (
        <section className="bg-gray-50 rounded-lg p-4 mb-6 border">
          <h3 className="font-semibold mb-3 text-lg text-gray-800">
            {t('PriceHistory.Title', 'Price history')}
          </h3>
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="text-gray-600">
                  <th className="text-start font-semibold py-1">
                    {t('PriceHistory.ObservedAt', 'Observed at')}
                  </th>
                  <th className="text-start font-semibold py-1">{t('CurrentBid', 'Current bid')}</th>
                  <th className="text-start font-semibold py-1">{t('BuyNow', 'Buy now')}</th>
                </tr>
              </thead>
              <tbody>
                {history.map((row) => (
                  <tr key={row.recorded_at} className="border-t">
                    <td className="py-1">
                      {formatObservedAt(row.recorded_at) || row.recorded_at_text}
                      {row.is_latest && (
                        <span className="ms-2 text-xs text-gray-500">
                          {sold || row.sold
                            ? t('LastKnownPrice', 'Last known price')
                            : t('PriceHistory.Latest', 'Latest')}
                        </span>
                      )}
                    </td>
                    <td className="py-1 font-semibold">
                      {row.current_bid > 0 ? formatCurrency(row.current_bid) : '—'}
                    </td>
                    <td className="py-1 font-semibold">
                      {row.buy_now > 0 ? formatCurrency(row.buy_now) : '—'}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="text-xs text-gray-500 mt-2">
            {t(
              'PriceHistory.Note',
              'Prices we recorded for this lot, newest first. Times are shown in your local time.'
            )}
          </p>
        </section>
      )}

      {shippingUiPreview && (
        <>
          <section
            className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-5 gap-2 sm:gap-3"
            role="group"
            aria-label={i18n.language?.startsWith('ar') ? 'نوع الهيكل' : 'Body style'}
            dir={i18n.dir()}
          >
            {SHIPPING_PREVIEW_BODY_STYLES.map((style) => {
              const selected = bodyStyle === style.value;
              const labels = i18n.language?.startsWith('ar')
                ? {
                    SEDAN: 'سيدان / SUV متوسط',
                    SUV: 'SUV كبير',
                    PICKUP: 'بيك أب عادي',
                    'OVERSIZED PICKUP': 'بيك أب كبير',
                    MOTORCYCLE: 'دراجة نارية',
                  }
                : {
                    SEDAN: 'Sedan / Medium SUV',
                    SUV: 'Large SUV',
                    PICKUP: 'Standard Pickup',
                    'OVERSIZED PICKUP': 'Oversized Pickup',
                    MOTORCYCLE: 'Motorcycle',
                  };
              return (
                <button
                  key={style.value}
                  type="button"
                  aria-pressed={selected}
                  aria-label={labels[style.value]}
                  onClick={() => setBodyStyle(style.value)}
                  className={`min-w-0 rounded-lg border p-2 flex flex-col items-center justify-between gap-2 transition-colors ${
                    selected
                      ? 'border-blue-600 bg-blue-50 ring-2 ring-blue-100'
                      : 'border-slate-200 bg-white hover:border-slate-400'
                  }`}
                >
                  <img
                    src={
                      style.value === 'OVERSIZED PICKUP' && isLiftedPickup
                        ? SHIPPING_PREVIEW_LIFTED_PICKUP_IMAGE
                        : style.image
                    }
                    alt={
                      style.value === 'OVERSIZED PICKUP' && isLiftedPickup
                        ? 'Lifted Toyota Tundra'
                        : style.alt
                    }
                    loading="lazy"
                    decoding="async"
                    className="h-20 sm:h-24 w-full object-contain"
                  />
                  <span className="text-xs sm:text-sm font-semibold text-center leading-tight">
                    {labels[style.value]}
                  </span>
                </button>
              );
            })}
          </section>

          {bodyStyle === 'OVERSIZED PICKUP' && (
            <label className="inline-flex items-center gap-2 text-sm font-medium">
              <input
                id="lifted-pickup-preview"
                type="checkbox"
                checked={isLiftedPickup}
                onChange={(e) => setIsLiftedPickup(e.target.checked)}
                className="h-4 w-4"
              />
              {i18n.language?.startsWith('ar') ? 'بيك أب مرفوع (Lifted)' : 'Lifted pickup'}
            </label>
          )}
        </>
      )}

      <section className="bg-gray-50 rounded-lg p-4 mb-6 border">
        <h3 className="font-semibold mb-3 text-lg text-gray-800">
          {t('CalculationSummary', 'Calculation Summary')}
        </h3>
        <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 gap-4">
          <div className="flex justify-between">
            <span className="text-gray-600">{t('YourBid', 'Your bid')}</span>
            <span className="font-bold">{formatCurrency(Number(bid) || 0)}</span>
          </div>
          <div className="flex justify-between">
            <span className="text-gray-600">{t('AuctionFee', 'Auction fee')}</span>
            <span className="font-bold">{formatCurrency(fee)}</span>
          </div>
          <div className="flex justify-between">
            <span className="text-gray-600">{t('OfficeCommission', 'Office commission')}</span>
            <span className="font-bold">
              {includeOfficeFee ? formatCurrency(officeFee) : t('NotIncluded', 'Not included')}
            </span>
          </div>
          <div className="flex justify-between">
            <span className="text-gray-600">{t('BaseCostUSD', 'Base cost (USD)')}</span>
            <span className="font-bold">{formatCurrency(baseCost)}</span>
          </div>
        </div>
        {isSubLot && (
          <p className="mt-3 text-sm text-amber-700">
            {t('SubLotNotice', {
              defaultValue:
                'This car is at a sub-lot location, so inland shipping includes an extra {{fee}} pickup fee.',
              fee: formatCurrency(SUB_LOT_INLAND_FEE_USD),
            })}
          </p>
        )}
      </section>

      {shippingUiPreview ? (
        <>
          <section className="grid grid-cols-2 gap-3 sm:gap-4">
            <div className="min-w-0">
              <label htmlFor="bid-amount" className="font-semibold block mb-1 text-sm sm:text-base">
                {t('BidAmount', 'Bid amount')}
              </label>
              <div className="flex items-center gap-1 min-w-0">
                <button
                  type="button"
                  className="shrink-0 px-2 py-2 bg-gray-200 border rounded-l hover:bg-gray-300"
                  onClick={() => decrementBid(25)}
                  disabled={Number(bid) <= 0}
                  aria-label={t('DecreaseBid', 'Decrease bid')}
                >−</button>
                <input
                  id="bid-amount"
                  type="number"
                  value={Number(bid) === 0 ? '' : Number(bid)}
                  onFocus={(e) => e.target.select()}
                  onChange={(e) => {
                    const val = e.target.value;
                    if (val === '') {
                      setBid(0);
                      return;
                    }
                    const num = Number(val);
                    setBid(Number.isFinite(num) && num >= 0 ? Math.round(num * 100) / 100 : 0);
                  }}
                  className="min-w-0 w-full border py-2 text-center"
                  min={0}
                  step={25}
                  inputMode="decimal"
                  placeholder="0"
                />
                <button
                  type="button"
                  className="shrink-0 px-2 py-2 bg-gray-200 border rounded-r hover:bg-gray-300"
                  onClick={() => incrementBid(25)}
                  aria-label={t('IncreaseBid', 'Increase bid')}
                >+</button>
              </div>
            </div>

            <div className="min-w-0">
              <label htmlFor="exchange-rate" className="font-semibold block mb-1 text-sm sm:text-base">
                {t('ExchangeRate', 'Exchange rate (LYD → USD)')}
              </label>
              <input
                id="exchange-rate"
                type="text"
                value={exchangeRate}
                onFocus={(e) => e.target.select()}
                onChange={(e) => {
                  const value = e.target.value.replace(',', '.');
                  if (/^\d*\.?\d*$/.test(value)) setExchangeRate(value);
                }}
                className="border rounded px-2 py-2 w-full min-w-0"
                inputMode="decimal"
                placeholder={t('EnterExchangeRate', 'Enter exchange rate')}
              />
            </div>
          </section>
        </>
      ) : (
      <section className="grid grid-cols-1 sm:grid-cols-3 gap-4">
        <div>
          <label htmlFor="bid-amount" className="font-semibold block mb-1">
            {t('BidAmount', 'Bid amount')}
          </label>
          <div className="flex items-center gap-2">
            <button
              type="button"
              className="px-3 py-1 bg-gray-200 border rounded-l hover:bg-gray-300"
              onClick={() => decrementBid(25)}
              disabled={Number(bid) <= 0}
              aria-label={t('DecreaseBid', 'Decrease bid')}
            >
              −
            </button>
            <input
              id="bid-amount"
              type="number"
              value={Number(bid) === 0 ? '' : Number(bid)}
              onFocus={(e) => e.target.select()}
              onChange={(e) => {
                const val = e.target.value;
                if (val === '') {
                  setBid(0);
                  return;
                }
                const num = Number(val);
                setBid(Number.isFinite(num) && num >= 0 ? Math.round(num * 100) / 100 : 0);
              }}
              className="border-t border-b w-24 text-center"
              min={0}
              step={25}
              inputMode="decimal"
              placeholder="0"
            />
            <button
              type="button"
              className="px-3 py-1 bg-gray-200 border rounded-r hover:bg-gray-300"
              onClick={() => incrementBid(25)}
              aria-label={t('IncreaseBid', 'Increase bid')}
            >
              +
            </button>
          </div>
        </div>

        <div>
          <label htmlFor="body-style" className="font-semibold block mb-1">
            {t('BodyStyle', 'Body style')}
          </label>
          <select
            id="body-style"
            value={bodyStyle}
            onChange={(e) => setBodyStyle(e.target.value)}
            className="border rounded px-2 py-1 w-full"
          >
            {bodyStyles.map((b) => (
              <option key={b.value} value={b.value}>
                {t(`BodyStyle.${b.value}`, b.label)}
              </option>
            ))}
          </select>
        </div>

        <div>
          <label htmlFor="exchange-rate" className="font-semibold block mb-1">
            {t('ExchangeRate', 'Exchange rate (LYD → USD)')}
          </label>
          <input
            id="exchange-rate"
            type="text"
            value={exchangeRate}
            onFocus={(e) => e.target.select()}
            onChange={(e) => {
              const value = e.target.value.replace(',', '.');

              if (/^\d*\.?\d*$/.test(value)) {
                setExchangeRate(value);
              }
            }}
            className="border rounded px-2 py-1 w-full"
            inputMode="decimal"
            placeholder={t('EnterExchangeRate', 'Enter exchange rate')}
          />
        </div>
      </section>

      )}

      <section>
        <label className="font-semibold block mb-1">
          {t('OfficeCommission', 'Office commission')}
        </label>
        <div className="flex items-center gap-2">
          <input
            id="include-office-fee"
            type="checkbox"
            checked={includeOfficeFee}
            onChange={(e) => setIncludeOfficeFee(e.target.checked)}
          />
          <label htmlFor="include-office-fee">
            {includeOfficeFee
              ? formatCurrency(officeFee)
              : t('NotIncluded', 'Not included')}
          </label>
        </div>
      </section>

      <section>
        <h3 className="font-semibold mb-2">{t('ShippingOptions', 'Shipping options')}</h3>
        {bodyStyle === 'MOTORCYCLE' && (
          <p className="text-sm text-green-700 mb-3">
            {t(
              'MotorcycleNoSeaFee',
              'Motorcycles ship by sea free of charge, so only the inland transport is added to the total.'
            )}
          </p>
        )}
        {validPorts.length > 0 ? (
          <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 gap-4">
            {validPorts.map(({ port, inland, sea, total }) => {
              const isCheapest = total === minTotal;
              const grandTotalUSD = total + baseCost;
              const { wireFee: wireFeeLYD, total: totalLYD } = toLYD(grandTotalUSD);
              return (
                <div
                  key={port}
                  className={`vehicle-card relative border p-3 ${isCheapest ? 'cheapest' : ''}`}
                >
                  {isCheapest && (
                    <span className="absolute top-2 right-2 bg-green-100 text-green-700 text-xs font-semibold px-2 py-1 rounded-full">
                      {t('Cheapest', 'Cheapest')}
                    </span>
                  )}
                  <h4 className="font-semibold text-gray-800 mb-2">{port}</h4>
                  <div className="flex justify-between text-sm text-gray-600 mb-2">
                    <div>
                      <Truck size={16} className="inline mr-1" aria-hidden="true" />
                      <span className="sr-only">{t('Inland', 'Inland')}</span>
                      {formatCurrency(inland)}
                    </div>
                    <div>
                      <Ship size={16} className="inline mr-1" aria-hidden="true" />
                      <span className="sr-only">{t('Sea', 'Sea')}</span>
                      {sea > 0 ? formatCurrency(sea) : t('Free', 'Free')}
                    </div>
                  </div>
                  {isSubLot && (
                    <div className="text-xs text-amber-700 mb-2">
                      {t('SubLotInlandFee', 'Includes sub-lot pickup')}:{' '}
                      {formatCurrency(SUB_LOT_INLAND_FEE_USD)}
                    </div>
                  )}
                  <div className="mt-2 flex flex-col gap-1">
                    <span className="flex items-center gap-1 font-bold text-gray-800">
                      <DollarSign size={16} aria-hidden="true" />
                      {formatCurrency(grandTotalUSD)}
                    </span>
                    <span className="text-sm text-gray-600">
                      {t('WireTransferFee', 'Wire transfer fee')}:{' '}
                      {formatCurrency(wireFeeLYD, 'LYD')}
                    </span>
                    <span className="lyd-total">{formatCurrency(totalLYD, 'LYD')}</span>
                  </div>
                </div>
              );
            })}
          </div>
        ) : (
          <p className="text-gray-500">
            {t('NoShippingOptions', 'No shipping options available for this vehicle.')}
          </p>
        )}
      </section>

      <section
        aria-labelledby="shipping-partners-heading"
        className="rounded-xl border border-slate-200 bg-white p-4 sm:p-5 shadow-sm"
        dir={i18n.dir()}
      >
        <div className="mb-4">
          <h3
            id="shipping-partners-heading"
            className="font-semibold text-lg text-gray-800"
          >
            {i18n.language?.startsWith('ar') ? 'خطوط الشحن المعتمدة لدينا' : 'Our Shipping Lines'}
          </h3>
          <p className="mt-1 text-sm text-gray-600">
            {i18n.language?.startsWith('ar')
              ? 'نقوم بشحن المركبات إلى ليبيا حصرياً عبر MSC وMaersk.'
              : 'We ship vehicles to Libya exclusively through MSC and Maersk.'}
          </p>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
          <article className="flex min-w-0 items-center gap-4 rounded-lg border border-slate-200 bg-slate-50 p-3 sm:p-4">
            <div className="flex h-16 w-24 shrink-0 items-center justify-center rounded-md bg-white p-2">
              <img
                src="https://upload.wikimedia.org/wikipedia/commons/b/b3/Mediterranean_Shipping_Company_logo.svg"
                alt="MSC Mediterranean Shipping Company logo"
                loading="lazy"
                decoding="async"
                className="max-h-full max-w-full object-contain"
              />
            </div>
            <div className="min-w-0">
              <h4 className="font-bold text-gray-900">MSC</h4>
              <p className="text-xs sm:text-sm text-gray-600">
                {i18n.language?.startsWith('ar')
                  ? 'شركة البحر الأبيض المتوسط للملاحة'
                  : 'Mediterranean Shipping Company'}
              </p>
              <p className="mt-1 text-xs text-gray-500">
                {i18n.language?.startsWith('ar')
                  ? 'أحد خطوط الشحن التي نعتمد عليها لنقل المركبات إلى ليبيا.'
                  : 'One of the shipping lines we use for vehicle transport to Libya.'}
              </p>
            </div>
          </article>

          <article className="flex min-w-0 items-center gap-4 rounded-lg border border-slate-200 bg-slate-50 p-3 sm:p-4">
            <div className="flex h-16 w-24 shrink-0 items-center justify-center rounded-md bg-white p-2">
              <img
                src="https://upload.wikimedia.org/wikipedia/commons/e/e6/Maersk_Group_Logo.svg"
                alt="Maersk logo"
                loading="lazy"
                decoding="async"
                className="max-h-full max-w-full object-contain"
              />
            </div>
            <div className="min-w-0">
              <h4 className="font-bold text-gray-900">Maersk</h4>
              <p className="text-xs sm:text-sm text-gray-600">
                {i18n.language?.startsWith('ar') ? 'إيه بي مولر – ميرسك' : 'A.P. Moller – Maersk'}
              </p>
              <p className="mt-1 text-xs text-gray-500">
                {i18n.language?.startsWith('ar')
                  ? 'أحد خطوط الشحن التي نعتمد عليها لنقل المركبات إلى ليبيا.'
                  : 'One of the shipping lines we use for vehicle transport to Libya.'}
              </p>
            </div>
          </article>
        </div>

        <p className="mt-3 text-xs text-gray-500">
          {i18n.language?.startsWith('ar')
            ? 'هذان هما خطا الشحن الوحيدان اللذان نعتمدهما حالياً.'
            : 'These are the only shipping lines currently used by Al-Bayan.'}
        </p>
      </section>

      <hr />

      <section className="w-full">
        <h3 className="font-semibold mb-4 text-lg">
          {t('SimilarVehicles', 'Similar vehicles')}
        </h3>
        {similarCars.length > 0 ? (
          isMobile ? (
            <div className="mobile-snap-wrapper" dir={i18n.dir()}>
              <div className="mobile-snap" ref={scrollContainerRef}>
                {similarCars.map((c, idx) => (
                  <div
                    key={c.id ?? c.vin ?? c.lot_number ?? c.slug ?? `similar-${idx}`}
                    className="mobile-snap-slide"
                  >
                    <VehicleCard car={c} />
                  </div>
                ))}
              </div>

              <div
                className="mobile-controls"
                style={{
                  display: 'flex',
                  justifyContent: 'space-between',
                  alignItems: 'center',
                  marginTop: 8,
                }}
              >
                <button
                  type="button"
                  aria-label={t('Previous', 'Previous')}
                  className="mobile-prev mobile-arrow"
                  onClick={() => {
                    const el = scrollContainerRef.current;
                    if (!el) return;
                    const next = Math.max(0, currentSlide - 1);
                    const child = el.children[next];
                    const left = child
                      ? child.offsetLeft
                      : next * (el.clientWidth || window.innerWidth);
                    el.scrollTo({ left, behavior: 'smooth' });
                    setCurrentSlide(next);
                  }}
                >
                  ◀
                </button>

                <div style={{ display: 'flex', gap: 6 }}>
                  {similarCars.map((c, i) => (
                    <button
                      key={c.id ?? c.vin ?? c.lot_number ?? c.slug ?? `dot-${i}`}
                      type="button"
                      onClick={() => {
                        const el = scrollContainerRef.current;
                        if (!el) return;
                        const child = el.children[i];
                        const left = child
                          ? child.offsetLeft
                          : i * (el.clientWidth || window.innerWidth);
                        el.scrollTo({ left, behavior: 'smooth' });
                        setCurrentSlide(i);
                      }}
                      aria-label={t('GoToSlide', 'Go to slide {{n}}', { n: i + 1 })}
                      style={{
                        width: 8,
                        height: 8,
                        borderRadius: 8,
                        background: i === currentSlide ? '#2563eb' : '#e5e7eb',
                        border: 'none',
                      }}
                    />
                  ))}
                </div>

                <button
                  type="button"
                  aria-label={t('Next', 'Next')}
                  className="mobile-next mobile-arrow"
                  onClick={() => {
                    const el = scrollContainerRef.current;
                    if (!el) return;
                    const next = Math.min(similarCars.length - 1, currentSlide + 1);
                    const child = el.children[next];
                    const left = child
                      ? child.offsetLeft
                      : next * (el.clientWidth || window.innerWidth);
                    el.scrollTo({ left, behavior: 'smooth' });
                    setCurrentSlide(next);
                  }}
                >
                  ▶
                </button>
              </div>
            </div>
          ) : (
            <div className="relative w-full overflow-hidden" dir={i18n.dir()}>
              <Slider
                ref={sliderRef}
                afterChange={setCurrentSlide}
                dots
                infinite={similarCars.length > 1}
                speed={500}
                slidesToShow={Math.min(similarCars.length, 3)}
                slidesToScroll={1}
                adaptiveHeight
                swipeToSlide
                draggable
                rtl={i18n.dir() === 'rtl'}
                nextArrow={
                  <ArrowButton
                    rtl={i18n.dir() === 'rtl'}
                    direction="next"
                    label={t('Next', 'Next')}
                  />
                }
                prevArrow={
                  <ArrowButton
                    rtl={i18n.dir() === 'rtl'}
                    direction="prev"
                    label={t('Previous', 'Previous')}
                  />
                }
                responsive={[
                  {
                    breakpoint: 1280,
                    settings: { slidesToShow: Math.min(similarCars.length, 2), arrows: true, dots: true },
                  },
                  {
                    breakpoint: 768,
                    settings: { slidesToShow: 1, arrows: false, dots: true },
                  },
                ]}
              >
                {similarCars.map((c, idx) => (
                  <div
                    key={c.id ?? c.vin ?? c.lot_number ?? c.slug ?? `similar-${idx}`}
                    className="w-full box-border px-1"
                  >
                    <VehicleCard car={c} />
                  </div>
                ))}
              </Slider>
            </div>
          )
        ) : (
          <p className="text-gray-500">
            {t('NoSimilarVehicles', 'No similar vehicles found.')}
          </p>
        )}
      </section>
    </div>
  );
};

export default VehicleDetails;
