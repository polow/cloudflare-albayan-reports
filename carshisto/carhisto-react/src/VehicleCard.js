// VehicleCard.js
import React, { useState, useEffect, useMemo, useCallback } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { LazyLoadImage } from 'react-lazy-load-image-component';
import { useTranslation } from 'react-i18next';
import { getCurrentBid, isTimedAuction, getStartBid } from './utils/bid';
import { translateValue } from './utils/translateValue';
import 'react-lazy-load-image-component/src/effects/blur.css';
const useTimeLeft = (auctionDate) => {
  const { t } = useTranslation();

  return useMemo(() => {
    if (!auctionDate) return t('Unknown');

    const auctionTime = !isNaN(auctionDate)
      ? new Date(parseFloat(auctionDate) * 1000)
      : new Date(auctionDate);

    if (isNaN(auctionTime.getTime())) return t('InvalidDate');

    const now = new Date();
    const diffMs = auctionTime - now;
    if (diffMs <= 0) return t('AuctionEnded');

    const days = Math.floor(diffMs / (1000 * 60 * 60 * 24));
    const hours = Math.floor((diffMs / (1000 * 60 * 60)) % 24);
    const minutes = Math.floor((diffMs / (1000 * 60)) % 60);

    if (days > 0) return `${days}${t('Days')} ${hours}${t('Hours')}`;
    if (hours > 0) return `${hours}${t('Hours')} ${minutes}${t('Minutes')}`;
    return `${minutes}${t('Minutes')}`;
  }, [auctionDate, t]);
};

const copyToClipboard = (text) => {
  navigator.clipboard.writeText(text).catch(() => {});
};

const formatCurrency = (value, currency = 'USD') =>
  new Intl.NumberFormat('en-US', {
    style: 'currency',
    currency,
    maximumFractionDigits: 0,
  }).format(parseFloat(value) || 0);

const VehicleCard = ({ car, currency = 'USD', isSliderItem = false, isActive = false, auctionHistory = [], onCardClick }) => {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const [copied, setCopied] = useState(false);
  const [hovering, setHovering] = useState(false);
  const [currentImageIndex, setCurrentImageIndex] = useState(0);

  const bid = getCurrentBid(car);
  const timed = isTimedAuction(car);
  const startBid = getStartBid(car);
  const showBuyNow = parseFloat(car.bnp ?? car.minimumBidAmount) > 0;
  const fallbackImage = 'https://al-bayan.ly/static/logocar.jpeg';

  const carSlug = useMemo(() => {
    return (
      car.slug ||
      car.Slug ||
      `${car.mkn}-${car.modelGroup || car.Model}`.toLowerCase().replace(/\s+/g, '-')
    );
  }, [car]);

  const images = useMemo(() => {
    if (!car) return [];

    // Determine prefix based on auction
    const prefix = car.auction === "Iaai" ? "imageH" : "imageL";

    // Build up to 14 image keys: imageL1..imageL14 or imageH1..imageH14
    const list = [];
    for (let i = 1; i <= 14; i++) {
      const key = `${prefix}${i}`;
      if (car[key]) list.push(car[key]);
    }

    return list;
  }, [car]);

  const isMobile = useMemo(() => /Mobi|Android/i.test(navigator.userAgent), []);

  useEffect(() => {
    if (images.length <= 1) return;

    let interval;
    if (hovering || (isMobile && isActive)) {
      interval = setInterval(() => {
        setCurrentImageIndex((prev) => (prev + 1) % images.length);
      }, 700);
    }

    return () => clearInterval(interval);
  }, [hovering, isMobile, isActive, images.length]);

  const displayImage = useCallback(() => {
    if (hovering || (isMobile && isActive)) {
      return images[currentImageIndex];
    }
    return images[0];
  }, [hovering, isActive, isMobile, images, currentImageIndex]);

  const timeLeft = useTimeLeft(
    timed && car.timedAuctionCloseTime
      ? car.timedAuctionCloseTime
      : (car.copartEpoch ?? car.AuctionDateTime)
  );

  const auctionStatus = useMemo(() => {
    if (car?.td?.trim()?.endsWith('(P)')) return t('Pending papers');
    return car.lotSold ? t('Sold') : t('Available');
  }, [car, t]);

  const detailPath =
    `/car/${car.vin}/${carSlug}/` +
    (car?.id != null ? `?record_id=${encodeURIComponent(car.id)}` : '');

  const handleCardClick = () => {
    if (typeof onCardClick === 'function') onCardClick(car);
    navigate(detailPath);
  };

  const extractLot = useCallback((c) => {
    const candidates = [
      c.lot_number, c.lotNumber, c.LotNumber, c.lot, c.ln, c.Lot, c.lot_no, c.lotNumberId,
    ];

    for (const val of candidates) {
      if (typeof val === 'string') {
        const copartMatch = val.match(/copart\.com\/lot\/(\d+)/i);
        const iaaiMatch = val.match(/iaai\.com\/VehicleDetail\/(\d+)/i);
        if (copartMatch) return copartMatch[1];
        if (iaaiMatch) return iaaiMatch[1];
        if (/^\d+$/.test(val)) return val;
      }
    }
    return '';
  }, []);

  const lot = extractLot(car);

  const auctionHref = useMemo(() => {
    const auctionName = String(car.auction || '').toLowerCase();

    if (!lot) return '';

    if (auctionName.includes('copart'))
      return `https://www.copart.com/lot/${encodeURIComponent(lot)}`;

    if (auctionName.includes('iaai'))
      return `https://www.iaai.com/VehicleDetail/${encodeURIComponent(lot)}~US`;

    return '';
  }, [car.auction, lot]);

  return (
    <div
      className="vehicle-card"
      onClick={handleCardClick}
      onMouseEnter={() => setHovering(true)}
      onMouseLeave={() => setHovering(false)}
      style={{
        background: '#fff',
        borderRadius: '16px',
        boxShadow: '0 4px 16px rgba(0, 0, 0, 0.08)',
        overflow: 'hidden',
        margin: isSliderItem ? '6px 0' : '12px',
        maxWidth: isSliderItem ? '100%' : '360px',
        fontFamily: 'system-ui, sans-serif',
        display: 'flex',
        flexDirection: 'column',
        cursor: 'pointer',
      }}
    >
      {/* Image */}
      <div style={{ position: 'relative' }}>
        <LazyLoadImage
          src={displayImage() || fallbackImage}
          alt={car.ld || car.YearMakeModelSeries}
          effect="blur"
          onError={(e) => {
            e.target.onerror = null;
            e.target.src = fallbackImage;
          }}
          style={{
            width: '100%',
            height: isSliderItem ? '220px' : '200px',
            objectFit: 'cover',
          }}
        />

        {/* Status Badge */}
        <span
          style={{
            position: 'absolute',
            top: 8,
            left: 8,
            backgroundColor:
              car?.td?.trim()?.endsWith('(P)')
                ? '#fbc02d'
                : auctionStatus === t('Available')
                ? '#2e7d32'
                : '#c62828',
            color: '#fff',
            fontSize: 11,
            fontWeight: 600,
            direction: 'rtl',
            padding: '3px 7px',
            borderRadius: 4,
          }}
        >
          {auctionStatus}
        </span>
        {timed && (
          <span
            style={{
              position: 'absolute',
              top: 8,
              right: 8,
              backgroundColor: '#1565c0',
              color: '#fff',
              fontSize: 11,
              fontWeight: 600,
              padding: '3px 7px',
              borderRadius: 4,
            }}
          >
            {t('TimedAuction')}
          </span>
        )}
      </div>

      {/* Info */}
      <div style={{ padding: '12px', flex: 1 }}>
        <h2
          style={{
            fontSize: '16px',
            fontWeight: 700,
            marginBottom: '8px',
            textTransform: 'uppercase',
            color: '#222',
            lineHeight: '1.2',
          }}
        >
          {car.vin && carSlug ? (
            <Link
              to={detailPath}
              onClick={(event) => event.stopPropagation()}
              style={{ color: 'inherit', textDecoration: 'none' }}
            >
              {car.ld || `${car.Year} ${car.Make} ${car.Model}` || t('Untitled')}
            </Link>
          ) : (
            car.ld || `${car.Year} ${car.Make} ${car.Model}` || t('Untitled')
          )}
        </h2>

        {/* Details */}
        <div style={{ fontSize: '12px', color: '#555', lineHeight: '1.4', marginBottom: '10px' }}>
          {[
            [t('Auction'), translateValue(t, car.auction)],
            [t('VIN'), translateValue(t, car.vin || '-')],
            [t('Location'), translateValue(t, car.yn ?? car.BranchName)],
            [t('Condition'), translateValue(t, car.lcd ?? car.StartsDesc)],
            [t('Damage'), translateValue(t, car.dd ?? car.PrimaryDamageDesc)],
            [t('Drive'), translateValue(t, car.drv ?? car.DriveLineTypeDesc)],
            [t('Odometer'), translateValue(t, `${car.orr ?? car.ODOValue ?? '-'} ${t('Miles')}`)],
            [t('Engine'), translateValue(t, car.egn ?? car.EngineSize)],
            [t('Key'), translateValue(t, car.hk ?? car.KeyFOB)],
          ].map(([label, value], idx) => (
            <div key={idx} style={{ display: 'flex', justifyContent: 'space-between', marginBottom: '2px' }}>
              <span style={{ fontWeight: 600, color: '#333' }}>{label}:</span>
              <span style={{ textAlign: 'right', color: '#555', marginLeft: '8px' }}>{value || '-'}</span>
            </div>
          ))}
        </div>

        {/* Auction Info */}
        <div style={{ borderTop: '1px solid #eee', paddingTop: '8px', fontSize: '12px', color: '#444' }}>
          {/* Lot Link */}
          {lot ? (
            auctionHref ? (
              <div style={{ display: 'flex', alignItems: 'center', gap: '0.4rem', lineHeight: '1' }}>
                <a
                  href={auctionHref}
                  target="_blank"
                  rel="noopener noreferrer"
                  onClick={(e) => e.stopPropagation()}
                  style={{
                    display: 'flex',
                    alignItems: 'center',
                    gap: '0.3rem',
                    padding: '4px 8px',
                    borderRadius: '4px',
                    backgroundColor: '#e3f2fd',
                    fontWeight: 600,
                    fontSize: '13px',
                    color: '#1976d2',
                    textDecoration: 'none',
                  }}
                >
                  {lot}
                  <button
                    type="button"
                    onClick={(e) => {
                      e.stopPropagation();
                      e.preventDefault();
                      copyToClipboard(auctionHref);
                      setCopied(true);
                      setTimeout(() => setCopied(false), 1000);
                    }}
                    title="Copy auction link"
                    style={{
                      border: 'none',
                      background: 'transparent',
                      cursor: 'pointer',
                      fontSize: '16px',
                      display: 'flex',
                      alignItems: 'center',
                    }}
                  >
                    {copied ? '✅' : '📋'}
                  </button>
                </a>
              </div>
            ) : (
              <button
                type="button"
                style={{ padding: '4px 8px' }}
                onClick={(e) => {
                  e.stopPropagation();
                  navigate(`/lot/${encodeURIComponent(lot)}`);
                }}
              >
                {lot}
              </button>
            )
          ) : (
            <p>
              <strong>{t('LotURL')}:</strong> -
            </p>
          )}

          <p>
            <strong>{t('AuctionIn')}:</strong> {timeLeft}
          </p>

          <p>
            <strong>{t('CurrentBid')}:</strong>{' '}
            <span style={{ color: '#d32f2f', fontWeight: 600 }}>{formatCurrency(bid)}</span>
          </p>

          {timed && startBid > 0 && (
            <p>
              <strong>{t('StartingBid')}:</strong>{' '}
              <span style={{ fontWeight: 600 }}>{formatCurrency(startBid)}</span>
            </p>
          )}

          {showBuyNow && (
            <div style={{ marginTop: '8px' }}>
              <button
                style={{
                  width: '100%',
                  backgroundColor: '#2e7d32',
                  color: 'white',
                  padding: '8px',
                  borderRadius: '6px',
                  fontWeight: 'bold',
                  fontSize: '13px',
                  cursor: 'pointer',
                  border: 'none',
                }}
              >
                {t('BuyNow')}: {formatCurrency(car.bnp ?? car.minimumBidAmount, currency)}
              </button>
            </div>
          )}
        </div>
      </div>
      {Array.isArray(auctionHistory) && auctionHistory.length > 1 && (
        <details
          className="vehicle-history-dropdown"
          onClick={(event) => event.stopPropagation()}
          style={{
            padding: '10px 14px 14px',
            borderTop: '1px solid #e5e7eb',
            background: '#fff',
          }}
        >
          <summary
            style={{ cursor: 'pointer', fontWeight: 700, color: '#1d4ed8' }}
          >
            {t('History', 'History')} ({auctionHistory.length - 1})
          </summary>
          <div style={{ display: 'grid', gap: '10px', marginTop: '10px' }}>
            {auctionHistory.slice(1).map((record) => {
              const auctionKey = String(record?.auction || '').toLowerCase();
              const auctionLabel =
                auctionKey === 'iaai'
                  ? 'IAAI'
                  : auctionKey === 'copart'
                    ? 'Copart'
                    : (record?.auction || t('Auction', 'Auction'));

              const rawLot = String(record?.lot_number || '').trim();
              const match = rawLot.match(/\/lot\/(\d+)|\/VehicleDetail\/(\d+)/i);
              const parsedLot = match ? (match[1] || match[2]) : '';
              const lotNumber =
                (auctionKey === 'iaai' ? record?.StockNumber : parsedLot) ||
                parsedLot || record?.StockNumber || rawLot || record?.id || '—';

              const branch = String(record?.BranchName || '').trim();
              const placeholders = [
                'Dream Rides', 'Virtual Lane A', 'Virtual Lane B',
                'Electric Vehicle Auctions', 'REC RIDES - Online-Exclusive',
                'Specialty Division',
              ];
              const usableBranch =
                branch && !placeholders.includes(branch) ? branch : '';
              const nameFallback = record?.Name
                ? `${record.Name}${record?.State ? ` (${String(record.State).replace(/\s/g, '')})` : ''}`
                : '';
              const location = record?.yn || usableBranch || nameFallback || branch || '—';

              const recordPath =
                `/car/${encodeURIComponent(String(record?.vin || car.vin || ''))}/` +
                `${encodeURIComponent(String(record?.slug || carSlug || ''))}/` +
                `?record_id=${encodeURIComponent(String(record?.id ?? ''))}`;

              return (
                <div
                  key={record.id}
                  style={{
                    border: '1px solid #e5e7eb',
                    borderRadius: '8px',
                    padding: '9px 10px',
                    fontSize: '13px',
                  }}
                >
                  <div style={{ fontWeight: 700 }}>
                    {auctionLabel} · {t('Lot / stock', 'Lot / stock')} {lotNumber}
                  </div>
                  <div style={{ color: '#64748b', marginTop: '3px' }}>
                    {location} · {t('Sold', 'Sold')}
                  </div>
                  <Link
                    to={recordPath}
                    onClick={(event) => event.stopPropagation()}
                    style={{
                      display: 'inline-block',
                      marginTop: '5px',
                      color: '#1d4ed8',
                      textDecoration: 'underline',
                      fontWeight: 600,
                    }}
                  >
                    {t('View record', 'View record')}
                  </Link>
                </div>
              );
            })}
          </div>
        </details>
      )}
    </div>
  );
};

export default VehicleCard;
