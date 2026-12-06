import React, { useEffect, useRef, useState } from 'react';
import { useParams, useLocation } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { getCarDetail } from '../api';
import ImageCarousel from '../components/ImageCarousel';
import VehicleDetails from '../components/VehicleDetails';
import Header from '../Header';
import Footer from '../Footer';

const APP_NAME = 'Albayan Auction';

const buildTitle = (car) => {
  if (!car) return null;
  const parts = [car.lcy ?? car.Year, car.mkn ?? car.Make, car.modelGroup ?? car.model ?? car.Model]
    .filter(Boolean)
    .map((p) => String(p).trim())
    .filter(Boolean);
  return parts.length ? parts.join(' ') : (car.ld || null);
};

const salePhrase = (car, t) => (
  car?.lotSold
    ? (t ? t('CarDetail.Sold', 'Sold') : 'Sold')
    : (t ? t('CarDetail.ForSale', 'for Sale') : 'for Sale')
);

const buildHeading = (car, t) => {
  const base = buildTitle(car);
  if (!base) return null;
  const yard = car?.yn ?? car?.BranchName;
  const phrase = salePhrase(car, t);
  return yard ? base + ' ' + phrase + ' \u2014 ' + yard : base + ' ' + phrase;
};

// Mirrors the server-rendered <title> so hydration does not flip it.
const buildDocumentTitle = (car) => {
  const base = buildTitle(car);
  if (!base) return null;
  const yard = car?.yn ?? car?.BranchName;
  const phrase = car?.lotSold ? 'Sold' : 'for sale';
  return base + ' ' + phrase + (yard ? ' - ' + yard : '') + ' | ' + APP_NAME;
};

// The server renders a static #seo-detail block (sectioned specs) after
// #root. Once React has the same lot the block is moved under the React
// details, minus the heading and gallery React already shows. A block for a
// different VIN (client-side navigation) is dropped instead.
const removeServerDetail = () => {
  document.getElementById('seo-detail')?.remove();
  document.getElementById('seo-detail-css')?.remove();
};

const adoptServerDetail = (slot, vin) => {
  const block = document.getElementById('seo-detail');
  if (!block || !slot) return;
  const blockVin = String(block.dataset.vin || '').toUpperCase();
  if (blockVin && blockVin !== String(vin || '').toUpperCase()) {
    removeServerDetail();
    return;
  }
  block.querySelector('h1')?.remove();
  block.querySelector('.seo-gallery')?.remove();
  // VehicleDetails renders the interactive history from auctionRecords.
  // Remove only that section from the adopted server-rendered copy.
  block.querySelector('.seo-auction-records')?.remove();
  if (block.parentNode !== slot) slot.appendChild(block);
};

const buildMetaDescription = (car) => {
  if (!car) return null;
  const base = buildTitle(car);
  const odo = car?.orr ?? car?.odometer;
  const yard = car?.yn ?? car?.BranchName;
  const buyNow = car?.bnp ?? car?.MinimumBidAmount;
  const bits = [base];
  if (car?.lotSold) bits.push('Sold');
  if (odo) bits.push(odo + ' mi');
  if (yard) bits.push('@ ' + yard);
  if (buyNow && Number(buyNow) > 0) bits.push('Buy Now $' + Number(buyNow).toLocaleString());
  bits.push('Export to Libya with Albayan Auction.');
  return bits.filter(Boolean).join(' \u2022 ');
};

const setMeta = (name, content, attr = 'name') => {
  if (!content) return;
  let el = document.head.querySelector(attr + '="' + name + '"' === '' ? '' : '[' + attr + '="' + name + '"]');
  if (!el) {
    el = document.createElement('meta');
    el.setAttribute(attr, name);
    document.head.appendChild(el);
  }
  el.setAttribute('content', content);
};

const setCanonical = (href) => {
  if (!href) return;
  let el = document.head.querySelector('link[rel="canonical"]');
  if (!el) {
    el = document.createElement('link');
    el.setAttribute('rel', 'canonical');
    document.head.appendChild(el);
  }
  el.setAttribute('href', href);
};


const CarDetailPage = () => {
  const { vin, carSlug } = useParams();
  const { search } = useLocation();
  const recordId = new URLSearchParams(search).get('record_id');
  const { t, i18n } = useTranslation();
  const [car, setCar] = useState(null);
  const [buyerOffers, setBuyerOffers] = useState([]);
  const [priceHistory, setPriceHistory] = useState([]);
  const [auctionRecords, setAuctionRecords] = useState([]);
  const [error, setError] = useState(null);
  // Public shipping calculator: promoted after successful staff testing.
  const shippingUiPreview = true;
  const [searchTerm, setSearchTerm] = useState('');
  const serverDetailRef = useRef(null);

  useEffect(() => {
    if (!vin) return undefined;
    const controller = new AbortController();
    let mounted = true;
    setError(null);
    setCar(null);
    setBuyerOffers([]);
    setPriceHistory([]);
    setAuctionRecords([]);

    getCarDetail({ vin, carSlug, recordId, signal: controller.signal })
      .then((data) => {
        if (!mounted) return;
        setCar(data?.car || data || null);
        setBuyerOffers(Array.isArray(data?.buyerOffers) ? data.buyerOffers : []);
        setPriceHistory(Array.isArray(data?.priceHistory) ? data.priceHistory : []);
        setAuctionRecords(Array.isArray(data?.auctionRecords) ? data.auctionRecords : []);
      })
      .catch((err) => {
        if (!mounted || err?.name === 'CanceledError' || err?.name === 'AbortError') return;
        // eslint-disable-next-line no-console
        console.error('Failed to fetch car detail', err);
        setError(err);
      });

    return () => {
      mounted = false;
      controller.abort();
      removeServerDetail();
    };
  }, [vin, carSlug, recordId]);


  useEffect(() => {
    if (car) adoptServerDetail(serverDetailRef.current, vin);
  }, [car, vin]);

  useEffect(() => {
    const previous = document.title;
    const previousDesc = document.head.querySelector('meta[name="description"]')?.getAttribute('content');
    const title = buildDocumentTitle(car);
    const desc = buildMetaDescription(car);
    if (title) {
      document.title = title;
    }
    if (desc) {
      setMeta('description', desc);
    }
    setCanonical(window.location.origin + window.location.pathname);
    return () => {
      document.title = previous;
      if (previousDesc) setMeta('description', previousDesc);
    };
  }, [car]);

  const handleSearchTermChange = (e) => {
    setSearchTerm(e.target.value);
  };

  const triggerSearch = () => {
    if (searchTerm.trim()) {
      window.location.href = `/search?lot_number=${encodeURIComponent(searchTerm)}`;
    }
  };

  const clearSearch = () => {
    setSearchTerm('');
  };

  if (!vin) {
    return (
      <div className="app-container" style={{ padding: '2rem' }}>
        <Header t={t} i18n={i18n} />
        <p role="alert" style={{ color: 'red' }}>
          {t('invalid_car_link', 'Invalid car link: missing VIN.')}
        </p>
      </div>
    );
  }

  if (error) {
    return (
      <div className="app-container" style={{ padding: '2rem' }}>
        <Header t={t} i18n={i18n} />
        <p role="alert" style={{ color: 'red' }}>
          {t('CarDetail.LoadError', 'Failed to load this vehicle. Please try again later.')}
        </p>
      </div>
    );
  }

  if (!car) {
    return (
      <div className="app-container" style={{ padding: '2rem' }}>
        <Header t={t} i18n={i18n} />
        <p aria-busy="true">{t('loading', 'Loading')}…</p>
      </div>
    );
  }

  const heading = buildHeading(car, t);

  const isSold = Boolean(car?.lotSold);

  // Auction-aware title warnings. IAAI stores the relevant status across a few
  // fields (TitleSaleDoc, TitleBrand, TitleNotes, PrimaryDamageDesc) and often
  // without spaces (e.g. "PartsOnly") or abbreviated ("MN BOS PARTS ONLY"),
  // so normalize before matching and also detect a standalone "BOS" token
  // (Bill of Sale). The `Title` field is NOT scanned: it is "BillOfSale" on
  // every IAAI lot.
  const auction = String(car?.auction || '').toUpperCase();
  const normalizeTitle = (value) =>
    String(value || '').toUpperCase().replace(/[^A-Z0-9]/g, '');
  const findTitleMatch = (values, keywords, matchBosToken = false) => {
    for (const value of values) {
      const normalized = normalizeTitle(value);
      if (normalized && keywords.some((keyword) => normalized.includes(keyword))) {
        return value;
      }
      if (matchBosToken && /\bBOS\b/.test(String(value || '').toUpperCase())) {
        return value;
      }
    }
    return null;
  };
  const iaaiTitleMatch =
    auction === 'IAAI'
      ? findTitleMatch(
          [car?.TitleSaleDoc, car?.TitleBrand, car?.TitleNotes, car?.PrimaryDamageDesc, car?.SecondaryDamageDesc],
          ['PARTSONLY', 'REPOSS', 'REPOSSESSION', 'BILLOFSALE', 'LIEN'],
          true
        )
      : null;

  const copartTitleMatch =
    auction === 'COPART'
      ? findTitleMatch(
          [car?.td],
          ['PARTSONLY', 'BILLOFSALE', 'NOTITLELETTER', 'LIEN']
        )
      : null;

  return (
    <div className="app-container" style={{ padding: '1rem' }}>
      <Header t={t} i18n={i18n} />

      <div className="car-detail-content" style={{ maxWidth: 1200, margin: '0 auto' }}>
      <div className="lot-search-container">
        <input
          id="detail-lot-search"
          type="text"
          value={searchTerm}
          onChange={handleSearchTermChange}
          onKeyDown={(e) => {
            if (e.key === 'Enter') triggerSearch();
          }}
          placeholder={t('SearchByLotOrVin', 'Search by lot number or VIN')}
          className="lot-search-input"
        />

        <button type="button" onClick={triggerSearch} className="lot-search-button">
          {t('Search', 'Search')}
        </button>

        {searchTerm && (
          <button type="button" onClick={clearSearch} className="lot-clear-button">
            {t('Clear', 'Clear')}
          </button>
        )}
      </div>

      {heading ? (
        <h1 style={{ marginTop: '1rem', fontSize: '1.75rem', fontWeight: 700 }}>
          {heading}
          {isSold ? (
            <span
              style={{
                marginInlineStart: '0.6rem',
                verticalAlign: 'middle',
                display: 'inline-block',
                padding: '0.1rem 0.5rem',
                fontSize: '0.9rem',
                fontWeight: 600,
                textTransform: 'uppercase',
                borderRadius: '6px',
                background: '#b91c1c',
                color: '#fff',
              }}
            >
              {t('CarDetail.Sold', 'Sold')}
            </span>
          ) : null}
        </h1>
      ) : null}

      {isSold ? (
        <div
          role="status"
          style={{
            margin: '1rem 0',
            padding: '0.95rem 1.1rem',
            background: '#fef2f2',
            border: '1px solid #fca5a5',
            borderRadius: '12px',
            color: '#7f1d1d',
          }}
        >
          <strong style={{ display: 'block', fontSize: '1rem' }}>
            {t('SoldNotice.Title', 'This vehicle has been sold')}
          </strong>
          <span style={{ fontSize: '0.9rem' }}>
            {t('SoldNotice.Body', 'This vehicle is no longer available for bidding.')}
          </span>
        </div>
      ) : null}

      {iaaiTitleMatch ? (
        <div
          role="alert"
          style={{
            margin: '1rem 0',
            padding: '0.95rem 1.1rem',
            background: '#fee2e2',
            border: '1px solid #f87171',
            borderRadius: '12px',
            color: '#991b1b',
          }}
        >
          <strong style={{ display: 'block', fontSize: '1rem' }}>
            ⚠️ {t('IAAITitleWarning.Title', 'Title status prevents bidding')}
          </strong>
          <span style={{ fontSize: '0.9rem' }}>
            {t(
              'IAAITitleWarning.Body',
              'You cannot bid on this vehicle because of its reported title/condition status: {{title}}',
              { title: iaaiTitleMatch }
            )}
          </span>
        </div>
      
      ) : copartTitleMatch ? (
        <div
          role="alert"
          style={{
            margin: '1rem 0',
            padding: '0.95rem 1.1rem',
            background: '#fef3c7',
            border: '1px solid #f59e0b',
            borderRadius: '12px',
            color: '#78350f',
          }}
        >
          <strong style={{ display: 'block', fontSize: '1rem' }}>
            ⚠️ {t('CopartTitleWarning.Title', 'Title issue warning')}
          </strong>
          <span style={{ fontSize: '0.9rem' }}>
            {t(
              'CopartTitleWarning.Body',
              "There may be an issue with this vehicle's title. Please review carefully before bidding. Status: {{title}}",
              { title: copartTitleMatch }
            )}
          </span>
        </div>
      ) : null}



        
      {car.carfax_enabled !== false ? (
        <a
          href={`/carfax/?vin=${encodeURIComponent(car.vin || vin)}`}
          className="carfax-banner"
          style={{
            display: 'flex',
            alignItems: 'center',
            gap: '0.85rem',
            margin: '1rem 0',
            padding: '0.95rem 1.1rem',
            background: '#0f172a',
            color: '#fff',
            borderRadius: '12px',
            textDecoration: 'none',
            boxShadow: '0 4px 14px rgba(15,23,42,.18)',
          }}
        >
          <span style={{ fontSize: '1.6rem', lineHeight: 1 }} aria-hidden="true">📄</span>
          <span style={{ display: 'flex', flexDirection: 'column', flex: 1, minWidth: 0 }}>
            <strong style={{ fontSize: '1rem' }}>
              {t('CarDetail.CarfaxTitle', 'Get a Carfax vehicle history report')}
            </strong>
            <span style={{ fontSize: '0.82rem', opacity: 0.85 }}>
              {t('CarDetail.CarfaxSub', 'Accident, title & odometer history for this VIN')}
            </span>
          </span>
          <span
            style={{
              background: '#f59e0b',
              color: '#1f2937',
              fontWeight: 700,
              padding: '0.5rem 0.95rem',
              borderRadius: '999px',
              whiteSpace: 'nowrap',
              fontSize: '0.9rem',
            }}
          >
            {t('CarDetail.CarfaxAction', 'Order report')}
          </span>
        </a>
      ) : null}

      <ImageCarousel car={car} />



      <VehicleDetails car={car} buyerOffers={buyerOffers} priceHistory={priceHistory} auctionRecords={auctionRecords} shippingUiPreview={shippingUiPreview} />
      <div ref={serverDetailRef} />
      </div>
      <Footer />
    </div>
  );
};

export default CarDetailPage;
