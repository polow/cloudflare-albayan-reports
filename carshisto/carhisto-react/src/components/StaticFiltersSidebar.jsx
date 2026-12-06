import React, { useMemo, useState } from 'react';

/**
 * Static, always-visible faceted search sidebar for the /search page.
 * Styled to feel like the Copart / IAAI advanced-search rails: stacked,
 * collapsible sections with multi-select checkbox lists and range inputs.
 *
 * Fully controlled — every value + setter is passed down from SearchTest so
 * the page owns the filter state (and URL/query building).
 */

function Section({ title, count, children, defaultOpen = true }) {
  const [open, setOpen] = useState(defaultOpen);
  return (
    <div className={`st-section ${open ? 'open' : 'closed'}`}>
      <button
        type="button"
        className="st-section-head"
        onClick={() => setOpen((o) => !o)}
        aria-expanded={open}
      >
        <span className="st-section-title">
          {title}
          {count > 0 && <span className="st-badge">{count}</span>}
        </span>
        <span className="st-chevron" aria-hidden="true">{open ? '\u2013' : '+'}</span>
      </button>
      {open && <div className="st-section-body">{children}</div>}
    </div>
  );
}

function toggleValue(list, value) {
  return list.includes(value) ? list.filter((v) => v !== value) : [...list, value];
}

/** Searchable multi-select checkbox list. */
function CheckboxList({ options, selected, onToggle, searchable = false, emptyLabel, t }) {
  const [query, setQuery] = useState('');
  const filtered = useMemo(() => {
    if (!searchable || !query.trim()) return options;
    const q = query.trim().toLowerCase();
    return options.filter((o) => String(o).toLowerCase().includes(q));
  }, [options, query, searchable]);

  return (
    <div className="st-checklist">
      {searchable && (
        <input
          type="text"
          className="st-checklist-search"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder={t('Filter', 'Filter\u2026')}
        />
      )}
      <div className="st-checklist-scroll">
        {filtered.length === 0 && (
          <div className="st-empty">{emptyLabel || t('NoOptions', 'No options')}</div>
        )}
        {filtered.map((opt) => (
          <label key={opt} className="st-check">
            <input
              type="checkbox"
              checked={selected.includes(opt)}
              onChange={() => onToggle(opt)}
            />
            <span>{opt}</span>
          </label>
        ))}
      </div>
    </div>
  );
}

// Unified key filter applied to both Copart and IAAI. The backend maps
// "has"/"no" to each auction's own field (Copart hk / IAAI KeyFOB).
const KEY_OPTIONS = [
  { value: '', labelKey: 'Any', label: 'Any' },
  { value: 'has', labelKey: 'HasKeys', label: 'Has keys' },
  { value: 'no', labelKey: 'NoKeys', label: 'No keys' },
];

export default function StaticFiltersSidebar({
  t,
  availableMakes = [],
  availableModelGroups = [],
  availableLocations = [],
  availableDriveWheels = [],
  auctions, setAuctions,
  makes, setMakes,
  models, setModels,
  locations, setLocations,
  yearMin, setYearMin,
  yearMax, setYearMax,
  odometerMin, setOdometerMin,
  odometerMax, setOdometerMax,
  buyNowMin, setBuyNowMin,
  buyNowMax, setBuyNowMax,
  driveWheel, setDriveWheel,
  keys, setKeys,
  hideSold, setHideSold,
  onReset,
  activeCount = 0,
}) {
  const auctionSelected = (name) =>
    auctions.some((a) => String(a).toLowerCase() === name.toLowerCase());

  return (
    <aside className="st-sidebar" aria-label={t('Filters', 'Filters')}>
      <div className="st-sidebar-head">
        <h2 className="st-sidebar-title">{t('Filters', 'Filters')}</h2>
        <button type="button" className="st-reset" onClick={onReset} disabled={activeCount === 0}>
          {t('ResetAll', 'Reset all')}
        </button>
      </div>

      <Section title={t('Auction', 'Auction')} count={auctions.length}>
        <div className="st-auction-row">
          {['Copart', 'Iaai'].map((name) => (
            <button
              key={name}
              type="button"
              className={`st-auction-btn ${auctionSelected(name) ? 'selected' : ''}`}
              aria-pressed={auctionSelected(name)}
              onClick={() => setAuctions(toggleValue(auctions, name))}
            >
              <img src={`/${name.toLowerCase()}logo.png`} alt="" aria-hidden="true" />
              <span>{name}</span>
            </button>
          ))}
        </div>
      </Section>

      <Section title={t('Make', 'Make')} count={makes.length}>
        <CheckboxList
          t={t}
          options={availableMakes}
          selected={makes}
          onToggle={(v) => setMakes(toggleValue(makes, v))}
          searchable
        />
      </Section>

      <Section title={t('Model', 'Model')} count={models.length}>
        {makes.length === 0 ? (
          <div className="st-empty">{t('SelectMakeFirst', 'Select a make to see models')}</div>
        ) : (
          <CheckboxList
            t={t}
            options={availableModelGroups}
            selected={models}
            onToggle={(v) => setModels(toggleValue(models, v))}
            searchable
            emptyLabel={t('NoModels', 'No models for selected make(s)')}
          />
        )}
      </Section>

      <Section title={t('Location', 'Location')} count={locations.length}>
        <CheckboxList
          t={t}
          options={availableLocations}
          selected={locations}
          onToggle={(v) => setLocations(toggleValue(locations, v))}
          searchable
        />
      </Section>

      <Section title={t('Keys', 'Keys')} count={keys ? 1 : 0}>
        <div className="st-field">
          <label className="st-field-label">{t('HasKeysLabel', 'Has keys')}</label>
          <select value={keys} onChange={(e) => setKeys(e.target.value)}>
            {KEY_OPTIONS.map((o) => (
              <option key={o.labelKey} value={o.value}>{t(o.labelKey, o.label)}</option>
            ))}
          </select>
        </div>
      </Section>

      <Section title={t('YearRange', 'Year range')} count={(yearMin ? 1 : 0) + (yearMax ? 1 : 0)}>
        <div className="st-range">
          <input type="number" value={yearMin} onChange={(e) => setYearMin(e.target.value)} placeholder={t('Min', 'Min')} />
          <span>-</span>
          <input type="number" value={yearMax} onChange={(e) => setYearMax(e.target.value)} placeholder={t('Max', 'Max')} />
        </div>
      </Section>

      <Section title={t('Odometer', 'Odometer')} count={(odometerMin ? 1 : 0) + (odometerMax ? 1 : 0)}>
        <div className="st-range">
          <input type="number" min={0} value={odometerMin} onChange={(e) => setOdometerMin(e.target.value)} placeholder={t('Min', 'Min')} />
          <span>-</span>
          <input type="number" min={0} value={odometerMax} onChange={(e) => setOdometerMax(e.target.value)} placeholder={t('Max', 'Max')} />
        </div>
      </Section>

      <Section title={t('BuyNowPrice', 'Buy now price')} count={(buyNowMin ? 1 : 0) + (buyNowMax ? 1 : 0)}>
        <div className="st-range">
          <input type="number" min={0} value={buyNowMin} onChange={(e) => setBuyNowMin(e.target.value)} placeholder={t('Min', 'Min')} />
          <span>-</span>
          <input type="number" min={0} value={buyNowMax} onChange={(e) => setBuyNowMax(e.target.value)} placeholder={t('Max', 'Max')} />
        </div>
      </Section>

      <Section title={t('Drivetrain', 'Drivetrain')} count={driveWheel ? 1 : 0}>
        <div className="st-radio-row">
          {availableDriveWheels.map((dw) => (
            <label key={dw.value || 'all'} className={`st-radio ${driveWheel === dw.value ? 'selected' : ''}`}>
              <input
                type="radio"
                name="st-drive"
                checked={driveWheel === dw.value}
                onChange={() => setDriveWheel(dw.value)}
              />
              <span>{dw.label}</span>
            </label>
          ))}
        </div>
      </Section>

      <div className="st-section">
        <label className="st-check st-hidesold">
          <input type="checkbox" checked={hideSold} onChange={(e) => setHideSold(e.target.checked)} />
          <span>{t('HideSoldVehicles', 'Hide sold vehicles')}</span>
        </label>
      </div>
    </aside>
  );
}
