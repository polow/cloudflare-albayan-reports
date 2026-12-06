import React, { lazy } from 'react';
import { Routes, Route } from 'react-router-dom';

const App = lazy(() => import('./App'));
const SearchTest = lazy(() => import('./pages/SearchTest'));
const CarDetailPage = lazy(() => import('./pages/CarDetailPage'));
const LegalDisclaimer = lazy(() => import('./pages/LegalDisclaimer'));
const FairUsePage = lazy(() => import('./pages/FairUsePage'));
const NotFoundPage = lazy(() => import('./pages/NotFoundPage'));

const AppRoutes = () => (
  <Routes>
    <Route path="/" element={<App />} />
    <Route path="/search" element={<App />} />
    <Route path="/advanced-search" element={<SearchTest />} />
    <Route path="/search-test" element={<SearchTest />} />
    <Route path="/car/:vin/:carSlug" element={<CarDetailPage />} />
    <Route path="/legal-disclaimer" element={<LegalDisclaimer />} />
    <Route path="/fair-use" element={<FairUsePage />} />
    <Route path="*" element={<NotFoundPage />} />
  </Routes>
);

export default AppRoutes;
