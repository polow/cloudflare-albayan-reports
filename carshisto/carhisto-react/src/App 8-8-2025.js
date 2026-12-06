import React, { useEffect, useState, useCallback } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { getCars, getLocations, getmkn } from './api';
import VehicleCard from './VehicleCard';
import './App.css';

const API_BASE = 'https://word-ranch-sacramento-mexico.trycloudflare.com';

function App() {
  const { t, i18n } = useTranslation();
  const [cars, setCars] = useState([]);
  const [mknFilter, setMknFilter] = useState('');
  const [modelGroupFilter, setModelGroupFilter] = useState('');
  const [availableModelGroups, setAvailableModelGroups] = useState([]);
  const [yearRange, setYearRange] = useState([]);
  const [searchTerm, setSearchTerm] = useState('');
  const [locationFilter, setLocationFilter] = useState('');
  const [availableLocations, setAvailableLocations] = useState([]);
  const [availablemkn, setAvailablemkn] = useState([]);
  const [next, setNext] = useState(null);
  const [previous, setPrevious] = useState(null);
  const [searchParams, setSearchParams] = useSearchParams();
  const [hideSold, setHideSold] = useState(false); // 👈 NEW state
  const [buyNowMin, setBuyNowMin] = useState('');
  const [buyNowMax, setBuyNowMax] = useState('');
  const [sortOrder, setSortOrder] = useState('');
  // RTL/LTR setup
  useEffect(() => {
    const lang = i18n.language;
    const dir = lang === 'ar' ? 'rtl' : 'ltr';
    document.documentElement.lang = lang;
    document.documentElement.dir = dir;
  }, [i18n.language]);

  const predefinedYearRanges = [
    { label: '1990 - 2000', range: [1990, 2000] },
    { label: '2001 - 2010', range: [2001, 2010] },
    { label: '2011 - 2020', range: [2011, 2020] },
    { label: '2021 - 2025', range: [2021, 2025] },
  ];

  const fetchCars = useCallback((url = null) => {
  const filters = {
    mkn: mknFilter || undefined,
    modelGroup: modelGroupFilter || undefined,
    yn: locationFilter || undefined,
    lot_number: searchTerm || undefined,
    year_min: yearRange[0] || undefined,
    year_max: yearRange[1] || undefined,
    bnp_min: buyNowMin || undefined,
    bnp_max: buyNowMax || undefined,
    sort: sortOrder || undefined,
  };

  // Remove undefined or empty values
  const cleaned = Object.fromEntries(
    Object.entries(filters).filter(([_, v]) => v !== undefined && v !== '')
  );
  setSearchParams(cleaned);

  const fetchFn = url ? getCars({}, url) : getCars(cleaned);
  fetchFn
    .then(data => {
      let results = data.results || data;
      if (hideSold) {
        results = results.filter(car => !car.lotSold);
      }
      setCars(results);
      setNext(data.next);
      setPrevious(data.previous);
    })
    .catch(console.error);
}, [
  mknFilter,
  modelGroupFilter,
  locationFilter,
  searchTerm,
  yearRange,
  buyNowMin,
  buyNowMax,
  hideSold,
  sortOrder
]);

  useEffect(() => {
    fetchCars();
  }, [fetchCars, hideSold, sortOrder]);


  useEffect(() => {
    const mkn = searchParams.get('mkn') || localStorage.getItem('mkn') || '';
    const modelGroup = searchParams.get('modelGroup') || localStorage.getItem('modelGroup') || '';
    const yn = searchParams.get('yn') || localStorage.getItem('yn') || '';
    const lot_number = searchParams.get('lot_number') || localStorage.getItem('lot_number') || '';
    const year_min = searchParams.get('year_min') || localStorage.getItem('year_min');
    const year_max = searchParams.get('year_max') || localStorage.getItem('year_max');
    const bnp_min = searchParams.get('bnp_min') || '';
    const bnp_max = searchParams.get('bnp_max') || '';

    setMknFilter(mkn);
    setModelGroupFilter(modelGroup);
    setLocationFilter(yn);
    setSearchTerm(lot_number);
    setYearRange(year_min && year_max ? [parseInt(year_min), parseInt(year_max)] : []);
    setBuyNowMin(bnp_min);
    setBuyNowMax(bnp_max);
  }, [searchParams]);

  useEffect(() => {
    fetchCars();
  }, [fetchCars]);

  useEffect(() => {
    getLocations().then(setAvailableLocations).catch((err) => console.error('Failed to load locations:', err));
  }, []);

  useEffect(() => {
    getmkn().then(setAvailablemkn).catch((err) => console.error('Failed to load makes:', err));
  }, []);

  useEffect(() => {
    if (!mknFilter) return;
    fetch(`${API_BASE}/root/api/model-groups/?mkn=${encodeURIComponent(mknFilter)}`)
      .then((res) => res.json())
      .then((data) => setAvailableModelGroups(data.filter(Boolean)))
      .catch((err) => console.error('Model group fetch error:', err));
  }, [mknFilter]);

  const resetFilters = () => {
  setMknFilter('');
  setModelGroupFilter('');
  setYearRange([]);
  setLocationFilter('');
  setSearchTerm('');
  setBuyNowMin('');
  setBuyNowMax('');
  setSortOrder('');
  setHideSold(false);
  setSearchParams({});
};

  return (
    <div key={i18n.language}>
      <div className="app-container" style={{ padding: '1rem' }}>
        {/* Language Switcher */}
        <div className="mb-4">
          <button onClick={() => i18n.changeLanguage('ar')}>اللغة العربية</button>
          <button onClick={() => i18n.changeLanguage('en')}>English</button>
          <h1>{t('welcome')}</h1>
        </div>

        {/* Filters */}
        <div className="filters-container">
          <div className="filters">
            <div className="filter-group">
              <label><strong>{t("Make")}:</strong></label>
              <select value={mknFilter} onChange={(e) => setMknFilter(e.target.value)}>
                <option value="">{t("All")}</option>
                {availablemkn.map((mkn) => (
                  <option key={mkn} value={mkn}>{mkn}</option>
                ))}
              </select>
            </div>

            <div className="filter-group">
              <label><strong>{t("model")}:</strong></label>
              <select value={modelGroupFilter} onChange={(e) => setModelGroupFilter(e.target.value)}>
                <option value="">{t("All")}</option>
                {availableModelGroups.map((model) => (
                  <option key={model} value={model}>{model}</option>
                ))}
              </select>
            </div>

            <div className="filter-group">
              <label><strong>{t("Sort by Auction Date")}:</strong></label>
              <select value={sortOrder} onChange={(e) => setSortOrder(e.target.value)}>
                <option value="">{t("")}</option>
                <option value="auction_date_asc">{t("Oldest First")}</option>
                <option value="auction_date_desc">{t("Newest First")}</option>
              </select>
            </div>


            <div className="filter-group">
              <label><strong>{t("Year Range")}:</strong></label>
              <select value={JSON.stringify(yearRange)} onChange={(e) => setYearRange(JSON.parse(e.target.value))}>
                <option value="[]">{t("All")}</option>
                {predefinedYearRanges.map(({ label, range }) => (
                  <option key={label} value={JSON.stringify(range)}>{label}</option>
                ))}
              </select>
            </div>

            <div className="filter-group">
              <label><strong>{t("Location")}:</strong></label>
              <select value={locationFilter} onChange={(e) => setLocationFilter(e.target.value)}>
                <option value="">{t("All")}</option>
                {availableLocations.map((loc) => (
                  <option key={loc} value={loc}>{loc}</option>
                ))}
              </select>
            </div>

            <div className="filter-group">
              <label><strong>{t("Search Lot #")}:</strong></label>
              <input
                type="text"
                value={searchTerm}
                onChange={(e) => setSearchTerm(e.target.value)}
                placeholder={t("Enter lot number")}
              />
            </div>

            <div className="filter-group">
              <label>
                <input
                  type="checkbox"
                  checked={hideSold}
                  onChange={(e) => setHideSold(e.target.checked)}
                />
                {t("Hide Sold Vehicles")}
              </label>
            </div>

            <div className="filter-group">
              <label><strong>{t("Buy Now Min")}:</strong></label>
              <input
                type="number"
                value={buyNowMin}
                onChange={(e) => setBuyNowMin(e.target.value)}
                placeholder={t("Min")}
              />
            </div>

            <div className="filter-group">
              <label><strong>{t("Buy Now Max")}:</strong></label>
              <input
                type="number"
                value={buyNowMax}
                onChange={(e) => setBuyNowMax(e.target.value)}
                placeholder={t("Max")}
              />
            </div>


            <button className="reset-btn" onClick={resetFilters}>{t("Reset Filters")}</button>
          </div>
        </div>

        {/* Vehicles Grid */}
        <div className="grid">
          {cars.map((car) => (
            <Link to={`/car/${car.vin}/${car.slug}`} key={car.vin}>
              <VehicleCard car={car} />
            </Link>
          ))}
        </div>

        {/* Pagination */}
        <div className="pagination">
          <button disabled={!previous} onClick={() => fetchCars(previous)}>{t("Previous")}</button>
          <button disabled={!next} onClick={() => fetchCars(next)}>{t("Next")}</button>
        </div>
      </div>
    </div>
  );
}

export default App;
