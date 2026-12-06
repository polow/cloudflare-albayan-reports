import React from 'react';
import { useTranslation } from 'react-i18next';
import { getAuctionLink, getLotNumber } from '../utils/lotHelpers';
import { copyToClipboard } from '../utils/copyToClipboard';

const AuctionLink = ({ car, copied, setCopied }) => {
  const { t } = useTranslation();
  const lot = getLotNumber(car);
  const link = getAuctionLink(car, lot);

  if (!lot) {
    return <p><strong>{t('LotURL')}:</strong> -</p>;
  }

  if (link) {
    return (
      <div className="lot-link-wrapper">
        <a
          href={link}
          target="_blank"
          rel="noopener noreferrer"
          className="lot-btn"
          onClick={(e) => e.stopPropagation()}
        >
          {lot}
        </a>
        <button
          className="copy-btn"
          title="Copy auction link"
          onClick={(e) => {
            e.stopPropagation();
            copyToClipboard(link);
            setCopied(true);
            setTimeout(() => setCopied(false), 1000);
          }}
        >
          {copied ? '✅' : '📋'}
        </button>
      </div>
    );
  }

  return <button className="lot-btn" onClick={() => window.location.href = `/lot/${lot}`}>{lot}</button>;
};

export default AuctionLink;
