import React from 'react';
import { Link } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { Facebook, Twitter, Instagram, Linkedin, Youtube } from 'lucide-react';

const SOCIAL_URLS = {
  facebook: 'https://www.facebook.com/albayanunited',
  twitter: '',
  instagram: '',
  linkedin: '',
  youtube: '',
};

const SOCIAL_ICONS = {
  facebook: Facebook,
  twitter: Twitter,
  instagram: Instagram,
  linkedin: Linkedin,
  youtube: Youtube,
};

const Footer = () => {
  const { t } = useTranslation();
  const iconStyle = { margin: '0 0.6rem', color: '#333' };

  const visibleSocials = Object.entries(SOCIAL_URLS).filter(
    ([, url]) => url && url !== '#'
  );

  return (
    <footer
      style={{
        borderTop: '1px solid #eee',
        padding: '1rem',
        marginTop: '2rem',
        textAlign: 'center',
      }}
    >
      {visibleSocials.length > 0 && (
        <div style={{ marginBottom: '0.5rem' }}>
          {visibleSocials.map(([name, url]) => {
            const Icon = SOCIAL_ICONS[name];
            return (
              <a
                key={name}
                href={url}
                target="_blank"
                rel="noopener noreferrer"
                aria-label={t(`Social.${name}`, name)}
                style={iconStyle}
              >
                <Icon size={18} />
              </a>
            );
          })}
        </div>
      )}

      <div style={{ marginBottom: '0.5rem', fontSize: '0.85rem' }}>
        <Link to="/legal-disclaimer" style={{ color: '#666', marginRight: '1rem' }}>
          {t('LegalDisclaimer', 'Legal Disclaimer')}
        </Link>
        <Link to="/fair-use" style={{ color: '#666' }}>
          {t('FairUse', 'Fair Use')}
        </Link>
      </div>

      <div style={{ fontSize: '0.9rem', color: '#666' }}>
        © {new Date().getFullYear()}{' '}
        {t('Copyright', 'Albayan United Co. All rights reserved.')}
      </div>
    </footer>
  );
};

export default Footer;
