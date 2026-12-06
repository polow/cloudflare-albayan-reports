import { useTranslation } from 'react-i18next';
export default function FairUsePage() {
  const { t } = useTranslation();
  return (
    <div className="max-w-3xl mx-auto p-6">
      <h1 className="text-3xl font-bold mb-4">Fair Use Disclaimer</h1>

      <p className="mb-4">
        This website may display or process limited data and references from external 
        sources such as Copart and IAAI. This content is used solely for personal 
        research, analysis, and educational purposes. No commercial use is intended or 
        permitted.
      </p>

      <h2 className="text-2xl font-semibold mt-6 mb-2">Fair Use Statement</h2>
      <p className="mb-4">
        This website relies on the principles of “Fair Use” under U.S. Copyright Law 
        (Section 107). The content used on this site qualifies as fair use because it is:
      </p>

      <ul className="list-disc ml-6 mb-4">
        <li>Non-commercial and used only for personal or educational purposes.</li>
        <li>Transformative — data is analyzed, processed, or used to generate new insights.</li>
        <li>Limited in scope — only essential information is displayed.</li>
        <li>Not a replacement for the original services or content.</li>
      </ul>

      <h2 className="text-2xl font-semibold mt-6 mb-2">{t('CopyrightNotice','Copyright Notice')}</h2>
      <p className="mb-4">
        All copyrights remain with their respective owners. No ownership of Copart,
        IAAI, or any third-party intellectual property is claimed or implied.
      </p>

      <h2 className="text-2xl font-semibold mt-6 mb-2">Content Removal / DMCA Contact</h2>
      <p className="mb-4">
        If you are a copyright owner or authorized representative and believe that any
        content on this website infringes your rights, please contact us immediately:
      </p>

      <p className="mb-4 font-semibold text-blue-600">
        dmca@al-bayan.ly
      </p>

      <p className="mb-4">
        Please provide enough information to identify the material in question. Valid
        requests will be reviewed and acted upon as quickly as possible.
      </p>

      <h2 className="text-2xl font-semibold mt-6 mb-2">Good-Faith Intent</h2>
      <p className="mb-4">
        All content is used in good faith with no intention of violating copyright or 
        creating competition with original sources. This project exists solely to assist 
        the owner with personal analysis and calculations.
      </p>

      <p className="text-sm text-gray-600 mt-8">
        Last updated: {new Date().getFullYear()}
      </p>
    </div>
  );
}
