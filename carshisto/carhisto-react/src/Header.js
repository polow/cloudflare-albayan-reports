import React, { useState } from 'react';
import { Link, useLocation } from 'react-router-dom';
import { ReactComponent as EnFlag } from './assets/en-flag.svg';
import { ReactComponent as ArFlag } from './assets/ar-flag.svg';
import logo from './assets/logo.png';
import './Header.css';

const CarIcon = () => (
  <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor"
    strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <path d="M5 17h14M6 17l1.5-5h9L18 17M7.5 12l1-3.5h7l1 3.5" />
    <circle cx="7.5" cy="17" r="1.5" /><circle cx="16.5" cy="17" r="1.5" />
  </svg>
);

const SearchIcon = () => (
  <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor"
    strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <circle cx="11" cy="11" r="7" /><path d="m20 20-3.5-3.5" />
  </svg>
);

const MenuIcon = ({ open }) => (
  <svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor"
    strokeWidth="2" strokeLinecap="round" aria-hidden="true">
    {open
      ? <path d="M6 6l12 12M18 6L6 18" />
      : <path d="M4 7h16M4 12h16M4 17h16" />}
  </svg>
);

export default function Header({ t, i18n }) {
  const [open, setOpen] = useState(false);
  const { pathname } = useLocation();
  const lang = i18n.language || 'en';
  const isAr = lang.startsWith('ar');

  const changeLang = (next) => {
    i18n.changeLanguage(next).catch((err) => {
      // eslint-disable-next-line no-console
      console.error('Failed to change language', err);
    });
  };

  const isSearch = pathname.startsWith('/advanced-search') || pathname.startsWith('/search-test');

  return (
    <header className="site-nav">
      <div className="site-nav__inner">
        <Link to="/" className="site-nav__brand" aria-label={t('HomeLink', 'Home')} onClick={() => setOpen(false)}>
          <img src={logo} alt={t('CompanyBannerAlt', 'Albayan United')} className="site-nav__logo" />
          <span className="site-nav__brand-text">
            <span className="site-nav__brand-name">{t('BrandName', 'Albayan Auctions')}</span>
            <span className="site-nav__brand-tag">{t('BrandTag', 'Copart + IAAI export')}</span>
          </span>
        </Link>

        <button
          type="button"
          className="site-nav__toggle"
          aria-expanded={open}
          aria-controls="site-nav-menu"
          aria-label={t('Menu', 'Menu')}
          onClick={() => setOpen((v) => !v)}
        >
          <MenuIcon open={open} />
        </button>

        <nav id="site-nav-menu" className={`site-nav__menu ${open ? 'is-open' : ''}`}>
          <a
            href="/marketplace/"
            className="nav-btn nav-btn--primary"
            aria-label={t('marketplace_nav', 'Cars for sale')}
          >
            <CarIcon />
            <span>{t('marketplace_nav', 'Cars for sale')}</span>
          </a>
          <Link
            to="/advanced-search"
            className={`nav-btn nav-btn--ghost ${isSearch ? 'is-active' : ''}`}
            aria-current={isSearch ? 'page' : undefined}
            onClick={() => setOpen(false)}
          >
            <SearchIcon />
            <span>{t('AdvancedSearch', 'Advanced search')}</span>
          </Link>

          <div className="nav-lang" role="group" aria-label={t('Language', 'Language')}>
            <button
              type="button"
              className={`nav-lang__opt ${!isAr ? 'is-selected' : ''}`}
              aria-pressed={!isAr}
              onClick={() => changeLang('en')}
            >
              <EnFlag className="nav-lang__flag" />
              EN
            </button>
            <button
              type="button"
              className={`nav-lang__opt ${isAr ? 'is-selected' : ''}`}
              aria-pressed={isAr}
              onClick={() => changeLang('ar')}
            >
              <ArFlag className="nav-lang__flag" />
              عربي
            </button>
          </div>
        </nav>
      </div>
    </header>
  );
}
