import { useTranslation } from 'react-i18next';
export default function LegalDisclaimer() {
  const { t } = useTranslation();
  return (
    <div className="max-w-3xl mx-auto p-6">
      <h1 className="text-3xl font-bold mb-4">{t('LegalDisclaimer','Legal Disclaimer')}</h1>

      <p className="mb-4">
        This website is a personal, non-commercial project created solely for research,
        personal analysis, and educational use. All data presented here is collected for
        private calculations and internal evaluation only.
      </p>

      <h2 className="text-2xl font-semibold mt-6 mb-2">No Affiliation</h2>
      <p className="mb-4">
        This website is not affiliated with, endorsed by, or associated with Copart,
        IAAI, or any other auction companies, brands, or organizations referenced on 
        this site. All trademarks, service marks, and logos remain the property of their 
        respective owners.
      </p>

      <h2 className="text-2xl font-semibold mt-6 mb-2">No Warranty</h2>
      <p className="mb-4">
        All information on this site is provided “as is” without any warranties, 
        guarantees, or representations regarding accuracy, completeness, or reliability. 
        Use of this site is at your own risk.
      </p>

      <h2 className="text-2xl font-semibold mt-6 mb-2">{t('DataSources','Data Sources')}</h2>
      <p className="mb-4">
        Any data obtained from external websites is used strictly for personal 
        educational purposes. If any external data source requests removal or 
        modification of content, such requests will be honored promptly.
      </p>

      <h2 className="text-2xl font-semibold mt-6 mb-2">No Professional Advice</h2>
      <p className="mb-4">
        Nothing on this website constitutes legal, financial, or professional advice. 
        Users should consult qualified professionals before making decisions based on 
        this information.
      </p>

      <p className="text-sm text-gray-600 mt-8">
        Last updated: {new Date().getFullYear()}
      </p>
    </div>
  );
}
