import React, { useEffect, useRef, useState } from 'react';

const CURRENT_YEAR = new Date().getFullYear();
const MIN_YEAR = 1960;
const MAX_YEAR = CURRENT_YEAR + 1;

export default function FiltersSlider({
  t,
  mknFilter, setMknFilter,
  availablemkn = [],
  modelGroupFilter, setModelGroupFilter,
  availableModelGroups = [],
  driveWheelFilter, setDriveWheelFilter,
  availableDriveWheels = [],
  yearMin, setYearMin,
  yearMax, setYearMax,
  locationFilter, setLocationFilter,
  availableLocations = [],
  auctionFilter = [], handleAuctionToggle,
  buyNowMin, setBuyNowMin,
  buyNowMax, setBuyNowMax,
  odometerMin, setOdometerMin,
  odometerMax, setOdometerMax,
  hideSold, setHideSold,
  searchTerm, handleSearchTermChange,
  sortOrder, setSortOrder,
  resetFilters,
  applyFilters,
  visible = false,
  onClose = () => {},
}) {
  const [showMore, setShowMore] = useState(false);
  const closeBtnRef = useRef(null);

  useEffect(() => {
    if (!visible) return undefined;
    const onKeyDown = (e) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKeyDown);
    closeBtnRef.current?.focus();
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [visible, onClose]);

  const auctionInList = (name) =>
    auctionFilter.some((a) => String(a).toLowerCase() === name.toLowerCase());

  return (
    <aside
      className={`sidebar filters-slider ${visible ? 'open' : 'closed'}`}
      role="dialog"
      aria-modal="true"
      aria-hidden={!visible}
      aria-label={t('Filters', 'Filters')}
    >
      <div className="filters-slider-header">
        <button
          ref={closeBtnRef}
          type="button"
          className="filters-close-btn"
          onClick={onClose}
          aria-label={t('CloseFilters', 'Close filters')}
        >
          ×
        </button>
      </div>

      <div className="filters-container">
        <div className="filters">
          <div className="filter-group flex items-end gap-2 mb-4">
            <div className="flex-1">
              <label className="block text-sm font-semibold mb-1" htmlFor="filters-lot-search">
                {t('SearchLot', 'Search by lot')}:
              </label>
              <input
                id="filters-lot-search"
                type="text"
                value={searchTerm}
                onChange={handleSearchTermChange}
                placeholder={t('EnterLotNumber', 'Enter lot number')}
                className="w-full border rounded-lg px-3 py-2"
              />
            </div>
            <div className="flex-shrink-0">
              <button
                type="button"
                className="show-filters-btn"
                onClick={() => setShowMore(!showMore)}
                aria-expanded={showMore}
              >
                {showMore ? t('HideFilters', 'Hide filters') : t('ShowMoreFilters', 'Show more filters')}
              </button>
            </div>
          </div>

          {showMore && (
            <div className="filter-details fade-in mb-4">
              <div className="filter-group">
                <label htmlFor="filters-make"><strong>{t('Make', 'Make')}:</strong></label>
                <select
                  id="filters-make"
                  value={mknFilter}
                  onChange={(e) => setMknFilter(e.target.value)}
                >
                  <option value="">{t('All', 'All')}</option>
                  {availablemkn.map((mkn) => (
                    <option key={mkn} value={mkn}>{mkn}</option>
                  ))}
                </select>
              </div>

              <div className="filter-group">
                <label htmlFor="filters-model"><strong>{t('Model', 'Model')}:</strong></label>
                <select
                  id="filters-model"
                  value={modelGroupFilter}
                  onChange={(e) => setModelGroupFilter(e.target.value)}
                >
                  <option value="">{t('All', 'All')}</option>
                  {availableModelGroups.map((model) => (
                    <option key={model} value={model}>{model}</option>
                  ))}
                </select>
              </div>

              <div className="filter-group">
                <label><strong>{t('Odometer', 'Odometer')}:</strong></label>
                <div className="flex gap-2">
                  <input
                    type="number"
                    min={0}
                    value={odometerMin}
                    onChange={(e) => setOdometerMin(e.target.value)}
                    placeholder={t('Min', 'Min')}
                  />
                  <input
                    type="number"
                    min={0}
                    value={odometerMax}
                    onChange={(e) => setOdometerMax(e.target.value)}
                    placeholder={t('Max', 'Max')}
                  />
                </div>
              </div>

              <div className="filter-group">
                <label><strong>{t('YearRange', 'Year range')}:</strong></label>
                <div className="flex gap-2">
                  <input
                    type="number"
                    min={MIN_YEAR}
                    max={MAX_YEAR}
                    value={yearMin}
                    onChange={(e) => setYearMin(e.target.value)}
                    placeholder={String(MIN_YEAR)}
                  />
                  <input
                    type="number"
                    min={MIN_YEAR}
                    max={MAX_YEAR}
                    value={yearMax}
                    onChange={(e) => setYearMax(e.target.value)}
                    placeholder={String(MAX_YEAR)}
                  />
                </div>
              </div>

              <div className="filter-group">
                <label htmlFor="filters-location"><strong>{t('Location', 'Location')}:</strong></label>
                <select
                  id="filters-location"
                  value={locationFilter}
                  onChange={(e) => setLocationFilter(e.target.value)}
                >
                  <option value="">{t('All', 'All')}</option>
                  {availableLocations.map((loc) => (
                    <option key={loc} value={loc}>{loc}</option>
                  ))}
                </select>
              </div>

              <div className="filter-group">
                <label><strong>{t('Auction', 'Auction')}:</strong></label>
                <div className="auction-buttons">
                  {['Copart', 'Iaai'].map((name) => (
                    <button
                      key={name}
                      type="button"
                      className={`auction-btn ${auctionInList(name) ? 'selected' : ''}`}
                      aria-pressed={auctionInList(name)}
                      onClick={() => handleAuctionToggle(name)}
                    >
                      <img
                        src={`/${name.toLowerCase()}logo.png`}
                        alt=""
                        aria-hidden="true"
                        className="auction-logo"
                      />
                      <span>{name}</span>
                    </button>
                  ))}
                </div>
              </div>

              <div className="filter-group">
                <label><strong>{t('BuyNowPrice', 'Buy now price')}:</strong></label>
                <div className="flex gap-2">
                  <input
                    type="number"
                    min={0}
                    value={buyNowMin}
                    onChange={(e) => setBuyNowMin(e.target.value)}
                    placeholder={t('Min', 'Min')}
                  />
                  <input
                    type="number"
                    min={0}
                    value={buyNowMax}
                    onChange={(e) => setBuyNowMax(e.target.value)}
                    placeholder={t('Max', 'Max')}
                  />
                </div>
              </div>

              <div className="filter-group">
                <label>
                  <input
                    type="checkbox"
                    checked={hideSold}
                    onChange={(e) => setHideSold(e.target.checked)}
                  />{' '}
                  {t('HideSoldVehicles', 'Hide sold vehicles')}
                </label>
              </div>
            </div>
          )}

          <div className="flex flex-col sm:flex-row gap-2 mt-4">
            <button type="button" className="apply-btn" onClick={applyFilters}>
              {t('ApplyFilters', 'Apply filters')}
            </button>
            <button type="button" className="reset-btn" onClick={resetFilters}>
              {t('ResetFilters', 'Reset filters')}
            </button>
          </div>
        </div>
      </div>
    </aside>
  );
}
