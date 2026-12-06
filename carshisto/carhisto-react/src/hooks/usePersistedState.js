import { useEffect, useState } from 'react';

const safeGet = (key) => {
  try {
    return typeof window === 'undefined' ? null : window.localStorage.getItem(key);
  } catch (e) {
    return null;
  }
};

const safeSet = (key, value) => {
  try {
    if (typeof window !== 'undefined') {
      window.localStorage.setItem(key, value);
    }
  } catch (e) {
    /* ignore quota / private-mode errors */
  }
};

export default function usePersistedState(
  key,
  initial,
  parse = (x) => x,
  serialize = String
) {
  const [value, setValue] = useState(() => {
    const raw = safeGet(key);
    if (raw == null) return initial;
    try {
      return parse(raw);
    } catch (e) {
      return initial;
    }
  });

  useEffect(() => {
    safeSet(key, serialize(value));
  }, [key, value, serialize]);

  return [value, setValue];
}

export const jsonParse = (fallback) => (raw) => {
  try {
    return JSON.parse(raw);
  } catch (e) {
    return fallback;
  }
};

export const jsonSerialize = (value) => JSON.stringify(value);
