import React from 'react';
import { Link } from 'react-router-dom';
import { useTranslation } from 'react-i18next';

const NotFoundPage = () => {
  const { t } = useTranslation();
  return (
    <div
      role="main"
      style={{
        padding: '4rem 2rem',
        maxWidth: 600,
        margin: '0 auto',
        textAlign: 'center',
      }}
    >
      <h1>{t('NotFound.Title', '404 — Page not found')}</h1>
      <p style={{ color: '#666' }}>
        {t('NotFound.Body', "The page you're looking for doesn't exist.")}
      </p>
      <Link to="/">{t('NotFound.HomeLink', 'Back to home')}</Link>
    </div>
  );
};

export default NotFoundPage;
