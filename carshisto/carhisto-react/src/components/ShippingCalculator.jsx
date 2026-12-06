// import React, { useState, useEffect } from 'react';
// import shipFees from './ship_fees.json'; // Make sure path is correct


// const normalizeYardName = (ynRaw) => {
//   const raw = ynRaw?.toUpperCase().replace(/\s+/g, '');
//   const logisticsKeys = Object.keys(shipFees.logistics);

//   // Try full match first
//   for (const key of logisticsKeys) {
//     if (key.toUpperCase() === ynRaw?.toUpperCase()) return key;
//   }

//   // Try suffix fuzzy match
//   const suffix = ynRaw?.split(' - ')[1]?.trim().toUpperCase().replace(/\s+/g, '');
//   for (const key of logisticsKeys) {
//     const normalizedKey = key.toUpperCase().replace(/\s+/g, '');
//     if (normalizedKey === suffix || suffix?.includes(normalizedKey) || normalizedKey.includes(suffix)) {
//       return key;
//     }
//   }

//   return null;
// };


// const getShippingEstimate = (yard, bodyStyle) => {
//   const logistics = shipFees.logistics;
//   const ports = shipFees.port;

//   if (!yard || !bodyStyle || !logistics[yard]) return [];

//   let inlandRates;

//   if (bodyStyle.toUpperCase() === 'OVERSIZED_PICKUP') {
//     const baseRates = logistics[yard].inlandShipping?.['PICKUP'];
//     if (!baseRates) return [];

//     // Add $200 to non-zero inland rates
//     inlandRates = Object.fromEntries(
//       Object.entries(baseRates).map(([port, price]) => [
//         port,
//         price > 0 ? price + 200 : 0,
//       ])
//     );
//   } else {
//     inlandRates = logistics[yard].inlandShipping?.[bodyStyle.toUpperCase()];
//     if (!inlandRates) return [];
//   }

//   const validPorts = [];

//   for (const [portName, portData] of Object.entries(ports)) {
//     const stateCode = getStateCode(portName);
//     const seaFee = portData.seaShipping?.[bodyStyle.toUpperCase()];
//     const inlandFee = inlandRates[stateCode];

//     if (seaFee != null && inlandFee != null && inlandFee > 0) {
//       validPorts.push({
//         port: portName,
//         inland: inlandFee,
//         sea: seaFee,
//         total: inlandFee + seaFee,
//       });
//     }
//   }

//   return validPorts;
// };




// const ShippingCalculator = ({ car }) => {
//   const [bid, setBid] = useState(car.hb || 0);
//   const [validPorts, setValidPorts] = useState([]);

//   const fee = calculateAuctionFee(bid); // Use your tiered function here
//   const baseCost = bid + fee;

//   useEffect(() => {
//     const results = getShippingEstimate(car.yn, car.bstl);
//     setValidPorts(results);
//   }, [car.yn, car.bstl]);

//   return (
//     <div style={{ padding: '1rem', border: '1px solid #ccc', borderRadius: '8px' }}>
//       <h3>Shipping Estimate from Yard: {car.yn}</h3>

//       <div style={{ marginBottom: '1rem' }}>
//         <label>Bid Amount: </label>
//         <input
//           type="number"
//           value={bid}
//           onChange={(e) => setBid(Number(e.target.value))}
//           style={{ marginLeft: '10px' }}
//         />
//       </div>

//       <p><strong>Body Style:</strong> {car.bstl}</p>
//       <p><strong>Auction Fee:</strong> ${fee}</p>

//       {validPorts.length > 0 ? (
//         <div>
//           <h4>Available Ports:</h4>
//           <ul>
//             {validPorts.map(({ port, inland, sea, total }) => (
//               <li key={port}>
//                 {/* <strong>{port}</strong>: Inland Shipping ${inland}, Sea Shipping ${sea}, Total ${total} */}
//                 <br />
//                 {/* Grand Total Estimate: ${baseCost + total} */}
//               </li>
//             ))}
//           </ul>
//         </div>
//       ) : (
//         <p style={{ color: 'red' }}>
//           No shippingddddd data available for yard "{car.yn}" and body style "{car.bstl}".
//         </p>
//       )}
//     </div>
//   );
// };

// export default ShippingCalculator;
