import React, { useEffect, useState } from 'react';
import { useParams } from 'react-router-dom';
import { getCarDetail } from '../api';

const CarDetailSEOTest = () => {
  const { vin, carSlug } = useParams();
  const [car, setCar] = useState(null);

  useEffect(() => {
    getCarDetail(vin, carSlug)
      .then((data) => {
        const carData = data.car || data;
        setCar(carData);

        // 🔥 Inject SEO meta dynamically (temporary test)
        document.title = `${carData.Year || ''} ${carData.Make || ''} ${carData.Model || ''}`;

        const meta = document.querySelector("meta[name='description']");
        if (meta) {
          meta.setAttribute(
            "content",
            `${carData.Year} ${carData.Make} ${carData.Model} - VIN: ${carData.vin}`
          );
        }
      })
      .catch(console.error);
  }, [vin, carSlug]);

  // IMPORTANT: show real HTML content early
  if (!car) {
    return <div>Loading vehicle details...</div>;
  }

  return (
    <div style={{ padding: "20px" }}>
      <h1>{car.Year} {car.Make} {car.Model}</h1>

      <p><strong>VIN:</strong> {car.vin}</p>
      <p><strong>Auction:</strong> {car.auction}</p>
      <p><strong>Location:</strong> {car.BranchName}</p>
      <p><strong>Price:</strong> {car.decimalHighBidAmount}</p>

      {/* Simple image (important for SEO) */}
      {car.imageH1 && (
        <img
          src={car.imageH1}
          alt={`${car.Make} ${car.Model}`}
          style={{ maxWidth: "400px" }}
        />
      )}
    </div>
  );
};

export default CarDetailSEOTest;