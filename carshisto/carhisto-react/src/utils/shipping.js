import shipFees from '../data/ship_fees.json';

function detectBodyType(ld = '') {
  const lower = ld.toLowerCase();
  if (lower.includes('suv')) return 'SUV';
  if (lower.includes('pickup') || lower.includes('truck')) return 'PICKUP';
  return 'SEDAN';
}

// Fallback port by state abbreviation
const stateToPort = {
  CA: 'California',
  TX: 'Texas',
  GA: 'Savannah',
  WA: 'Seattle',
  NY: 'New York',
  MD: 'Baltimore'
};

export function calculateShippingEstimate(car, destinationState = 'TX') {
  if (!car || !car.yn || !car.ld) return null;

  const yard = car.yn.trim(); // e.g., "TX - HOUSTON"
  const bodyType = detectBodyType(car.ld); // SEDAN, SUV, PICKUP

  // Inland shipping
  const inlandEntry = shipFees.logistics[yard];
  const inlandFee =
    inlandEntry?.inlandShipping?.[bodyType]?.[destinationState] ?? null;

  // Sea shipping
  const portName = stateToPort[destinationState] || 'Texas';
  const seaFee =
    shipFees.port?.[portName]?.seaShipping?.[bodyType] ?? null;

  if (inlandFee == null || seaFee == null) return null;

  return inlandFee + seaFee;
}
