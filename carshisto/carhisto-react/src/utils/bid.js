// src/utils/bid.js

const amount = (v) => {
  const n = Number(v);
  return Number.isFinite(n) && n > 0 ? n : 0;
};

/**
 * Get the current bid for a car.
 * - Copart: currentBid (the sold price once the lot is sold), else hb.
 * - Otherwise use decimalHighBidAmount.
 * - If all are missing, fallback to 0.
 */
export const getCurrentBid = (car) => {
  if (!car) return 0;
  return amount(car.currentBid) || amount(car.hb) || amount(car.decimalHighBidAmount);
};

/**
 * Buy-now price: Copart's buyTodayBid is the offer the seller wants when the
 * final bid was rejected, so it wins over the static bnp figure.
 */
export const getBuyNow = (car) => {
  if (!car) return 0;
  return amount(car.buyTodayBid) || amount(car.bnp) || amount(car.buyNowAmount);
};

/**
 * Whether the seller's reserve price has been met ('met' | 'notMet' | null).
 */
export const getReserveStatus = (car) => {
  const raw = String(car?.sellerReserveMet ?? '').trim().toLowerCase();
  if (['true', 'yes', 'y', 't', '1'].includes(raw)) return 'met';
  if (['false', 'no', 'n', 'f', '0'].includes(raw)) return 'notMet';
  return null;
};

export const isTimedAuction = (car) =>
  !!car && (car.timedAuctionInd === true || String(car.timedAuctionInd).toLowerCase() === 'true');

export const getStartBid = (car) => {
  const v = Number(car?.startBid);
  return Number.isFinite(v) ? v : 0;
};
