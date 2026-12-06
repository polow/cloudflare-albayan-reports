import { useMemo } from 'react';
import { useTranslation } from 'react-i18next';

export const useTimeLeft = (auctionDate) => {
  const { t } = useTranslation();

  return useMemo(() => {
    if (!auctionDate) return t('Unknown');

    const auctionTime = !isNaN(auctionDate)
      ? new Date(parseFloat(auctionDate) * 1000)
      : new Date(auctionDate);

    if (isNaN(auctionTime.getTime())) return t('InvalidDate');

    const now = new Date();
    const diffMs = auctionTime - now;
    if (diffMs <= 0) return t('AuctionEnded');

    const days = Math.floor(diffMs / (1000 * 60 * 60 * 24));
    const hours = Math.floor((diffMs / (1000 * 60 * 60)) % 24);
    const minutes = Math.floor((diffMs / (1000 * 60)) % 60);

    if (days > 0) return `${days}${t('Days')} ${hours}${t('Hours')}`;
    if (hours > 0) return `${hours}${t('Hours')} ${minutes}${t('Minutes')}`;
    return `${minutes}${t('Minutes')}`;
  }, [auctionDate, t]);
};
