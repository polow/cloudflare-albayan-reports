import React from 'react';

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

  return (
    <div className="bg-white rounded-lg shadow-md overflow-hidden w-full max-w-xs mx-auto hover:scale-[1.02] transition-transform duration-200">
      <img
        src={car.imageL1 || '/placeholder.jpg'}
        alt={car.slug || 'Vehicle'}
        className="w-full h-48 object-cover bg-gray-200"
        onError={(e) => (e.target.src = '/placeholder.jpg')}
      />
      <div className="p-4 flex flex-col gap-1">
        <h2 className="text-base font-bold uppercase text-gray-900">{car.ld || 'Untitled'}</h2>
        <p className="text-sm text-gray-600"><strong>VIN:</strong> {car.vin || '-'}</p>
        <p className="text-sm text-gray-600"><strong>Auction:</strong> {car.auction || '-'}</p>
        <p className="text-sm text-gray-600"><strong>Model:</strong> {car.modelGroup || '-'}</p>
        <p className="text-sm text-gray-600"><strong>Location:</strong> {car.yn || '-'}</p>
        <p className="text-sm text-gray-600"><strong>Auction in:</strong> {getTimeLeft(car.ad)}</p>
        <p className="text-red-600 font-semibold mt-2">
          Current Bid: {formatCurrency(car.hb)}
        </p>

        {showBuyNow && (
          <p className="mt-2 bg-green-100 text-green-700 rounded-md px-3 py-1 font-semibold text-center">
            Buy Now: {formatCurrency(car.bnp)}
          </p>
        )}
      </div>
    </div>
  );
};

export default VehicleCard;
