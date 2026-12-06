import './index.css';
import React, { Suspense, StrictMode } from 'react';
import ReactDOM from 'react-dom/client';
import { BrowserRouter } from 'react-router-dom';
import AppRoutes from './AppRoutes';
import ErrorBoundary from './components/ErrorBoundary';
import './i18n';



// Rewrite IAAI/Copart image URLs to local cache proxy
(function() {
  const PATTERNS = [
    [/^https?:\/\/vis\.iaai\.com\//, '/img/iaai/'],
    [/^https?:\/\/images\.copart\.com\//, '/img/copart/'],
  ];
  const rewrite = (url) => {
    if (typeof url !== 'string') return url;
    for (const [re, prefix] of PATTERNS) {
      if (re.test(url)) return url.replace(re, prefix);
    }
    return url;
  };
  const origSrc = Object.getOwnPropertyDescriptor(HTMLImageElement.prototype, 'src');
  Object.defineProperty(HTMLImageElement.prototype, 'src', {
    get: origSrc.get,
    set: function(v) { origSrc.set.call(this, rewrite(v)); },
    configurable: true,
  });
  const origSetAttr = Element.prototype.setAttribute;
  Element.prototype.setAttribute = function(name, value) {
    if (name === 'src' && this.tagName === 'IMG') value = rewrite(value);
    return origSetAttr.call(this, name, value);
  };
})();

const root = ReactDOM.createRoot(document.getElementById('root'));
root.render(
  <StrictMode>
    <ErrorBoundary>
      <Suspense fallback={<div className="app-loading" aria-busy="true" />}>
        <BrowserRouter>
          <AppRoutes />
        </BrowserRouter>
      </Suspense>
    </ErrorBoundary>
  </StrictMode>
);
