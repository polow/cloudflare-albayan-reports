import React, { useEffect, useState } from 'react';
import { useParams, useNavigate } from 'react-router-dom';
import { getCarDetail } from '../api';
import ImageCarousel from '../components/ImageCarousel';
import VehicleDetails from '../components/VehicleDetails';
import { useTranslation } from 'react-i18next';
import { Helmet } from 'react-helmet-async';
import { calculateShipping } from '../utils/shipping';



const getCarTitle = (car) => {
  if (!car) return "Loading Car Details...";
  
  // Try Copart field, then IAAI field, then a fallback
  const title = car.ld || car.YearMakeModelSeries || `${car.mkn} ${car.modelGroup}`;
  
  return title || "Vehicle Details";
};



const CarDetailPage = () => {
  const { vin, carSlug } = useParams();
  const [car, setCar] = useState(null);
  const [buyerOffers, setBuyerOffers] = useState([]);
  const [shippingEstimate, setShippingEstimate] = useState(null);
  const { t, i18n } = useTranslation();
  const navigate = useNavigate();

  // Auction-aware title warnings. IAAI stores the relevant status across a few
  // fields (Title, TitleBrand, TitleSaleDoc, PrimaryDamageDesc) and often
  // without spaces (e.g. "PartsOnly"), so normalize before matching.
  const auction = String(car?.auction || '').toUpperCase();
  const normalizeTitle = (value) =>
    String(value || '').toUpperCase().replace(/[^A-Z0-9]/g, '');
  const findTitleMatch = (values, keywords) => {
    for (const value of values) {
      const normalized = normalizeTitle(value);
      if (normalized && keywords.some((keyword) => normalized.includes(keyword))) {
        return value;
      }
    }
    return null;
  };

  const iaaiTitleMatch =
    auction === 'IAAI'
      ? findTitleMatch(
          [car?.TitleSaleDoc, car?.TitleBrand, car?.PrimaryDamageDesc],
          ['PARTSONLY', 'REPOSS', 'BILL OF SALE']
        )
      : null;
  const copartTitleMatch =
    auction === 'COPART'
      ? findTitleMatch(
          [car?.td],
          ['PARTSONLY', 'BILLOFSALE', 'NOTITLELETTER', 'LIEN']
        )
      : null;

  const isIaaiTitleWarning = Boolean(iaaiTitleMatch);
  const isCopartTitleWarning = Boolean(copartTitleMatch);

  useEffect(() => {
    getCarDetail(vin, carSlug)
      .then((data) => {
        const carData = data.car || data;
        setCar(carData);
        setBuyerOffers(data.buyerOffers || []);
        const estimate = calculateShipping(carData);
        setShippingEstimate(estimate);
      })
      .catch(console.error);
  }, [vin, carSlug]);

  // if (!car) return <p className="text-center text-gray-500 py-8">Loading...</p>;
  const pageTitle = getCarTitle(car);

  return (
    <div className="max-w-6xl mx-auto px-4 py-6">
      {car && (
        <Helmet>
          {/* This is what Googlebot reads first */}
          <title>{`${pageTitle} | VIN: ${car.vin || vin} | Al-Bayan Cars`}</title>
          <meta name="description" content={`Check out this ${car.ld}. Lot number ${car.lot_number}. View shipping estimates and auction details at Albayan Auctions.`} />
          
          {/* Important for Social Media and Rich Snippets */}
          <meta property="og:title" content={pageTitle} />
          <meta property="og:image" content={car.imageH1} />
        </Helmet>
      )}
      <div className="max-w-6xl mx-auto px-4 py-6">
        <div className="flex justify-between items-center mb-4">
          <div className="flex gap-2">
            <button onClick={() => i18n.changeLanguage('ar')} className="btn">اللغة العربية</button>
            <button onClick={() => i18n.changeLanguage('en')} className="btn">English</button>
          </div>
          <button
            onClick={() => navigate(-1)}
            className="text-blue-600 hover:underline"
          >
            ← Back to Listings
          </button>
        </div>

        <h1 className="text-2xl font-bold mb-4">{pageTitle}</h1>

        {isIaaiTitleWarning && (
          <div
            role="alert"
            className="mb-4 p-4 bg-red-100 border border-red-400 rounded"
          >
            <p className="text-red-800 font-bold">
              ⚠️ {t('IAAITitleWarning.Title', 'Title status prevents bidding')}
            </p>
            <p className="text-red-700 text-sm mt-1">
              {t(
                'IAAITitleWarning.Body',
                'You cannot bid on this vehicle because of its reported title/condition status: {{title}}',
                { title: iaaiTitleMatch }
              )}
            </p>
          </div>
        )}
        {!isIaaiTitleWarning && isCopartTitleWarning && (
          <div
            role="alert"
            className="mb-4 p-4 bg-yellow-100 border border-yellow-400 rounded"
          >
            <p className="text-yellow-800 font-bold">
              ⚠️ {t('CopartTitleWarning.Title', 'Title issue warning')}
            </p>
            <p className="text-yellow-700 text-sm mt-1">
              {t(
                'CopartTitleWarning.Body',
                "There may be an issue with this vehicle's title. Please review carefully before bidding. Status: {{title}}",
                { title: copartTitleMatch }
              )}
            </p>
          </div>
        )}

        <ImageCarousel car={car} />

        <VehicleDetails car={car} />

        {shippingEstimate !== null && (
          <div className="mt-6 p-4 bg-blue-100 border border-blue-300 rounded">
            <p className="text-blue-900 font-semibold">
              Estimated Shipping Fee: ${shippingEstimate.toLocaleString()}
            </p>
          </div>
        )}

        {buyerOffers.length > 0 && (
          <div className="mt-6">
            <h2 className="text-xl font-semibold mb-2">{t('BuyerOffers','Buyer Offers')}</h2>
            <ul className="space-y-2">
              {buyerOffers.map((offer, index) => (
                <li
                  key={index}
                  className={`p-3 rounded ${
                    offer.amount >= car.hb
                      ? 'bg-green-100 border border-green-300 text-green-900'
                      : 'bg-red-100 border border-red-300 text-red-900'
                  }`}
                >
                  Buyer #{offer.buyer_id}: ${offer.amount.toLocaleString()}
                </li>
              ))}
            </ul>
          </div>
        )}
      </div>
      </div>
    );
  };

export default CarDetailPage;
