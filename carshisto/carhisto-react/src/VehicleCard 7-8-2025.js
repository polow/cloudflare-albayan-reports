import React from 'react';
import { LazyLoadImage } from 'react-lazy-load-image-component';
import 'react-lazy-load-image-component/src/effects/blur.css';

const getTimeLeft = (auctionDate) => {
  if (!auctionDate) return 'Unknown';
  const now = new Date();
  const auctionTime = new Date(auctionDate);
  const diffMs = auctionTime - now;

  if (diffMs <= 0) return 'Auction ended';

  const days = Math.floor(diffMs / (1000 * 60 * 60 * 24));
  const hours = Math.floor((diffMs / (1000 * 60 * 60)) % 24);
  const minutes = Math.floor((diffMs / (1000 * 60)) % 60);

  return `${days}d ${hours}h ${minutes}m`;
};

const formatCurrency = (value) => {
  const num = parseFloat(value) || 0;
  return new Intl.NumberFormat('en-US', {
    style: 'currency',
    currency: 'USD',
    maximumFractionDigits: 0,
  }).format(num);
};

const VehicleCard = ({ car }) => {
  const showBuyNow = parseFloat(car.bnp) > 0;
  const auctionStatus = car.lotSold ? 'Sold' : 'Available';

  return (
    <div
      style={{
        background: '#fff',
        borderRadius: '16px',
        boxShadow: '0 6px 20px rgba(0, 0, 0, 0.1)',
        overflow: 'hidden',
        margin: '16px',
        width: '100%',
        maxWidth: '380px',
        fontFamily: 'system-ui, sans-serif',
        display: 'flex',
        flexDirection: 'column',
        transition: 'transform 0.3s ease, box-shadow 0.3s ease',
        cursor: 'pointer',
      }}
      className="vehicle-card"
    >
      <div style={{ position: 'relative' }}>
        <LazyLoadImage
          src={car.imageL1 || 'https://via.placeholder.com/400x300?text=No+Image'}
          alt={car.ld}
          effect="blur"
          onError={(e) => {
            e.target.onerror = null;
            e.target.src = 'https://via.placeholder.com/400x300?text=No+Image';
          }}
          style={{ width: '100%', height: '220px', objectFit: 'cover' }}
        />
        <span
          style={{
            position: 'absolute',
            top: '8px',
            left: '8px',
            backgroundColor: auctionStatus === 'Available' ? '#2e7d32' : '#c62828',
            color: '#fff',
            fontSize: '12px',
            fontWeight: 600,
            padding: '4px 8px',
            borderRadius: '4px',
          }}
        >
          {auctionStatus}
        </span>
      </div>

      <div style={{ padding: '16px', flex: 1 }}>
        <h2
          style={{
            fontSize: '18px',
            fontWeight: 700,
            marginBottom: '10px',
            textTransform: 'uppercase',
            color: '#222',
          }}
        >
          {car.ld || 'Untitled'}
        </h2>

        <div style={{ fontSize: '14px', color: '#555', lineHeight: '1.6' }}>
          <p><strong>VIN:</strong> {car.vin || '-'}</p>
          <p><strong>Location:</strong> {car.yn || '-'}</p>
          <p><strong>Lot number:</strong> {car.lot_number || '-'}</p>
          <p><strong>Model:</strong> {car.modelGroup || '-'}</p>
          <p><strong>Auction:</strong> {car.auction || '-'}</p>
          <p><strong>Auction in:</strong> {getTimeLeft(car.ad)}</p>
        </div>

        <div style={{ marginTop: '12px' }}>
          <span
            style={{
              fontSize: '16px',
              fontWeight: 'bold',
              color: '#d32f2f',
            }}
          >
            Current Bid: {formatCurrency(car.hb)}
          </span>
        </div>

        {showBuyNow && (
          <div
            style={{
              marginTop: '10px',
              padding: '10px',
              backgroundColor: '#e8f5e9',
              borderRadius: '6px',
              textAlign: 'center',
              fontSize: '15px',
              color: '#2e7d32',
              fontWeight: 600,
            }}
          >
            Buy Now: {formatCurrency(car.bnp)}
          </div>
        )}
      </div>
    </div>
  );
};

export default VehicleCard;
