import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { getCarsSearchTest, getLocations, getModelGroups } from '../api';
import SkeletonCard from '../components/SkeletonCard';
import VehicleCard from '../VehicleCard';
import Footer from '../Footer';
import Header from '../Header';
import StaticFiltersSidebar from '../components/StaticFiltersSidebar';
import '../App.css';
import './SearchTest.css';

const AVAILABLE_MAKES = [
  'Acura', 'Audi', 'BMW', 'Buick', 'Cadillac', 'Chevrolet', 'Chrysler', 'Dodge', 'Ford',
  'Freightliner', 'GMC', 'Harley', 'Honda', 'Hummer', 'Genesis', 'Hyundai', 'Infiniti',
  'International', 'Isuzu', 'Jaguar', 'Jeep', 'Kia', 'Lamborghini', 'Land Rover', 'Lexus',
  'Lincoln', 'Lotus', 'Maserati', 'Mazda', 'McLaren', 'Mercedes-Benz', 'Mini', 'Mitsubishi',
  'Nissan', 'Polaris', 'Pontiac', 'Porsche', 'Ram', 'Rolls-Royce', 'Saab', 'Scion',
  'Subaru', 'Suzuki', 'Tesla', 'Toyota', 'Volkswagen', 'Volvo', 'Yamaha',
];

const AVAILABLE_DRIVE_WHEELS = [
  { label: 'All', value: '' },
  { label: 'FWD', value: 'FWD' },
  { label: 'RWD', value: 'RWD' },
  { label: 'AWD/4x4', value: 'AWD' },
];

const PAGE_SIZES = [12, 24, 48, 96];

const SORT_OPTIONS = [
  { value: '', labelKey: 'SortSoonest', label: 'Auction date: soonest' },
  { value: 'auction_date_desc', labelKey: 'SortLatest', label: 'Auction date: latest' },
];

const EMPTY = {
  auctions: [],
  makes: [],
  models: [],
  locations: [],
  searchTerm: '',
  yearMin: '', yearMax: '',
  odometerMin: '', odometerMax: '',
  buyNowMin: '', buyNowMax: '',
  driveWheel: '',
  keys: '',
  hideSold: true,
  sortOrder: '',
};

const buildPayload = (f, pageSize) => ({
  auction: f.auctions.length ? f.auctions : undefined,
  mkn: f.makes.length ? f.makes : undefined,
  modelGroup: f.models.length ? f.models : undefined,
  yn: f.locations.length ? f.locations : undefined,
  lot_number: f.searchTerm || undefined,
  year_min: f.yearMin || undefined,
  year_max: f.yearMax || undefined,
  odometer_min: f.odometerMin || undefined,
  odometer_max: f.odometerMax || undefined,
  bnp_min: f.buyNowMin || undefined,
  bnp_max: f.buyNowMax || undefined,
  drive: f.driveWheel || undefined,
  has_key: f.keys || undefined,
  hide_sold: f.hideSold,
  sort: f.sortOrder || undefined,
  page_size: pageSize,
});

const countActive = (f) =>
  f.auctions.length + f.makes.length + f.models.length + f.locations.length +
  (f.searchTerm ? 1 : 0) +
  (f.yearMin ? 1 : 0) + (f.yearMax ? 1 : 0) +
  (f.odometerMin ? 1 : 0) + (f.odometerMax ? 1 : 0) +
  (f.buyNowMin ? 1 : 0) + (f.buyNowMax ? 1 : 0) +
  (f.driveWheel ? 1 : 0) + (f.keys ? 1 : 0) +
  (f.hideSold ? 1 : 0);

export default function SearchTest() {
  const { t, i18n } = useTranslation();
  const [searchParams] = useSearchParams();

  const [cars, setCars] = useState([]);
  const [filteredCount, setFilteredCount] = useState(0);
  const [loading, setLoading] = useState(false);
  const [next, setNext] = useState(null);
  const [previous, setPrevious] = useState(null);
  const [error, setError] = useState(null);

  // Individual filter fields (staged) + committed copy that actually drives fetch.
  const [auctions, setAuctions] = useState(EMPTY.auctions);
  const [makes, setMakes] = useState(EMPTY.makes);
  const [models, setModels] = useState(EMPTY.models);
  const [locations, setLocations] = useState(EMPTY.locations);
  const [searchTerm, setSearchTerm] = useState(EMPTY.searchTerm);
  const [yearMin, setYearMin] = useState(EMPTY.yearMin);
  const [yearMax, setYearMax] = useState(EMPTY.yearMax);
  const [odometerMin, setOdometerMin] = useState(EMPTY.odometerMin);
  const [odometerMax, setOdometerMax] = useState(EMPTY.odometerMax);
  const [buyNowMin, setBuyNowMin] = useState(EMPTY.buyNowMin);
  const [buyNowMax, setBuyNowMax] = useState(EMPTY.buyNowMax);
  const [driveWheel, setDriveWheel] = useState(EMPTY.driveWheel);
  const [keys, setKeys] = useState(EMPTY.keys);
  const [hideSold, setHideSold] = useState(EMPTY.hideSold);
  const [sortOrder, setSortOrder] = useState(EMPTY.sortOrder);
  const [pageSize, setPageSize] = useState(24);

  const [availableLocations, setAvailableLocations] = useState([]);
  const [availableModelGroups, setAvailableModelGroups] = useState([]);
  const [mobileFiltersOpen, setMobileFiltersOpen] = useState(false);

  const fetchAbortRef = useRef(null);

  const filters = useMemo(
    () => ({
      auctions, makes, models, locations, searchTerm,
      yearMin, yearMax, odometerMin, odometerMax,
      buyNowMin, buyNowMax, driveWheel, keys,
      hideSold, sortOrder,
    }),
    [
      auctions, makes, models, locations, searchTerm,
      yearMin, yearMax, odometerMin, odometerMax,
      buyNowMin, buyNowMax, driveWheel, keys,
      hideSold, sortOrder,
    ]
  );

  const activeCount = useMemo(() => countActive(filters), [filters]);

  // Seed from URL params once (e.g. /search?mkn=TOYOTA,KIA&auction=Copart).
  useEffect(() => {
    if (!searchParams.toString()) return;
    const csv = (k) => (searchParams.get(k) || '').split(',').map((s) => s.trim()).filter(Boolean);
    if (searchParams.has('auction')) setAuctions(csv('auction'));
    if (searchParams.has('mkn')) setMakes(csv('mkn'));
    if (searchParams.has('modelGroup')) setModels(csv('modelGroup'));
    if (searchParams.has('yn')) setLocations(csv('yn'));
    if (searchParams.has('lot_number')) setSearchTerm(searchParams.get('lot_number') || '');
    if (searchParams.has('year_min')) setYearMin(searchParams.get('year_min') || '');
    if (searchParams.has('year_max')) setYearMax(searchParams.get('year_max') || '');
    if (searchParams.has('odometer_min')) setOdometerMin(searchParams.get('odometer_min') || '');
    if (searchParams.has('odometer_max')) setOdometerMax(searchParams.get('odometer_max') || '');
    if (searchParams.has('bnp_min')) setBuyNowMin(searchParams.get('bnp_min') || '');
    if (searchParams.has('bnp_max')) setBuyNowMax(searchParams.get('bnp_max') || '');
    if (searchParams.has('drive')) setDriveWheel(searchParams.get('drive') || '');
    if (searchParams.has('has_key')) setKeys(searchParams.get('has_key') || '');
    if (searchParams.has('hide_sold')) setHideSold(searchParams.get('hide_sold') === 'true');
    if (searchParams.has('sort')) setSortOrder(searchParams.get('sort') || '');
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    const lang = i18n.language;
    document.documentElement.lang = lang;
    document.documentElement.dir = lang?.startsWith('ar') ? 'rtl' : 'ltr';
  }, [i18n.language]);

  const fetchCars = useCallback(
    (url = null) => {
      if (fetchAbortRef.current) fetchAbortRef.current.abort();
      const controller = new AbortController();
      fetchAbortRef.current = controller;
      setLoading(true);
      setError(null);
      getCarsSearchTest({ filters: buildPayload(filters, pageSize), fullUrl: url, signal: controller.signal })
        .then((data) => {
          const results = data?.results || data || [];
          setCars(Array.isArray(results) ? results : []);
          setNext(data?.next || null);
          setPrevious(data?.previous || null);
          setFilteredCount(
            data?.count !== undefined ? data.count : Array.isArray(results) ? results.length : 0
          );
        })
        .catch((err) => {
          if (err?.name === 'CanceledError' || err?.name === 'AbortError') return;
          // eslint-disable-next-line no-console
          console.error('Failed to fetch cars', err);
          setError(err);
        })
        .finally(() => {
          if (fetchAbortRef.current === controller) {
            fetchAbortRef.current = null;
            setLoading(false);
          }
        });
    },
    [filters, pageSize]
  );

  // Debounce so range typing / rapid checkbox clicks don't spam the API.
  useEffect(() => {
    const handle = setTimeout(() => fetchCars(), 350);
    return () => {
      clearTimeout(handle);
      if (fetchAbortRef.current) fetchAbortRef.current.abort();
    };
  }, [fetchCars]);

  // Locations facet.
  useEffect(() => {
    const controller = new AbortController();
    let cancelled = false;
    getLocations({ signal: controller.signal })
      .then((data) => { if (!cancelled) setAvailableLocations(Array.isArray(data) ? data : []); })
      .catch((err) => {
        if (err?.name !== 'CanceledError' && err?.name !== 'AbortError') {
          // eslint-disable-next-line no-console
          console.error('Failed to load locations', err);
        }
      });
    return () => { cancelled = true; controller.abort(); };
  }, []);

  // Models facet depends on selected make(s); backend accepts comma list.
  useEffect(() => {
    if (!makes.length) {
      setAvailableModelGroups([]);
      setModels((prev) => (prev.length ? [] : prev));
      return undefined;
    }
    const controller = new AbortController();
    let cancelled = false;
    getModelGroups({ mkn: makes.join(','), includeIaai: true, signal: controller.signal })
      .then((data) => {
        if (cancelled) return;
        const groups = Array.isArray(data) ? data : [];
        setAvailableModelGroups(groups);
        // Drop any selected models no longer valid for the current makes.
        setModels((prev) => prev.filter((m) => groups.includes(m)));
      })
      .catch((err) => {
        if (err?.name !== 'CanceledError' && err?.name !== 'AbortError') {
          // eslint-disable-next-line no-console
          console.error('Failed to load model groups', err);
        }
      });
    return () => { cancelled = true; controller.abort(); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [makes]);

  const resetFilters = () => {
    setAuctions(EMPTY.auctions);
    setMakes(EMPTY.makes);
    setModels(EMPTY.models);
    setLocations(EMPTY.locations);
    setSearchTerm(EMPTY.searchTerm);
    setYearMin(EMPTY.yearMin); setYearMax(EMPTY.yearMax);
    setOdometerMin(EMPTY.odometerMin); setOdometerMax(EMPTY.odometerMax);
    setBuyNowMin(EMPTY.buyNowMin); setBuyNowMax(EMPTY.buyNowMax);
    setDriveWheel(EMPTY.driveWheel);
    setKeys(EMPTY.keys);
    setHideSold(EMPTY.hideSold);
    setSortOrder(EMPTY.sortOrder);
  };

  const skeletons = useMemo(() => Array.from({ length: pageSize }, (_, i) => i), [pageSize]);

  const sidebar = (
    <StaticFiltersSidebar
      t={t}
      availableMakes={AVAILABLE_MAKES}
      availableModelGroups={availableModelGroups}
      availableLocations={availableLocations}
      availableDriveWheels={AVAILABLE_DRIVE_WHEELS}
      auctions={auctions} setAuctions={setAuctions}
      makes={makes} setMakes={setMakes}
      models={models} setModels={setModels}
      locations={locations} setLocations={setLocations}
      yearMin={yearMin} setYearMin={setYearMin}
      yearMax={yearMax} setYearMax={setYearMax}
      odometerMin={odometerMin} setOdometerMin={setOdometerMin}
      odometerMax={odometerMax} setOdometerMax={setOdometerMax}
      buyNowMin={buyNowMin} setBuyNowMin={setBuyNowMin}
      buyNowMax={buyNowMax} setBuyNowMax={setBuyNowMax}
      driveWheel={driveWheel} setDriveWheel={setDriveWheel}
      keys={keys} setKeys={setKeys}
      hideSold={hideSold} setHideSold={setHideSold}
      onReset={resetFilters}
      activeCount={activeCount}
    />
  );

  return (
    <div key={i18n.language}>
      <div className="app-container" style={{ padding: '1rem' }}>
        <Header t={t} i18n={i18n} />

        <div className="st-topbar">
          <div className="st-lot-search">
            <input
              type="text"
              value={searchTerm}
              onChange={(e) => setSearchTerm(e.target.value)}
              placeholder={t('SearchByLotOrVin', 'Search by lot number or VIN')}
              className="st-lot-input"
            />
            {searchTerm && (
              <button type="button" className="st-lot-clear" onClick={() => setSearchTerm('')}>
                {t('Clear', 'Clear')}
              </button>
            )}
          </div>

          <div className="st-topbar-right">
            <label htmlFor="st-sort" className="st-inline-label">{t('SortBy', 'Sort by')}:</label>
            <select id="st-sort" value={sortOrder} onChange={(e) => setSortOrder(e.target.value)}>
              {SORT_OPTIONS.map((o) => (
                <option key={o.value} value={o.value}>{t(o.labelKey, o.label)}</option>
              ))}
            </select>

            <label htmlFor="st-page-size" className="st-inline-label">{t('PerPage', 'Per page')}:</label>
            <select id="st-page-size" value={pageSize} onChange={(e) => setPageSize(Number(e.target.value))}>
              {PAGE_SIZES.map((s) => <option key={s} value={s}>{s}</option>)}
            </select>

            <button
              type="button"
              className="st-mobile-filters-btn"
              onClick={() => setMobileFiltersOpen((o) => !o)}
              aria-expanded={mobileFiltersOpen}
            >
              {t('Filters', 'Filters')}{activeCount > 0 ? ` (${activeCount})` : ''}
            </button>
          </div>
        </div>

        <div className="st-layout">
          <div className={`st-sidebar-col ${mobileFiltersOpen ? 'mobile-open' : ''}`}>
            {mobileFiltersOpen && (
              <div className="st-mobile-backdrop" onClick={() => setMobileFiltersOpen(false)} />
            )}
            <button
              type="button"
              className="st-mobile-done"
              onClick={() => setMobileFiltersOpen(false)}
            >
              {t('Done', 'Done')}
            </button>
            {sidebar}
          </div>

          <main className="st-main">
            <div className="st-results-head">
              <span className="st-count">
                {t('FilteredCount', '{{count}} results', { count: filteredCount })}
              </span>
            </div>

            {error && (
              <div role="alert" className="results-error" style={{ color: 'red', padding: '1rem' }}>
                {t('Results.LoadError', 'Failed to load vehicles. Please try again.')}{' '}
                <button type="button" onClick={() => fetchCars()}>{t('Retry', 'Retry')}</button>
              </div>
            )}

            <div className="vehicle-results-grid">
              {loading
                ? skeletons.map((i) => <SkeletonCard key={`skeleton-${i}`} />)
                : cars.map((car, i) => {
                    const stableKey = car?.vin || car?.slug || `car-${i}`;
                    if (car && car.vin) {
                      return (
                        <Link to={`/car/${car.vin}/${car.slug || ''}`} key={stableKey}>
                          <VehicleCard car={car} />
                        </Link>
                      );
                    }
                    return (
                      <div key={stableKey} style={{ cursor: 'not-allowed', opacity: 0.7 }}>
                        <VehicleCard car={car} />
                      </div>
                    );
                  })}
            </div>

            {!loading && cars.length === 0 && !error && (
              <div className="st-noresults">{t('NoResults', 'No vehicles match your filters.')}</div>
            )}

            <div className="pagination flex items-center gap-4">
              <button
                type="button"
                disabled={!previous}
                onClick={() => { fetchCars(previous); window.scrollTo({ top: 0, behavior: 'smooth' }); }}
              >
                {t('Previous', 'Previous')}
              </button>
              <button
                type="button"
                disabled={!next}
                onClick={() => { fetchCars(next); window.scrollTo({ top: 0, behavior: 'smooth' }); }}
              >
                {t('Next', 'Next')}
              </button>
              <div style={{ marginLeft: 'auto', color: '#666' }}>
                {t('FilteredCount', '{{count}} results', { count: filteredCount })}
              </div>
            </div>
          </main>
        </div>
      </div>
      <Footer />
    </div>
  );
}
