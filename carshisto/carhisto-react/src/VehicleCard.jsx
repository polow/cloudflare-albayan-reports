import React, { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';

const useTimeLeft = (auctionDate) => {
  const [now, setNow] = useState(() => Date.now());

  useEffect(() => {
    if (!auctionDate) return undefined;
    const id = setInterval(() => setNow(Date.now()), 60_000);
    return () => clearInterval(id);
  }, [auctionDate]);

  if (!auctionDate) return null;
  const target = new Date(auctionDate).getTime();
  if (Number.isNaN(target)) return null;
  const diff = target - now;
  if (diff <= 0) return { ended: true };
  const days = Math.floor(diff / (1000 * 60 * 60 * 24));
  const hours = Math.floor((diff / (1000 * 60 * 60)) % 24);
  const minutes = Math.floor((diff / (1000 * 60)) % 60);
  return { ended: false, days, hours, minutes };
};

const PLACEHOLDER_SRC = '/placeholder.jpg';

const VehicleCard = ({ car }) => {
  const { t, i18n } = useTranslation();

  const formatCurrency = (value) => {
    const num = Number.parseFloat(value);
    return new Intl.NumberFormat(i18n.language || 'en', {
      style: 'currency',
      currency: 'USD',
      maximumFractionDigits: 0,
    }).format(Number.isFinite(num) ? num : 0);
  };

  const formatDate = (iso) => {
    if (!iso) return '-';
    try {
      const d = new Date(iso);
      if (Number.isNaN(d.getTime())) return '-';
      return d.toLocaleString(i18n.language || undefined, {
        month: 'short',
        day: 'numeric',
        year: 'numeric',
        hour: 'numeric',
        minute: '2-digit',
      });
    } catch (e) {
      return '-';
    }
  };

  const timeLeft = useTimeLeft(car?.ad || car?.AuctionDateTime);
  const buyNowValue = Number.parseFloat(car?.bnp);
  const showBuyNow = Number.isFinite(buyNowValue) && buyNowValue > 0;

  const handleImageError = (e) => {
    if (!e.currentTarget.dataset.fallback) {
      e.currentTarget.dataset.fallback = '1';
      e.currentTarget.src = PLACEHOLDER_SRC;
    }
  };

  const odometer = car?.orr ?? car?.ODOValue;
  const odoUnit = car?.odoUnit || car?.ODOUoM || '';

  return (
    <div className="vehicle-list-card">
      <div className="vlc-image">
        <img
          src={car?.imageL1 || PLACEHOLDER_SRC}
          alt={car?.ld || car?.slug || t('Vehicle', 'Vehicle')}
          loading="lazy"
          decoding="async"
          onError={handleImageError}
        />
      </div>

      <div className="vlc-details">
        <div className="vlc-header">
          <h2 className="vlc-title">{car?.ld || t('Untitled', 'Untitled')}</h2>
          <div className="vlc-badges">
            {car?.auction && <span className="badge">{car.auction}</span>}
          </div>
        </div>

        <table className="vlc-table">
          <tbody>
            <tr>
              <td className="label">{t('VIN', 'VIN')}:</td>
              <td className="value">{car?.vin || '-'}</td>
            </tr>
            <tr>
              <td className="label">{t('Lot number', 'Lot number')}</td>
              <td className="value">{car?.lotNumber || car?.LotNumber || car?.lot_number || '-'}</td>
            </tr>
            <tr>
              <td className="label">{t('AuctionDate', 'Date of auction')}</td>
              <td className="value">{formatDate(car?.ad || car?.AuctionDateTime)}</td>
            </tr>
            <tr>
              <td className="label">{t('Location', 'Location')}</td>
              <td className="value">{car?.yn || car?.location || car?.BranchName || '-'}</td>
            </tr>
            <tr>
              <td className="label">{t('Damage', 'Damage')}</td>
              <td className="value">{car?.dd || car?.PrimaryDamageDesc || '-'}</td>
            </tr>
            <tr>
              <td className="label">{t('Odometer', 'Odometer')}</td>
              <td className="value">
                {odometer ?? '-'} {odoUnit}
              </td>
            </tr>
            <tr>
              <td className="label">{t('Seller', 'Seller')}</td>
              <td className="value">{car?.seller || car?.Seller || '-'}</td>
            </tr>
            {timeLeft && (
              <tr>
                <td className="label">{t('AuctionIn', 'Auction in')}</td>
                <td className="value">
                  {timeLeft.ended
                    ? t('AuctionEnded', 'Auction ended')
                    : t('TimeLeft', '{{d}}d {{h}}h {{m}}m', {
                        d: timeLeft.days,
                        h: timeLeft.hours,
                        m: timeLeft.minutes,
                      })}
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      <div className="vlc-action">
        <div className="vlc-price">{formatCurrency(car?.hb)}</div>
        <div className="vlc-sub">{t('PreliminaryBid', 'Preliminary bid')}</div>
        {showBuyNow && (
          <div className="vlc-buynow">
            {t('BuyNow', 'Buy now')}: {formatCurrency(car?.bnp)}
          </div>
        )}
      </div>
    </div>
  );
};

export default VehicleCard;
