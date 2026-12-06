import React, { useState, useMemo } from 'react';
import { useTranslation } from 'react-i18next';

// Mock data (keep as is, or import from a JSON file)
const shipFees = {
  logistics: {
    "TN - LEBANON": {
      inlandShipping: {
        SEDAN: { CA: 1000, NY: 725, GA: 500, TX: 800, WA: 1200, MD: 725 },
        SUV: { CA: 1100, NY: 750, GA: 520, TX: 850, WA: 1250, MD: 750 },
        PICKUP: { CA: 1200, NY: 775, GA: 540, TX: 900, WA: 1300, MD: 775 },
        "OVERSIZED PICKUP": { CA: 1300, NY: 800, GA: 560, TX: 950, WA: 1350, MD: 800 }
      }
    },
    "TN - CHATTANOOGA": {
      inlandShipping: {
        SEDAN: { CA: 1050, NY: 700, GA: 480, TX: 820, WA: 1230, MD: 710 },
        SUV: { CA: 1150, NY: 720, GA: 500, TX: 870, WA: 1280, MD: 730 },
        PICKUP: { CA: 1250, NY: 740, GA: 520, TX: 920, WA: 1330, MD: 750 },
        "OVERSIZED PICKUP": { CA: 1350, NY: 760, GA: 540, TX: 970, WA: 1380, MD: 770 }
      }
    },
    "GA - ATLANTA": {
      inlandShipping: {
        SEDAN: { CA: 1500, NY: 900, GA: 100, TX: 1100, WA: 1800, MD: 850 },
        SUV: { CA: 1600, NY: 920, GA: 120, TX: 1150, WA: 1900, MD: 870 },
        PICKUP: { CA: 1700, NY: 940, GA: 140, TX: 1200, WA: 2000, MD: 890 },
        "OVERSIZED PICKUP": { CA: 1800, NY: 960, GA: 160, TX: 1250, WA: 2100, MD: 910 }
      }
    }
  },
  port: {
    "Port of Savannah": {
      stateCode: "GA",
      seaShipping: { SEDAN: 1500, SUV: 1600, PICKUP: 1700, "OVERSIZED PICKUP": 1800 }
    },
    "Port of Houston (Texas)": {
      stateCode: "TX",
      seaShipping: { SEDAN: 1400, SUV: 1500, PICKUP: 1600, "OVERSIZED PICKUP": 1700 }
    },
    "Port of Long Beach (California)": {
      stateCode: "CA",
      seaShipping: { SEDAN: 1800, SUV: 1900, PICKUP: 2000, "OVERSIZED PICKUP": 2100 }
    },
    "Port of Seattle": {
      stateCode: "WA",
      seaShipping: { SEDAN: 1900, SUV: 2000, PICKUP: 2100, "OVERSIZED PICKUP": 2200 }
    },
    "Port of New York": {
      stateCode: "NY",
      seaShipping: { SEDAN: 1600, SUV: 1700, PICKUP: 1800, "OVERSIZED PICKUP": 1900 }
    },
    "Port of Baltimore": {
      stateCode: "MD",
      seaShipping: { SEDAN: 1550, SUV: 1650, PICKUP: 1750, "OVERSIZED PICKUP": 1850 }
    }
  }
};

/**
 * Calculate auction fee based on bid amount.
 */
const calculateAuctionFee = (bid) => {
  if (bid === 0) return 0;

  const tiers = [
    { max: 99.99, fee: 146 },
    { max: 199.99, fee: 220 },
    { max: 299.99, fee: 255 },
    { max: 349.99, fee: 280 },
    { max: 399.99, fee: 295 },
    { max: 449.99, fee: 320 },
    { max: 499.99, fee: 330 },
    { max: 549.99, fee: 355 },
    { max: 599.99, fee: 365 },
    { max: 699.99, fee: 380 },
    { max: 799.99, fee: 405 },
    { max: 899.99, fee: 425 },
    { max: 999.99, fee: 440 },
    { max: 1199.99, fee: 480 },
    { max: 1299.99, fee: 500 },
    { max: 1399.99, fee: 515 },
    { max: 1499.99, fee: 530 },
    { max: 1599.99, fee: 555 },
    { max: 1699.99, fee: 570 },
    { max: 1799.99, fee: 590 },
    { max: 1999.99, fee: 610 },
    { max: 2399.99, fee: 645 },
    { max: 2499.99, fee: 680 },
    { max: 2999.99, fee: 715 },
    { max: 3499.99, fee: 760 },
    { max: 3999.99, fee: 810 },
    { max: 4499.99, fee: 870 },
    { max: 4999.99, fee: 895 },
    { max: 5499.99, fee: 920 },
    { max: 5999.99, fee: 945 },
    { max: 6499.99, fee: 990 },
    { max: 6999.99, fee: 1010 },
    { max: 7499.99, fee: 1045 },
    { max: 7999.99, fee: 1065 },
    { max: 8499.99, fee: 1105 },
    { max: 8999.99, fee: 1125 },
    { max: 9499.99, fee: 1125 },
    { max: 9999.99, fee: 1125 },
    { max: 11499.99, fee: 1155 },
    { max: 11999.99, fee: 1165 },
    { max: 12499.99, fee: 1180 },
    { max: 14999.99, fee: 1195 },
  ];

  // Check if bid is within tiered fees
  for (const tier of tiers) {
    if (bid <= tier.max) return tier.fee;
  }

  // For bids above 15,000
  if (bid <= 16000) return 310;
  return 310;
};

/**
 * Get the best shipping estimate (lowest total) by checking all ports.
 */
const getShippingEstimate = (yard, bodyStyle) => {
  if (!yard || !bodyStyle) return null;

  const logistics = shipFees.logistics[yard];
  if (!logistics || !logistics.inlandShipping) return null;

  const inlandRates = logistics.inlandShipping[bodyStyle];
  if (!inlandRates) return null;

  let bestEstimate = null;

  for (const [portName, portData] of Object.entries(shipFees.port)) {
    const seaFee = portData.seaShipping[bodyStyle];
    const inlandFee = inlandRates[portData.stateCode];

    if (seaFee == null || inlandFee == null) continue;

    const total = seaFee + inlandFee;

    if (!bestEstimate || total < bestEstimate.total) {
      bestEstimate = {
        port: portName,
        inland: inlandFee,
        sea: seaFee,
        total
      };
    }
  }

  return bestEstimate;
};

const ShippingCalculator = ({ car = {} }) => {
  const { t } = useTranslation();
  const [bid, setBid] = useState(car.hb || 0);
  const [bodyStyle, setBodyStyle] = useState(car.bstl || 'SEDAN');
  const yard = car.yn || car.BranchName || '';

  const auctionFee = useMemo(() => calculateAuctionFee(bid), [bid]);
  const baseCost = useMemo(() => bid + auctionFee, [bid, auctionFee]);

  const shipping = useMemo(() => getShippingEstimate(yard, bodyStyle.toUpperCase()), [yard, bodyStyle]);

  return (
    <div className="p-6 border border-gray-300 rounded-lg shadow-md max-w-md mx-auto my-8 bg-white font-inter">
      <h3 className="text-2xl font-semibold mb-4 text-gray-800">
        Shipping Estimate from Yard: <span className="text-blue-600">{yard || 'N/A'}</span>
      </h3>

      <div className="mb-4 flex items-center">
        <label htmlFor="bid-amount" className="text-lg font-medium text-gray-700 w-32">
          {t('BidAmount', 'Bid Amount')}:
        </label>
        <input
          id="bid-amount"
          type="number"
          min="0"
          value={bid}
          onChange={(e) => setBid(Number(e.target.value))}
          className="ml-4 p-2 border border-gray-300 rounded-md focus:outline-none focus:ring-2 focus:ring-blue-500 flex-grow"
        />
      </div>

      <div className="mb-4 flex items-center">
        <label htmlFor="body-style" className="text-lg font-medium text-gray-700 w-32">
          Body Style:
        </label>
        <select
          id="body-style"
          value={bodyStyle}
          onChange={(e) => setBodyStyle(e.target.value)}
          className="ml-4 p-2 border border-gray-300 rounded-md bg-white focus:outline-none focus:ring-2 focus:ring-blue-500 flex-grow"
        >
          {["SEDAN", "SUV", "PICKUP", "OVERSIZED PICKUP"].map((style) => (
            <option key={style} value={style}>
              {style}
            </option>
          ))}
        </select>
      </div>

      <p className="mb-2 text-gray-700">
        <strong className="font-semibold">{t('AuctionFee','Auction Fee')}:</strong>{" "}
        <span className="text-green-600">${auctionFee.toFixed(2)}</span>
      </p>

      {shipping ? (
        <>
          <p className="mb-2 text-gray-700">
            <strong className="font-semibold">{t('NearestPort','Nearest Port')}:</strong> {shipping.port}
          </p>
          <p className="mb-2 text-gray-700">
            <strong className="font-semibold">Sea Shipping Fee:</strong>{" "}
            ${shipping.sea.toFixed(2)}
          </p>
          <p className="mb-2 text-gray-700">
            <strong className="font-semibold">Inland Shipping Fee:</strong>{" "}
            ${shipping.inland.toFixed(2)}
          </p>
          <p className="mt-4 text-lg font-bold text-gray-800">
            Total Shipping Cost: ${shipping.total.toFixed(2)}
          </p>
          <p className="mt-2 text-lg font-bold text-gray-900">
            Total Cost (Bid + Auction Fee + Shipping): ${(baseCost + (shipping?.total || 0)).toFixed(2)}
          </p>
        </>
      ) : (
        <p className="text-red-500 font-semibold mt-4">No shipping data available for this yard and body style.</p>
      )}
    </div>
  );
};

export default ShippingCalculator;
