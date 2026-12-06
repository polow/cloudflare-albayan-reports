import axios from 'axios';

const HTTPS_PREFIX = 'https://';
const API_BASE = process.env.REACT_APP_BASE_API;
const DEFAULT_TIMEOUT_MS = 15000;

function ensureHttps(url) {
  if (!url) return url;
  if (url.startsWith('http://')) {
    return HTTPS_PREFIX + url.slice('http://'.length);
  }
  if (!url.startsWith('https://') && !url.startsWith('/')) {
    return HTTPS_PREFIX + url;
  }
  return url;
}

const apiClient = axios.create({
  baseURL: API_BASE,
  timeout: DEFAULT_TIMEOUT_MS,
});

apiClient.interceptors.response.use(
  (response) => response,
  (error) => {
    // Pass cancellation errors through untouched so callers can detect them
    // by name and silently skip (used heavily by AbortController-driven fetches).
    if (
      axios.isCancel?.(error) ||
      error?.code === 'ERR_CANCELED' ||
      error?.name === 'CanceledError' ||
      error?.name === 'AbortError'
    ) {
      return Promise.reject(error);
    }
    // Normalize axios errors so callers can render a useful message.
    const status = error.response?.status;
    const data = error.response?.data;
    const message =
      (data && (data.detail || data.message)) ||
      error.message ||
      'Request failed';
    return Promise.reject(Object.assign(new Error(message), { status, cause: error }));
  }
);

export const endpoints = {
  cars: () => '/root/api/cars/',
  carsSearchTest: () => '/root/api/cars/search-test/',
  carDetail: (vin, slug, recordId) => {
    const path = `/root/api/${encodeURIComponent(vin)}/${encodeURIComponent(slug)}/`;
    return recordId != null && String(recordId) !== ''
      ? `${path}?record_id=${encodeURIComponent(recordId)}`
      : path;
  },
  locations: () => '/root/api/locations/',
  makes: () => '/root/api/unique_mkn/',
  modelGroups: (mkn, includeIaai = false) =>
    `/root/api/model-groups/?mkn=${encodeURIComponent(mkn)}${includeIaai ? '&include_iaai=1' : ''}`,
};

function buildParams(filters) {
  const params = new URLSearchParams();
  Object.entries(filters || {}).forEach(([key, value]) => {
    if (value === undefined || value === null || value === '') return;
    // Arrays -> comma-separated (multi-select make/model/location/auction).
    if (Array.isArray(value)) {
      const joined = value.filter((v) => v !== undefined && v !== null && v !== '').join(',');
      if (joined) params.append(key, joined);
      return;
    }
    params.append(key, String(value));
  });
  return params;
}

export const getCars = ({ filters = {}, fullUrl = null, signal } = {}) => {
  if (fullUrl) {
    return apiClient.get(ensureHttps(fullUrl), { signal }).then((res) => res.data);
  }
  const params = buildParams(filters);
  return apiClient
    .get(`${endpoints.cars()}?${params.toString()}`, { signal })
    .then((res) => res.data);
};

// Enhanced search endpoint powering the canonical /search page.
// Supports multi-select make/model/location and per-auction "has keys".
export const getCarsSearchTest = ({ filters = {}, fullUrl = null, signal } = {}) => {
  if (fullUrl) {
    return apiClient.get(ensureHttps(fullUrl), { signal }).then((res) => res.data);
  }
  const params = buildParams(filters);
  return apiClient
    .get(`${endpoints.carsSearchTest()}?${params.toString()}`, { signal })
    .then((res) => res.data);
};

export const getCarDetail = ({ vin, carSlug, recordId, signal } = {}) => {
  if (!vin) {
    return Promise.reject(new Error('Missing VIN for car detail request'));
  }
  return apiClient
    .get(endpoints.carDetail(vin, carSlug, recordId), { signal })
    .then((res) => res.data);
};

export const recordBidCalculatorEvent = (payload) =>
  apiClient.post('/root/api/bid-calculator-events/', payload).then((res) => res.data);

export const getLocations = ({ signal } = {}) =>
  apiClient.get(endpoints.locations(), { signal }).then((res) => res.data);

export const getMakes = ({ signal } = {}) =>
  apiClient.get(endpoints.makes(), { signal }).then((res) => res.data);

// Back-compat alias for existing imports of `getmkn`.
export const getmkn = getMakes;

export const getModelGroups = ({ mkn, includeIaai = false, signal } = {}) =>
  apiClient.get(endpoints.modelGroups(mkn, includeIaai), { signal }).then((res) => res.data);

export default apiClient;
