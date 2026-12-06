import React, { useEffect, useState, useCallback } from 'react';
import { Link, useSearchParams, useLocation } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { getCars, getLocations, getmkn } from './api';
import VehicleCard from './VehicleCard';
import ReactGA from 'react-ga4';
import './App.css';

const GA_TRACKING_ID = 'G-DYGG8KTRSN'; // Your GA4 ID
const API_BASE = process.env.REACT_APP_BASE_API;

function App() {
  const { t, i18n } = useTranslation();
  const location = useLocation();
  const [searchParams, setSearchParams] = useSearchParams();

  // --- Filters & State ---
  const [cars, setCars] = useState([]);
  const [filteredCount, setFilteredCount] = useState(0);
  const [mknFilter, setMknFilter] = useState(localStorage.getItem('mkn') || '');
  const [modelGroupFilter, setModelGroupFilter] = useState(localStorage.getItem('modelGroup') || '');
  const [availableModelGroups, setAvailableModelGroups] = useState([]);
  const [yearMin, setYearMin] = useState(localStorage.getItem('yearMin') || '');
  const [yearMax, setYearMax] = useState(localStorage.getItem('yearMax') || '');
  const [searchTerm, setSearchTerm] = useState(localStorage.getItem('lot_number') || '');
  const [locationFilter, setLocationFilter] = useState(localStorage.getItem('yn') || '');
  const [availableLocations, setAvailableLocations] = useState([]);
  const [availablemkn, setAvailablemkn] = useState([]);
  const [next, setNext] = useState(null);
  const [previous, setPrevious] = useState(null);
  const [hideSold, setHideSold] = useState(localStorage.getItem('hideSold') === 'true');
  const [buyNowMin, setBuyNowMin] = useState(localStorage.getItem('bnp_min') || '');
  const [buyNowMax, setBuyNowMax] = useState(localStorage.getItem('bnp_max') || '');
  const [sortOrder, setSortOrder] = useState(localStorage.getItem('sortOrder') || '');
  const [auctionFilter, setAuctionFilter] = useState(JSON.parse(localStorage.getItem('auctionFilter') || '[]'));
  const [driveWheelFilter, setDriveWheelFilter] = useState(localStorage.getItem('driveWheelFilter') || '');
  const [hasKeyFilter, setHasKeyFilter] = useState(localStorage.getItem('hasKey') || '');
  const [hasKeyCopart, setHasKeyCopart] = useState(localStorage.getItem('hasKeyCopart') || '');
  const [hasKeyIaai, setHasKeyIaai] = useState(localStorage.getItem('hasKeyIaai') || '');

  const availableDriveWheels = [
    { label: 'All', value: '' },
    { label: 'FWD', value: 'FWD' },
    { label: 'RWD', value: 'RWD' },
    { label: 'AWD/4x4', value: 'AWD' },
  ];

  // --- GA Initialization ---
  useEffect(() => {
    ReactGA.initialize(GA_TRACKING_ID);
  }, []);

  // --- Track pageviews ---
  useEffect(() => {
    ReactGA.send({ hitType: 'pageview', page: location.pathname + location.search });
  }, [location]);

  // --- RTL/LTR ---
  useEffect(() => {
    const lang = i18n.language;
    document.documentElement.lang = lang;
    document.documentElement.dir = lang === 'ar' ? 'rtl' : 'ltr';
  }, [i18n.language]);

  useEffect(() => { i18n.changeLanguage('en'); }, []);

  // --- Fetch Cars ---
  const fetchCars = useCallback((url = null) => {
    const filters = {
      auction: auctionFilter.length ? auctionFilter.join(',') : undefined,
      mkn: mknFilter || undefined,
      modelGroup: modelGroupFilter || undefined,
      yn: locationFilter || undefined,
      lot_number: searchTerm || undefined,
      year_min: yearMin || undefined,
      year_max: yearMax || undefined,
      bnp_min: buyNowMin || undefined,
      bnp_max: buyNowMax || undefined,
      sort: sortOrder || undefined,
      hide_sold: hideSold ? true : undefined,
      drive: driveWheelFilter || undefined,
  // Send per-auction params; include generic for backward compatibility
  has_key_copart: hasKeyCopart || undefined,
  has_key_iaai: hasKeyIaai || undefined,
  has_key: hasKeyFilter || undefined,
    };

    getCars(filters, url)
      .then(data => {
        const results = data.results || data;
        setCars(results);
        setNext(data.next);
        setPrevious(data.previous);
        setFilteredCount(data.count !== undefined ? data.count : results.length);
      })
      .catch(console.error);
  }, [
    auctionFilter, mknFilter, modelGroupFilter, locationFilter, searchTerm,
    yearMin, yearMax, buyNowMin, buyNowMax, hideSold, sortOrder, driveWheelFilter,
    hasKeyFilter, hasKeyCopart, hasKeyIaai
  ]);

  useEffect(() => { fetchCars(); }, [fetchCars]);

  // --- Persist filters ---
  useEffect(() => { localStorage.setItem('mkn', mknFilter); }, [mknFilter]);
  useEffect(() => { localStorage.setItem('modelGroup', modelGroupFilter); }, [modelGroupFilter]);
  useEffect(() => { localStorage.setItem('yn', locationFilter); }, [locationFilter]);
  useEffect(() => { localStorage.setItem('lot_number', searchTerm); }, [searchTerm]);
  useEffect(() => { localStorage.setItem('yearMin', yearMin); }, [yearMin]);
  useEffect(() => { localStorage.setItem('yearMax', yearMax); }, [yearMax]);
  useEffect(() => { localStorage.setItem('bnp_min', buyNowMin); }, [buyNowMin]);
  useEffect(() => { localStorage.setItem('bnp_max', buyNowMax); }, [buyNowMax]);
  useEffect(() => { localStorage.setItem('hideSold', hideSold); }, [hideSold]);
  useEffect(() => { localStorage.setItem('sortOrder', sortOrder); }, [sortOrder]);
  useEffect(() => { localStorage.setItem('driveWheelFilter', driveWheelFilter); }, [driveWheelFilter]);
  useEffect(() => { localStorage.setItem('hasKey', hasKeyFilter); }, [hasKeyFilter]);
  useEffect(() => { localStorage.setItem('hasKeyCopart', hasKeyCopart); }, [hasKeyCopart]);
  useEffect(() => { localStorage.setItem('hasKeyIaai', hasKeyIaai); }, [hasKeyIaai]);
  useEffect(() => { localStorage.setItem('auctionFilter', JSON.stringify(auctionFilter)); }, [auctionFilter]);

  // --- Track filter events ---
  const handleSearchTermChange = (e) => {
    setSearchTerm(e.target.value);
    ReactGA.event({ category: 'Filters', action: 'Search Lot Number', label: e.target.value });
  };

  const handleAuctionToggle = (auction) => {
    let newFilter = auctionFilter.includes(auction)
      ? auctionFilter.filter(a => a !== auction)
      : [...auctionFilter, auction];
    setAuctionFilter(newFilter);
    ReactGA.event({ category: 'Filters', action: 'Toggle Auction', label: auction });
  };

  const handleVehicleClick = (car) => {
    ReactGA.event({ category: 'Vehicles', action: 'Click Vehicle', label: car.vin });
  };

  // --- Load locations & makes ---
  useEffect(() => { getLocations().then(setAvailableLocations).catch(console.error); }, []);
  useEffect(() => { getmkn().then(setAvailablemkn).catch(console.error); }, []);

  useEffect(() => {
    if (!mknFilter) return;
    const url = `${API_BASE}/root/api/model-groups/?mkn=${encodeURIComponent(mknFilter)}`;
    fetch(url)
      .then(res => res.ok ? res.json() : Promise.reject(`HTTP ${res.status}`))
      .then(setAvailableModelGroups)
      .catch(console.error);
  }, [mknFilter]);

  // --- Reset Filters ---
  const resetFilters = () => {
    const keys = ['mkn','modelGroup','yearMin','yearMax','yn','lot_number','bnp_min','bnp_max','sortOrder','hideSold','auctionFilter','driveWheelFilter','hasKey','hasKeyCopart','hasKeyIaai'];
    keys.forEach(k => localStorage.removeItem(k));

    setAuctionFilter([]);
    setMknFilter('');
    setModelGroupFilter('');
    setYearMin('');
    setYearMax('');
    setLocationFilter('');
    setSearchTerm('');
    setBuyNowMin('');
    setBuyNowMax('');
    setSortOrder('');
    setHideSold(false);
    setDriveWheelFilter('');
    setHasKeyFilter('');
    setHasKeyCopart('');
    setHasKeyIaai('');
    setSearchParams({});
  };

  return (
    <div key={i18n.language}>
      <div className="app-container" style={{ padding: '1rem' }}>
        <div className="mb-4">
          <button onClick={() => i18n.changeLanguage('ar')}>اللغة العربية</button>
          <button onClick={() => i18n.changeLanguage('en')}>English</button>
          <h1>{t('welcome')}</h1>
        </div>

        {/* Two-column layout: Sidebar (filters) + Main content (list) */}
        <div className="two-col">
          <aside className="sidebar">
            <div className="filters-container">
              <div className="filters">
            {/* Make */}
            <div className="filter-group">
              <label><strong>{t("Make")}:</strong></label>
              <select value={mknFilter} onChange={e => setMknFilter(e.target.value)}>
                <option value="">{t("All")}</option>
                {availablemkn.map(mkn => <option key={mkn} value={mkn}>{mkn}</option>)}
              </select>
            </div>

            {/* Model */}
            <div className="filter-group">
              <label><strong>{t("Model")}:</strong></label>
              <select value={modelGroupFilter} onChange={e => setModelGroupFilter(e.target.value)}>
                <option value="">{t("All")}</option>
                {availableModelGroups.map(model => <option key={model} value={model}>{model}</option>)}
              </select>
            </div>

            {/* Drive */}
            <div className="filter-group">
              <label><strong>{t("DriveTrain")}:</strong></label>
              <select value={driveWheelFilter} onChange={e => setDriveWheelFilter(e.target.value)}>
                {availableDriveWheels.map(({ label, value }) => <option key={value} value={value}>{label}</option>)}
              </select>
            </div>

            {/* Year */}
            <div className="filter-group">
              <label><strong>{t("YearMin")}:</strong></label>
              <input type="number" value={yearMin} onChange={e => setYearMin(e.target.value)} />
              <label><strong>{t("YearMax")}:</strong></label>
              <input type="number" value={yearMax} onChange={e => setYearMax(e.target.value)} />
            </div>

            {/* Location */}
            <div className="filter-group">
              <label><strong>{t("Location")}:</strong></label>
              <select value={locationFilter} onChange={e => setLocationFilter(e.target.value)}>
                <option value="">{t("All")}</option>
                {availableLocations.map(loc => <option key={loc} value={loc}>{loc}</option>)}
              </select>
            </div>

            {/* Auction */}
            <div className="filter-group">
              <label><strong>{t("Auction")}:</strong></label>
              <div className="auction-buttons">
                {['Copart','Iaai'].map(name => (
                  <button
                    key={name}
                    type="button"
                    className={`auction-btn ${auctionFilter.includes(name) ? 'selected' : ''}`}
                    onClick={() => handleAuctionToggle(name)}
                  >
                    <img src={`/static/${name.toLowerCase()}logo.png`} alt={name} className="auction-logo"/>
                    <span>{name}</span>
                  </button>
                ))}
              </div>
            </div>

            {/* Unified Has Key filter (always visible) */}
            <div className="filter-group">
              <label><strong>{t("Has Key")}:</strong></label>
              <select
                value={hasKeyFilter}
                onChange={e => {
                  const v = e.target.value;
                  setHasKeyFilter(v);
                  // Map generic Yes/No to per-auction values
                  if (v === 'YES' || v === 'Yes' || v === 'yes') {
                    setHasKeyCopart('YES');
                    setHasKeyIaai('TRUE');
                  } else if (v === 'NO' || v === 'No' || v === 'no') {
                    setHasKeyCopart('NO');
                    setHasKeyIaai('FALSE');
                  } else {
                    setHasKeyCopart('');
                    setHasKeyIaai('');
                  }
                }}
              >
                <option value="">{t('All')}</option>
                <option value="YES">{t('Yes')}</option>
                <option value="NO">{t('No')}</option>
              </select>
            </div>

            {/* Buy Now */}
            <div className="filter-group">
              <label><strong>{t("BuyNowMin")}:</strong></label>
              <input type="number" value={buyNowMin} onChange={e => setBuyNowMin(e.target.value)} />
              <label><strong>{t("BuyNowMax")}:</strong></label>
              <input type="number" value={buyNowMax} onChange={e => setBuyNowMax(e.target.value)} />
            </div>

            {/* Hide Sold */}
            <div className="filter-group">
              <label>
                <input type="checkbox" checked={hideSold} onChange={e => setHideSold(e.target.checked)} />
                {t("HideSoldVehicles")}
              </label>
            </div>

            {/* Search Lot */}
            <div className="filter-group">
              <label><strong>{t("SearchLot")}:</strong></label>
              <input type="text" value={searchTerm} onChange={handleSearchTermChange} />
            </div>

            {/* Sort */}
            <div className="filter-group">
              <label><strong>{t("SortbyAuctionDate")}:</strong></label>
              <select value={sortOrder} onChange={e => setSortOrder(e.target.value)}>
                <option value="">{t("")}</option>
                <option value="auction_date_asc">{t("OldestFirst")}</option>
                <option value="auction_date_desc">{t("NewestFirst")}</option>
              </select>
            </div>

            <button className="reset-btn" onClick={resetFilters}>{t("ResetFilters")}</button>
              </div>
            </div>
          </aside>

          <main className="main-content">
            {/* Vehicles Grid */}
            <div className="grid">
              {cars.map(car => (
                car && car.vin ? (
                  <Link
                    to={`/car/${car.vin}/${car.slug}`}
                    key={car.vin}
                    onClick={() => handleVehicleClick(car)}
                  >
                    <VehicleCard car={car} />
                  </Link>
                ) : (
                  // Render a non-clickable card when VIN is missing to prevent
                  // navigation to a broken detail page which can cause the UI to hang.
                  <div key={car && (car.slug || Math.random())} style={{ cursor: 'not-allowed', opacity: 0.7 }}>
                    <VehicleCard car={car} />
                  </div>
                )
              ))}
            </div>

            {/* Pagination */}
            <div className="pagination">
              <button disabled={!previous} onClick={() => { fetchCars(previous); window.scrollTo({ top: 0, behavior: 'smooth' }); }}>
                {t("Previous")}
              </button>
              <button disabled={!next} onClick={() => { fetchCars(next); window.scrollTo({ top: 0, behavior: 'smooth' }); }}>
                {t("Next")}
              </button>
            </div>
          </main>
        </div>{/* two-col */}
      </div>{/* app-container */}
    </div>
  );
}

export default App;
