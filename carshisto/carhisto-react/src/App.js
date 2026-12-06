import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Link, useLocation, useSearchParams } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import ReactGA from 'react-ga4';
import { getCars, getLocations, getModelGroups } from './api';
import SkeletonCard from './components/SkeletonCard';
import VehicleCard from './VehicleCard';
import Footer from './Footer';
import FiltersSlider from './FiltersSlider';
import Header from './Header';
import usePersistedState, { jsonParse, jsonSerialize } from './hooks/usePersistedState';
import './App.css';

const GA_TRACKING_ID = process.env.REACT_APP_GA_ID || '';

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

const PAGE_SIZES = [10, 20, 50, 100];

const buildFilterPayload = (af, pageSize) => ({
  auction: af.auctionFilter && af.auctionFilter.length ? af.auctionFilter.join(',') : undefined,
  mkn: af.mknFilter || undefined,
  modelGroup: af.modelGroupFilter || undefined,
  yn: af.locationFilter || undefined,
  lot_number: af.searchTerm || undefined,
  year_min: af.yearMin || undefined,
  year_max: af.yearMax || undefined,
  odometer_min: af.odometerMin || undefined,
  odometer_max: af.odometerMax || undefined,
  bnp_min: af.buyNowMin || undefined,
  bnp_max: af.buyNowMax || undefined,
  sort: af.sortOrder || undefined,
  hide_sold: af.hideSold,
  drive: af.driveWheelFilter || undefined,
  has_key: af.keyFilter || undefined,
  page_size: pageSize,
});

function App() {
  const { t, i18n } = useTranslation();
  const location = useLocation();
  const [searchParams, setSearchParams] = useSearchParams();

  const [cars, setCars] = useState([]);
  const [filteredCount, setFilteredCount] = useState(0);
  const [loading, setLoading] = useState(false);
  const [next, setNext] = useState(null);
  const [previous, setPrevious] = useState(null);
  const [error, setError] = useState(null);

  const [mknFilter, setMknFilter] = usePersistedState('mkn', '');
  const [modelGroupFilter, setModelGroupFilter] = usePersistedState('modelGroup', '');
  const [yearMin, setYearMin] = usePersistedState('yearMin', '');
  const [yearMax, setYearMax] = usePersistedState('yearMax', '');
  const [searchTerm, setSearchTerm] = usePersistedState('lot_number', '');
  const [locationFilter, setLocationFilter] = usePersistedState('yn', '');
  const [pageSize, setPageSize] = usePersistedState(
    'pageSize',
    10,
    (raw) => Number(raw) || 10
  );
  const [hideSold, setHideSold] = usePersistedState(
    'hideSold_v2',
    true,
    (raw) => raw === 'true'
  );
  const [buyNowMin, setBuyNowMin] = usePersistedState('bnp_min', '');
  const [buyNowMax, setBuyNowMax] = usePersistedState('bnp_max', '');
  const [odometerMin, setOdometerMin] = usePersistedState('odometer_min', '');
  const [odometerMax, setOdometerMax] = usePersistedState('odometer_max', '');
  const [sortOrder, setSortOrder] = usePersistedState('sortOrder', '');
  const [auctionFilter, setAuctionFilter] = usePersistedState(
    'auctionFilter',
    [],
    jsonParse([]),
    jsonSerialize
  );
  const [driveWheelFilter, setDriveWheelFilter] = usePersistedState('driveWheelFilter', '');
  const [keyFilter, setKeyFilter] = usePersistedState('keyFilter', '');

  const [availableLocations, setAvailableLocations] = useState([]);
  const [availableModelGroups, setAvailableModelGroups] = useState([]);
  const [showFilters, setShowFilters] = useState(false);

  const [appliedFilters, setAppliedFilters] = useState({
    auctionFilter,
    mknFilter,
    modelGroupFilter,
    locationFilter,
    searchTerm,
    yearMin,
    yearMax,
    odometerMin,
    odometerMax,
    buyNowMin,
    buyNowMax,
    sortOrder,
    hideSold,
    driveWheelFilter,
    keyFilter,
  });

  const fetchAbortRef = useRef(null);
  const typingTimeoutRef = useRef(null);

  useEffect(() => {
    if (!GA_TRACKING_ID) return;
    ReactGA.initialize(GA_TRACKING_ID);
  }, []);

  useEffect(() => {
    if (!GA_TRACKING_ID) return;
    ReactGA.send({ hitType: 'pageview', page: location.pathname + location.search });
  }, [location]);

  useEffect(() => {
    // __URL_FILTER_PARAMS_EFFECT__
    // Apply URL search params on mount (e.g. landing chips -> /search?mkn=TOYOTA&modelGroup=RAV4)
    // URL takes precedence over localStorage; chip click acts as a fresh search (resets prior filters).
    const filterKeys = [
      'mkn', 'modelGroup', 'auction', 'yn', 'lot_number',
      'year_min', 'year_max', 'bnp_min', 'bnp_max',
      'odometer_min', 'odometer_max', 'sort', 'drive', 'has_key', 'hide_sold',
    ];
    const hasAnyFilterParam = filterKeys.some((k) => searchParams.has(k));
    if (!hasAnyFilterParam) return;

    const fresh = {
      auctionFilter: [],
      mknFilter: '', modelGroupFilter: '',
      locationFilter: '', searchTerm: '',
      yearMin: '', yearMax: '',
      odometerMin: '', odometerMax: '',
      buyNowMin: '', buyNowMax: '',
      sortOrder: '', hideSold: true,
      driveWheelFilter: '', keyFilter: '',
    };

    if (searchParams.has('mkn')) fresh.mknFilter = searchParams.get('mkn') || '';
    if (searchParams.has('modelGroup')) fresh.modelGroupFilter = searchParams.get('modelGroup') || '';
    if (searchParams.has('auction')) {
      fresh.auctionFilter = (searchParams.get('auction') || '').split(',').filter(Boolean);
    }
    if (searchParams.has('yn')) fresh.locationFilter = searchParams.get('yn') || '';
    if (searchParams.has('lot_number')) fresh.searchTerm = searchParams.get('lot_number') || '';
    if (searchParams.has('year_min')) fresh.yearMin = searchParams.get('year_min') || '';
    if (searchParams.has('year_max')) fresh.yearMax = searchParams.get('year_max') || '';
    if (searchParams.has('bnp_min')) fresh.buyNowMin = searchParams.get('bnp_min') || '';
    if (searchParams.has('bnp_max')) fresh.buyNowMax = searchParams.get('bnp_max') || '';
    if (searchParams.has('odometer_min')) fresh.odometerMin = searchParams.get('odometer_min') || '';
    if (searchParams.has('odometer_max')) fresh.odometerMax = searchParams.get('odometer_max') || '';
    if (searchParams.has('sort')) fresh.sortOrder = searchParams.get('sort') || '';
    if (searchParams.has('drive')) fresh.driveWheelFilter = searchParams.get('drive') || '';
    if (searchParams.has('has_key')) fresh.keyFilter = searchParams.get('has_key') || '';
    if (searchParams.has('hide_sold')) fresh.hideSold = searchParams.get('hide_sold') === 'true';

    setAuctionFilter(fresh.auctionFilter);
    setMknFilter(fresh.mknFilter);
    setModelGroupFilter(fresh.modelGroupFilter);
    setLocationFilter(fresh.locationFilter);
    setSearchTerm(fresh.searchTerm);
    setYearMin(fresh.yearMin);
    setYearMax(fresh.yearMax);
    setBuyNowMin(fresh.buyNowMin);
    setBuyNowMax(fresh.buyNowMax);
    setOdometerMin(fresh.odometerMin);
    setOdometerMax(fresh.odometerMax);
    setSortOrder(fresh.sortOrder);
    setDriveWheelFilter(fresh.driveWheelFilter);
    setKeyFilter(fresh.keyFilter);
    setHideSold(fresh.hideSold);
    setAppliedFilters(fresh);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);


  useEffect(() => {
    const lang = i18n.language;
    document.documentElement.lang = lang;
    document.documentElement.dir = lang?.startsWith('ar') ? 'rtl' : 'ltr';
  }, [i18n.language]);



  useEffect(() => {
    const setMeta = (name, content) => {
      let element = document.head.querySelector(
        `meta[name="${name}"]`
      );

      if (!element) {
        element = document.createElement('meta');
        element.setAttribute('name', name);
        document.head.appendChild(element);
      }

      element.setAttribute('content', content);
    };

    const setCanonical = (url) => {
      let element = document.head.querySelector(
        'link[rel="canonical"]'
      );

      if (!url) {
        element?.remove();
        return;
      }

      if (!element) {
        element = document.createElement('link');
        element.setAttribute('rel', 'canonical');
        document.head.appendChild(element);
      }

      element.setAttribute('href', url);
    };

    // Main homepage
    if (location.pathname !== '/search') {
      document.title = 'Albayan Auctions | Copart and IAAI';

      setMeta(
        'description',
        'Buy and export cars from Copart and IAAI to Libya with Albayan Auctions.'
      );

      setMeta('robots', 'index,follow');
      setCanonical('https://al-bayan.ly/');

      return;
    }

    const params = new URLSearchParams(location.search);

    const makes = params.getAll('mkn')
      .map(value => value.trim())
      .filter(Boolean);

    const models = params.getAll('modelGroup')
      .map(value => value.trim())
      .filter(Boolean);

    const keys = Array.from(params.keys());

    // Only clean make-only or make + model pages qualify.
    // Other filter combinations remain noindex.
    const validLanding =
      makes.length === 1 &&
      models.length <= 1 &&
      keys.length === (models.length ? 2 : 1) &&
      keys.every(key =>
        key === 'mkn' || key === 'modelGroup'
      ) &&
      (!params.has('modelGroup') || models.length === 1);

    const make = makes[0] || '';
    const model = models[0] || '';

    if (!validLanding) {
      document.title = 'Search Vehicles | Albayan Auctions';

      setMeta(
        'description',
        'Search vehicles from Copart and IAAI with Albayan Auctions.'
      );

      setMeta('robots', 'noindex,follow');
      setCanonical(null);
      return;
    }

    const knownMake = AVAILABLE_MAKES.find(
      value => value.toLowerCase() === make.toLowerCase()
    );

    const makeLabel = knownMake || make;
    const pageName = model
      ? `${makeLabel} ${model}`
      : makeLabel;

    document.title =
      `${pageName} Auction Cars for Sale | Albayan Auctions`;

    setMeta(
      'description',
      `Browse ${pageName} auction vehicles from Copart and IAAI. Explore vehicle photos, mileage, damage and auction details at Albayan Auctions.`
    );

    setMeta('robots', 'index,follow');

    const canonicalParams = new URLSearchParams();
    canonicalParams.set('mkn', make);

    if (model) {
      canonicalParams.set('modelGroup', model);
    }

    setCanonical(
      `https://al-bayan.ly/search?${canonicalParams.toString()}`
    );
  }, [location.pathname, location.search]);




  const fetchCars = useCallback(
    (url = null) => {
      if (fetchAbortRef.current) fetchAbortRef.current.abort();
      const controller = new AbortController();
      fetchAbortRef.current = controller;

      setLoading(true);
      setError(null);
      const filters = buildFilterPayload(appliedFilters, pageSize);

      getCars({ filters, fullUrl: url, signal: controller.signal })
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
    [appliedFilters, pageSize]
  );

  useEffect(() => {
    fetchCars();
    return () => {
      if (fetchAbortRef.current) fetchAbortRef.current.abort();
    };
  }, [fetchCars]);

  useEffect(() => {
    let cancelled = false;
    const controller = new AbortController();
    getLocations({ signal: controller.signal })
      .then((data) => {
        if (!cancelled) setAvailableLocations(Array.isArray(data) ? data : []);
      })
      .catch((err) => {
        if (err?.name !== 'CanceledError' && err?.name !== 'AbortError') {
          // eslint-disable-next-line no-console
          console.error('Failed to load locations', err);
        }
      });
    return () => {
      cancelled = true;
      controller.abort();
    };
  }, []);

  useEffect(() => {
    if (!mknFilter) {
      setAvailableModelGroups([]);
      return undefined;
    }
    let cancelled = false;
    const controller = new AbortController();
    getModelGroups({ mkn: mknFilter, signal: controller.signal })
      .then((data) => {
        if (!cancelled) setAvailableModelGroups(Array.isArray(data) ? data : []);
      })
      .catch((err) => {
        if (err?.name !== 'CanceledError' && err?.name !== 'AbortError') {
          // eslint-disable-next-line no-console
          console.error('Failed to load model groups', err);
        }
      });
    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [mknFilter]);

  const handleSearchTermChange = (e) => {
    setSearchTerm(e.target.value);
    if (GA_TRACKING_ID) {
      ReactGA.event({
        category: 'Filters',
        action: 'Search Lot Number',
        label: e.target.value,
      });
    }
  };

  const handleTopSearchChange = (e) => {
    handleSearchTermChange(e);
    e.target.classList.add('typing');
    if (typingTimeoutRef.current) clearTimeout(typingTimeoutRef.current);
    typingTimeoutRef.current = setTimeout(() => {
      e.target.classList.remove('typing');
    }, 500);
  };

  useEffect(() => () => {
    if (typingTimeoutRef.current) clearTimeout(typingTimeoutRef.current);
  }, []);

  const handleAuctionToggle = (auction) => {
    const newFilter = auctionFilter.includes(auction)
      ? auctionFilter.filter((a) => a !== auction)
      : [...auctionFilter, auction];
    setAuctionFilter(newFilter);
    if (GA_TRACKING_ID) {
      ReactGA.event({ category: 'Filters', action: 'Toggle Auction', label: auction });
    }
  };

  const handleVehicleClick = (car) => {
    if (!GA_TRACKING_ID) return;
    ReactGA.event({ category: 'Vehicles', action: 'Click Vehicle', label: car.vin });
  };

  const stagedFilters = useMemo(
    () => ({
      auctionFilter,
      mknFilter,
      modelGroupFilter,
      locationFilter,
      searchTerm,
      yearMin,
      yearMax,
      odometerMin,
      odometerMax,
      buyNowMin,
      buyNowMax,
      sortOrder,
      hideSold,
      driveWheelFilter,
      keyFilter,
    }),
    [
      auctionFilter, mknFilter, modelGroupFilter, locationFilter, searchTerm,
      yearMin, yearMax, odometerMin, odometerMax, buyNowMin, buyNowMax,
      sortOrder, hideSold, driveWheelFilter, keyFilter,
    ]
  );

  const applyFilters = () => {
    if (searchTerm?.trim() && GA_TRACKING_ID) {
      ReactGA.event({
        category: 'Filters',
        action: 'Apply Lot Search',
        label: searchTerm.trim(),
      });
    }
    setAppliedFilters(stagedFilters);
    setShowFilters(false);
  };

  const resetFilters = () => {
    setAuctionFilter([]);
    setMknFilter('');
    setModelGroupFilter('');
    setOdometerMin('');
    setOdometerMax('');
    setYearMin('');
    setYearMax('');
    setLocationFilter('');
    setSearchTerm('');
    setBuyNowMin('');
    setBuyNowMax('');
    setSortOrder('');
    setHideSold(true);
    setDriveWheelFilter('');
    setKeyFilter('');
    setAppliedFilters({
      auctionFilter: [],
      mknFilter: '',
      modelGroupFilter: '',
      locationFilter: '',
      searchTerm: '',
      yearMin: '',
      yearMax: '',
      odometerMin: '',
      odometerMax: '',
      buyNowMin: '',
      buyNowMax: '',
      sortOrder: '',
      hideSold: true,
      driveWheelFilter: '',
      keyFilter: '',
    });
    setSearchParams({});
  };

  const triggerSearch = () => {
    setAppliedFilters((prev) => ({ ...prev, searchTerm }));
  };

  const clearSearch = () => {
    setSearchTerm('');
    setAppliedFilters((prev) => ({ ...prev, searchTerm: '' }));
  };

  const skeletons = useMemo(
    () => Array.from({ length: pageSize }, (_, i) => i),
    [pageSize]
  );

  return (
    <div key={i18n.language}>
      <div className="app-container" style={{ padding: '1rem' }}>
        <Header t={t} i18n={i18n} />

        <div className="lot-search-container">
          <input
            id="top-lot-search"
            type="text"
            value={searchTerm}
            onChange={handleTopSearchChange}
            onKeyDown={(e) => {
              if (e.key === 'Enter') triggerSearch();
            }}
            placeholder={t('SearchByLotOrVin', 'Search by lot number or VIN')}
            className="lot-search-input"
          />

          <button type="button" onClick={triggerSearch} className="lot-search-button">
            {t('Search', 'Search')}
          </button>

          {searchTerm && (
            <button type="button" onClick={clearSearch} className="lot-clear-button">
              {t('Clear', 'Clear')}
            </button>
          )}
        </div>

        <div style={{ marginBottom: '0.75rem' }}>
          <button
            type="button"
            onClick={() => setShowFilters((s) => !s)}
            className="filters-toggle"
            aria-expanded={showFilters}
          >
            {showFilters ? t('HideFilters', 'Hide filters') : t('ShowFilters', 'Show filters')}
          </button>
        </div>

        {showFilters && (
          <div className="filters-backdrop" onClick={() => setShowFilters(false)} />
        )}

        <div className="two-col">
          <div className={`sidebar-column ${showFilters ? 'expanded' : 'collapsed'}`}>
            <FiltersSlider
              visible={showFilters}
              onClose={() => setShowFilters(false)}
              t={t}
              mknFilter={mknFilter}
              setMknFilter={setMknFilter}
              availablemkn={AVAILABLE_MAKES}
              modelGroupFilter={modelGroupFilter}
              setModelGroupFilter={setModelGroupFilter}
              availableModelGroups={availableModelGroups}
              driveWheelFilter={driveWheelFilter}
              setDriveWheelFilter={setDriveWheelFilter}
              availableDriveWheels={AVAILABLE_DRIVE_WHEELS}
              yearMin={yearMin}
              setYearMin={setYearMin}
              yearMax={yearMax}
              setYearMax={setYearMax}
              locationFilter={locationFilter}
              setLocationFilter={setLocationFilter}
              availableLocations={availableLocations}
              auctionFilter={auctionFilter}
              handleAuctionToggle={handleAuctionToggle}
              buyNowMin={buyNowMin}
              setBuyNowMin={setBuyNowMin}
              buyNowMax={buyNowMax}
              setBuyNowMax={setBuyNowMax}
              odometerMin={odometerMin}
              setOdometerMin={setOdometerMin}
              odometerMax={odometerMax}
              setOdometerMax={setOdometerMax}
              hideSold={hideSold}
              setHideSold={setHideSold}
              searchTerm={searchTerm}
              handleSearchTermChange={handleSearchTermChange}
              sortOrder={sortOrder}
              setSortOrder={setSortOrder}
              resetFilters={resetFilters}
              applyFilters={applyFilters}
            />
          </div>

          <main className="main-content">
            {error && (
              <div role="alert" className="results-error" style={{ color: 'red', padding: '1rem' }}>
                {t('Results.LoadError', 'Failed to load vehicles. Please try again.')}{' '}
                <button type="button" onClick={() => fetchCars()}>
                  {t('Retry', 'Retry')}
                </button>
              </div>
            )}

            <div className="vehicle-results-grid">
              {loading
                ? skeletons.map((i) => <SkeletonCard key={`skeleton-${i}`} />)
                : cars.map((car, i) => {
                    const stableKey = car?.id ?? `car-${i}`;
                    if (car && car.vin) {
                      return (
                        <VehicleCard
                          key={stableKey}
                          car={car}
                          auctionHistory={car.auctionHistory}
                          onCardClick={() => handleVehicleClick(car)}
                        />
                      );
                    }
                    return (
                      <div
                        key={stableKey}
                        style={{ cursor: 'not-allowed', opacity: 0.7 }}
                      >
                        <VehicleCard car={car} />
                      </div>
                    );
                  })}
            </div>

            <div className="pagination flex items-center gap-4">
              <button
                type="button"
                disabled={!previous}
                onClick={() => {
                  fetchCars(previous);
                  window.scrollTo({ top: 0, behavior: 'smooth' });
                }}
              >
                {t('Previous', 'Previous')}
              </button>
              <button
                type="button"
                disabled={!next}
                onClick={() => {
                  fetchCars(next);
                  window.scrollTo({ top: 0, behavior: 'smooth' });
                }}
              >
                {t('Next', 'Next')}
              </button>

              <div className="ml-4">
                <label htmlFor="page-size-select" className="mr-2 font-medium">
                  {t('PerPage', 'Per page')}:
                </label>
                <select
                  id="page-size-select"
                  value={pageSize}
                  onChange={(e) => setPageSize(Number(e.target.value))}
                  className="border rounded px-2 py-1"
                >
                  {PAGE_SIZES.map((size) => (
                    <option key={size} value={size}>
                      {size}
                    </option>
                  ))}
                </select>
              </div>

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

export default App;
