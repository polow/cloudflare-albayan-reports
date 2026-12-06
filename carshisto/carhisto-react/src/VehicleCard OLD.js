// VehicleCard.js
import React from 'react';
import { LazyLoadImage } from 'react-lazy-load-image-component';
import { useTranslation } from 'react-i18next';
import { getCurrentBid } from "./utils/bid";
import 'react-lazy-load-image-component/src/effects/blur.css';

/**
 * Custom hook to calculate auction countdown
 */
const useTimeLeft = (auctionDate) => {
  const { t } = useTranslation();

  if (!auctionDate) return t('Unknown');

  let auctionTime;
  if (!isNaN(auctionDate)) {
    // If numeric (epoch seconds)
    auctionTime = new Date(parseFloat(auctionDate) * 1000);
  } else {
    auctionTime = new Date(auctionDate);
  }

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
};

/**
 * Format currency
 */
const formatCurrency = (value, currency = 'USD') => {
  const num = parseFloat(value) || 0;
  return new Intl.NumberFormat('en-US', {
    style: 'currency',
    currency,
    maximumFractionDigits: 0,
  }).format(num);
};

const VehicleCard = ({ car, currency = 'USD' }) => {
  const { t } = useTranslation();
  const bid = getCurrentBid(car);
  const showBuyNow = parseFloat(car.bnp ?? car.minimumBidAmount) > 0;
  const auctionStatus = car.lotSold ? t('Sold') : t('Available');
  const timeLeft = useTimeLeft(car.copartEpoch ?? car.AuctionDateTime);

  return (
    <div
      className="vehicle-card"
      style={{
        background: '#fff',
        borderRadius: '16px',
        boxShadow: '0 4px 16px rgba(0, 0, 0, 0.08)',
        overflow: 'hidden',
        margin: '12px',
        maxWidth: '360px',
        fontFamily: 'system-ui, sans-serif',
        display: 'flex',
        flexDirection: 'column',
      }}
    >
      {/* Image Section */}
      <div style={{ position: 'relative' }}>
        <LazyLoadImage
          src={car.imageL1 || car.imageH1 || 'https://al-bayan.ly/static/logocar.jpeg'}
          alt={car.ld || car.YearMakeModelSeries}
          effect="blur"
          onError={(e) => {
            e.target.onerror = null;
            e.target.src = 'https://al-bayan.ly/static/logocar.jpeg';
          }}
          style={{ width: '100%', height: '200px', objectFit: 'cover' }}
        />
        <span
          style={{
            position: 'absolute',
            top: '8px',
            left: '8px',
            backgroundColor: auctionStatus === t('Available') ? '#2e7d32' : '#c62828',
            color: '#fff',
            fontSize: '11px',
            fontWeight: 600,
            padding: '3px 7px',
            borderRadius: '4px',
          }}
        >
          {auctionStatus}
        </span>
      </div>

      {/* Info Section */}
      <div style={{ padding: '12px', flex: 1 }}>
        {/* Title */}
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
          {car.ld || `${car.Year} ${car.Make} ${car.Model}` || t('Untitled')}
        </h2>

        {/* Vehicle Info */}
        <div
          style={{
            fontSize: '12px',
            color: '#555',
            lineHeight: '1.4',
            marginBottom: '10px',
          }}
        >
          {[
            [t('Auction'), car.auction],
            [t('VIN'), car.vin || '-'],
            [t('Location'), car.yn ?? car.BranchName],
            [t('Condition'), car.lcd ?? car.StartsDesc],
            [t('Damage'), car.dd ?? car.PrimaryDamageDesc],
            [t('Drive'), car.drv ?? car.DriveLineTypeDesc],
            [t('Odometer'), `${car.orr ?? car.ODOValue ?? '-'} ${t('Miles')}`],
            [t('Model'), car.modelGroup ?? car.Model],
          ].map(([label, value], idx) => (
            <div
              key={idx}
              style={{
                display: 'flex',
                justifyContent: 'space-between',
                marginBottom: '2px',
              }}
            >
              <span style={{ fontWeight: 600, color: '#333' }}>{label}:</span>
              <span style={{ textAlign: 'right', color: '#555', marginLeft: '8px' }}>
                {value || '-'}
              </span>
            </div>
          ))}
        </div>

        {/* Auction Info Block */}
        <div
          style={{
            borderTop: '1px solid #eee',
            paddingTop: '8px',
            fontSize: '12px',
            color: '#444',
          }}
        >
          {car.lot_number ? (
            <a
              href={car.lot_number}
              target="_blank"
              rel="noopener noreferrer"
              style={{
                display: 'inline-block',
                padding: '5px 10px',
                margin: '4px 0',
                backgroundColor: '#e3f2fd',
                color: '#0d47a1',
                fontWeight: '600',
                borderRadius: '4px',
                textDecoration: 'none',
                fontSize: '12px',
                border: '1px solid #90caf9',
                wordBreak: 'break-all',
              }}
            >
              {t('ViewLot')}
            </a>
          ) : (
            <p>
              <strong>{t('LotURL')}:</strong> -
            </p>
          )}

          <p>
            <strong>{t('AuctionIn')}:</strong> {timeLeft}
          </p>
          <p>
            <strong>{t("CurrentBid")}:</strong>{" "}
            <span style={{ color: "#d32f2f", fontWeight: 600 }}>
            {formatCurrency(bid)}
            </span>
          </p>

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
    </div>
  );
};

export default VehicleCard;
