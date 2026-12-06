import i18n from 'i18next';
import { initReactI18next } from 'react-i18next';
import LanguageDetector from 'i18next-browser-languagedetector';
import HttpApi from 'i18next-http-backend';

const SUPPORTED_LANGUAGES = ['en', 'ar'];

const languageDetectorOptions = {
  order: ['localStorage', 'navigator'],
  lookupLocalStorage: 'i18nextLng',
  caches: ['localStorage'],
};

i18n
  .use(HttpApi)
  .use(LanguageDetector)
  .use(initReactI18next)
  .init({
    fallbackLng: 'en',
    supportedLngs: SUPPORTED_LANGUAGES,
    nonExplicitSupportedLngs: false,
    load: 'languageOnly',
    debug: false,
    interpolation: {
      escapeValue: false,
    },
    backend: {
      loadPath: `${process.env.PUBLIC_URL || ''}/locales/{{lng}}/translation.json`,
    },
    detection: languageDetectorOptions,
    react: {
      useSuspense: true,
    },
  });


const applyDir = (lng) => {
  const dir = lng && lng.startsWith('ar') ? 'rtl' : 'ltr';
  if (typeof document !== 'undefined') {
    document.documentElement.setAttribute('dir', dir);
    document.documentElement.setAttribute('lang', lng || 'en');
  }
};
i18n.on('languageChanged', applyDir);
i18n.on('initialized', () => applyDir(i18n.language));
applyDir(i18n.language);

export default i18n;
