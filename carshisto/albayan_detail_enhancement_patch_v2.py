#!/usr/bin/env python3
"""Safely patch CarHisto detail-page translations and selected IAAI fields (v2).
Run from any directory with: python3 albayan_detail_enhancement_patch.py
It edits only the paths below and creates timestamped backups first.
"""
from pathlib import Path
from datetime import datetime
import json
import shutil
import sys

ROOT = Path('/var/www/carshisto')
FRONT = ROOT / 'carhisto-react'
PATHS = {
    'views': ROOT / 'cars/views.py',
    'details': FRONT / 'src/components/VehicleDetails.jsx',
    'values': FRONT / 'src/utils/translateValue.js',
    'index_js': FRONT / 'src/index.js',
    'index_css': FRONT / 'src/index.css',
    'en': FRONT / 'public/locales/en/translation.json',
    'ar': FRONT / 'public/locales/ar/translation.json',
}

for name, path in PATHS.items():
    if not path.is_file():
        raise SystemExit(f'Missing required file ({name}): {path}')

texts = {name: path.read_text(encoding='utf-8') for name, path in PATHS.items()
         if name not in ('en', 'ar')}

def replace_once(name, old, new, label, last=False):
    source = texts[name]
    count = source.count(old)
    if count < 1:
        raise RuntimeError(f'Could not find patch anchor: {label}')
    if last:
        pos = source.rfind(old)
        texts[name] = source[:pos] + new + source[pos + len(old):]
    else:
        if count != 1:
            raise RuntimeError(f'Patch anchor is not unique ({label}): {count} matches')
        texts[name] = source.replace(old, new, 1)

# Translation values used by actual Copart/IAAI records and the added details.
extra_map = {
    'charcoal': 'Charcoal', 'tan': 'Tan', 'two tone': 'Two Tone', 'cream': 'Cream',
    'burn': 'Burn', 'teal': 'Teal', 'turquoise': 'Turquoise', 'pink': 'Pink',
    'champagne': 'Champagne', 'navy': 'Navy', 'pewter': 'Pewter',
    'dark brown': 'Dark Brown', 'light blue': 'Light Blue', 'ivory': 'Ivory',
    'pearl': 'Pearl', 'intact': 'Intact', 'deployed': 'Deployed',
    'missing': 'Missing', 'no airbags': 'No airbags',
    'front impact airbag driver': 'Front impact airbag driver',
    'front side impact airbag driver': 'Front side impact airbag driver',
    'overhead airbags': 'Overhead airbags',
    'front impact airbag passenger': 'Front impact airbag passenger',
    'front side impact airbag passenger': 'Front side impact airbag passenger',
    'knee airbag': 'Knee airbag', 'rear side impact airbag': 'Rear side impact airbag',
    'cushion airbag': 'Cushion airbag', 'center airbag front': 'Center airbag front',
    'airbag child seat sensor': 'Airbag child seat sensor',
    'head airbag': 'Head airbag', 'pelvic airbag': 'Pelvic airbag',
    'active (manual) belts': 'Active (Manual) Belts',
    'passive belts (automatic)': 'Passive Belts (Automatic)',
    'dual front air bag/active belts': 'Dual Front Air Bag/Active Belts',
    'driver front air bag/passenger active belts': 'Driver Front Air Bag/Passenger Active Belts',
    'dual air bags front and sides/active belts': 'Dual Air Bags Front and Sides/Active Belts',
    'driver front air bag/passenger unknown': 'Driver Front Air Bag/Passenger Unknown',
    'dual air bags front head and sides/active belts': 'Dual Air Bags Front Head and Sides/Active Belts',
    'suv/crossover': 'SUV/Crossover', 'suv': 'SUV', 'sedan': 'Sedan',
    'truck': 'Truck', 'hatchback': 'Hatchback', 'minivan': 'Minivan',
    'coupe': 'Coupe', 'pickup': 'Pickup', 'crew cab': 'Crew Cab',
    'passenger van': 'Passenger Van', 'sport utility': 'Sport Utility',
    'motorcycle': 'Motorcycle', 'travel trailer': 'Travel Trailer',
    'boat': 'Boat', 'motor home': 'Motor Home', 'vehicle': 'Vehicle',
    'complete': 'Complete', 'body only': 'Body Only',
    'partially dismantled': 'Partially Dismantled', 'frame only': 'Frame Only',
    'present': 'Present', 'collision': 'Collision', 'other': 'Other',
    'water': 'Water', 'theft': 'Theft', 'fire': 'Fire',
    'repairable-collision': 'Repairable-Collision',
    'branded if rebuilt': 'Branded if rebuilt', 'collision damage': 'Collision damage',
    'rebuilt': 'Rebuilt', 'clear': 'Clear',
    'united states': 'United States', 'mexico': 'Mexico', 'japan': 'Japan',
    'canada': 'Canada', 'south korea': 'South Korea', 'germany': 'Germany',
    'united kingdom': 'United Kingdom', 'china': 'China', 'france': 'France',
    'italy': 'Italy', 'brazil': 'Brazil', 'sweden': 'Sweden', 'spain': 'Spain',
    'bill of sale': 'Bill of Sale', 'billofsale': 'Bill of Sale',
    'water damage': 'Water Damage', 'salvage': 'Salvage', 'original': 'Original',
    'licensed dealers only': 'Licensed Dealers Only', 'all buyers': 'All Buyers',
}

# Add missing canonical lookup entries to the existing translation map.
values = texts['values']
import re
map_close = re.search(r'(?m)^  \};(?=\n\n  const key = map\[normalized\];)', values)
if not map_close:
    raise RuntimeError('Could not locate end of translateValue map before its lookup code')
map_start = values.find('  const map = {')
if map_start < 0 or map_start > map_close.start():
    raise RuntimeError('Could not locate translateValue map declaration')
existing_map_text = values[map_start:map_close.start()]
existing_keys = set(re.findall(r"^\s*['\"]([^'\"]+)['\"]\s*:", existing_map_text, re.M))
map_lines = ''.join(
    f'    {json.dumps(k, ensure_ascii=False)}: {json.dumps(v, ensure_ascii=False)},\n'
    for k, v in extra_map.items() if k not in existing_keys
)
values = values[:map_close.start()] + map_lines + values[map_close.start():]
old_tail = '''  const key = map[normalized];
  const translatedKey = key ? t(key) : t(value);

  return translatedKey || value;
};'''
new_tail = '''  const translateOne = (part) => {
    const raw = String(part).trim();
    if (!raw) return "";
    const key = map[raw.toLowerCase()];
    const translated = key ? t(key) : t(raw);
    return translated || raw;
  };

  // IAAI RestraintType is a semicolon-separated list of safety equipment.
  const rawValue = String(value).trim();
  if (rawValue.includes(";")) {
    const parts = rawValue.split(";").map((part) => part.trim()).filter(Boolean);
    if (parts.some((part) => map[part.toLowerCase()])) {
      return parts.map(translateOne).join("، ");
    }
  }

  return translateOne(rawValue) || value;
};'''
if old_tail not in values:
    raise RuntimeError('Could not locate translateValue return block')
texts['values'] = values.replace(old_tail, new_tail, 1)

# Expose only useful IAAI fields missing from the existing detail API.
replace_once(
    'views',
    '    "AirbagState": car.AirbagState,\n',
    '    "AirbagState": car.AirbagState,\n'
    '    "RestraintType": car.RestraintType,\n'
    '    "VehicleCondition": car.VehicleCondition,\n'
    '    "Lane": car.Lane,\n'
    '    "Aisle": car.Aisle,\n'
    '    "Slot": car.Slot,\n',
    'add IAAI safety and yard fields to detail API'
)

# Vehicle detail page additions. Deliberately do NOT add BodyStyleName/body style.
replace_once(
    'details',
    "import { Truck, Ship, DollarSign, Car, Settings, AlertTriangle, Copy } from 'lucide-react';",
    "import { Truck, Ship, DollarSign, Car, Settings, AlertTriangle, Copy, MapPin } from 'lucide-react';",
    'add MapPin icon'
)
replace_once(
    'details',
    '  const overviewLocation = shippingUiPreview\n',
    '''  const formatIaaiAirbagState = (value) => {
    const raw = String(value ?? '').trim();
    if (!raw) return null;
    const normalized = raw.toLowerCase();
    if (normalized === 'none' || normalized === '0' || normalized === 'no airbags') {
      return 'No airbags';
    }
    if (['intact', 'deployed', 'missing'].includes(normalized)) {
      return normalized.charAt(0).toUpperCase() + normalized.slice(1);
    }
    return raw;
  };

  const actualCashValueRaw = getDisplayValue(isIaai ? car?.ActualCashValue : null);
  const actualCashValue = actualCashValueRaw &&
    !/available\\s+two\\s+days\\s+before\\s+sale/i.test(actualCashValueRaw)
    ? actualCashValueRaw
    : null;

  const overviewLocation = shippingUiPreview
''',
    'add IAAI airbag formatter and hide ACV placeholder'
)

# Add useful vehicle classification; BodyStyleName is intentionally excluded.
replace_once(
    'details',
    '''        {
          key: 'cylinders',
          label: tr('Cylinders', 'Cylinders', 'عدد الأسطوانات'),
          value: getDisplayValue(isIaai ? car?.CylindersDesc : null, isIaai ? car?.Cylinders : null),
        },
      ].filter((item) => item.value),''',
    '''        {
          key: 'cylinders',
          label: tr('Cylinders', 'Cylinders', 'عدد الأسطوانات'),
          value: getDisplayValue(isIaai ? car?.CylindersDesc : null, isIaai ? car?.Cylinders : null),
        },
        {
          key: 'vehicle-class',
          label: t('Vehicle class', 'Vehicle class'),
          value: getDisplayValue(isIaai ? car?.VehicleClass : null),
        },
        {
          key: 'vehicle-segment',
          label: t('Vehicle segment', 'Vehicle segment'),
          value: getDisplayValue(isIaai ? car?.Segment : null),
        },
        {
          key: 'country-of-origin',
          label: t('Country of origin', 'Country of origin'),
          value: getDisplayValue(isIaai ? car?.CountryOfOrigin : null),
        },
      ].filter((item) => item.value),''',
    'add IAAI class, segment and origin'
)

# Make AirbagState.None visible as a meaningful value and add actual restraint equipment.
replace_once(
    'details',
    '''        {
          key: 'airbags',
          label: tr('Airbag status', 'Airbag status', 'حالة الوسائد الهوائية'),
          value: getDisplayValue(isIaai ? car?.AirbagState : null),
        },
        {
          key: 'sale-type',''',
    '''        {
          key: 'airbags',
          label: tr('Airbag status', 'Airbag status', 'حالة الوسائد الهوائية'),
          value: isIaai ? formatIaaiAirbagState(car?.AirbagState) : null,
        },
        {
          key: 'airbag-equipment',
          label: t('Airbag equipment', 'Airbag equipment'),
          value: getDisplayValue(isIaai ? car?.RestraintType : null),
        },
        {
          key: 'vehicle-condition',
          label: t('Vehicle condition', 'Vehicle condition'),
          value: getDisplayValue(isIaai ? car?.VehicleCondition : null),
        },
        {
          key: 'loss-type',
          label: t('Loss type', 'Loss type'),
          value: getDisplayValue(isIaai ? car?.LossTypeDesc : null),
        },
        {
          key: 'catalytic-converter',
          label: t('Catalytic converter', 'Catalytic converter'),
          value: getDisplayValue(isIaai ? car?.CatalyticConverter : null),
        },
        {
          key: 'sale-type',''',
    'translate IAAI airbags and add equipment/condition values'
)

# Avoid rendering empty IAAI-only sections on Copart records.
replace_once(
    'details',
    '{vehicleInfoSections.map((sectionInfo) => {',
    '{vehicleInfoSections.filter((sectionInfo) => sectionInfo.items.length > 0).map((sectionInfo) => {',
    'hide empty vehicle detail sections'
)

# Add title/valuation and auction-yard sections. Empty fields remain hidden.
end_anchor = '''      ].filter((item) => item.value),
    },
  ];

  return (
    <div className="space-y-6">'''
end_replacement = '''      ].filter((item) => item.value),
    },
    {
      key: 'title-and-valuation',
      title: t('Title and valuation', 'Title and valuation'),
      icon: DollarSign,
      items: [
        {
          key: 'title-type',
          label: t('Title type', 'Title type'),
          value: getDisplayValue(isIaai ? car?.Title : null),
        },
        {
          key: 'title-brand',
          label: t('Title brand', 'Title brand'),
          value: getDisplayValue(isIaai ? car?.TitleBrand : null),
        },
        {
          key: 'title-code',
          label: t('Title code', 'Title code'),
          value: getDisplayValue(isIaai ? car?.TitleCode : null),
        },
        {
          key: 'title-notes',
          label: t('Title notes', 'Title notes'),
          value: getDisplayValue(isIaai ? car?.TitleNotes : null),
        },
        {
          key: 'estimated-repair-cost',
          label: t('Estimated repair cost', 'Estimated repair cost'),
          value: getDisplayValue(isIaai ? car?.EstRepairCost : null),
        },
        {
          key: 'actual-cash-value',
          label: t('Actual cash value', 'Actual cash value'),
          value: actualCashValue,
        },
      ].filter((item) => item.value),
    },
    {
      key: 'auction-yard-position',
      title: t('Auction yard position', 'Auction yard position'),
      icon: MapPin,
      items: [
        { key: 'lane', label: t('Lane', 'Lane'), value: getDisplayValue(isIaai ? car?.Lane : null) },
        { key: 'aisle', label: t('Aisle', 'Aisle'), value: getDisplayValue(isIaai ? car?.Aisle : null) },
        { key: 'slot', label: t('Slot', 'Slot'), value: getDisplayValue(isIaai ? car?.Slot : null) },
      ].filter((item) => item.value),
    },
    {
      key: 'seller-and-buyer',
      title: t('Seller and buyer information', 'Seller and buyer information'),
      icon: Car,
      items: [
        { key: 'seller-provider', label: t('Seller / provider', 'Seller / provider'), value: getDisplayValue(isIaai ? car?.ProviderName : null) },
        { key: 'buyer-eligibility', label: t('Buyer eligibility', 'Buyer eligibility'), value: getDisplayValue(isIaai ? car?.WhoCanBuy : null) },
        { key: 'branch-state', label: t('Branch state', 'Branch state'), value: getDisplayValue(isIaai ? car?.BranchState : null) },
      ].filter((item) => item.value),
    },
  ];

  return (
    <div className="space-y-6">'''
replace_once('details', end_anchor, end_replacement,
             'append title/valuation and yard-position sections', last=True)

# Localized labels and common raw values. Existing translations are never overwritten.
translations_ar = {
    'Charcoal': 'فحمي', 'Tan': 'قمحي', 'Two Tone': 'بلونين', 'Cream': 'كريمي',
    'Burn': 'محترق', 'Teal': 'أزرق مخضر', 'Turquoise': 'فيروزي', 'Pink': 'وردي',
    'Champagne': 'شمبانيا', 'Navy': 'كحلي', 'Pewter': 'رمادي معدني',
    'Dark Brown': 'بني داكن', 'Light Blue': 'أزرق فاتح', 'Ivory': 'عاجي',
    'Pearl': 'لؤلؤي', 'Intact': 'سليمة', 'Deployed': 'منفتحة', 'Missing': 'مفقودة',
    'No airbags': 'لا توجد وسائد هوائية',
    'Front impact airbag driver': 'وسادة هوائية أمامية للسائق',
    'Front side impact airbag driver': 'وسادة هوائية جانبية أمامية للسائق',
    'Overhead airbags': 'وسائد هوائية علوية',
    'Front impact airbag passenger': 'وسادة هوائية أمامية للراكب',
    'Front side impact airbag passenger': 'وسادة هوائية جانبية أمامية للراكب',
    'Knee airbag': 'وسادة هوائية للركبة',
    'Rear side impact airbag': 'وسادة هوائية جانبية خلفية',
    'Cushion airbag': 'وسادة هوائية للمقعد',
    'Center airbag front': 'وسادة هوائية مركزية أمامية',
    'Airbag child seat sensor': 'مستشعر مقعد الأطفال',
    'Head airbag': 'وسادة هوائية للرأس', 'Pelvic airbag': 'وسادة هوائية للحوض',
    'Active (Manual) Belts': 'أحزمة أمان يدوية نشطة',
    'Passive Belts (Automatic)': 'أحزمة أمان سلبية (تلقائية)',
    'Dual Front Air Bag/Active Belts': 'وسادتان هوائيتان أماميتان وأحزمة أمان نشطة',
    'Driver Front Air Bag/Passenger Active Belts': 'وسادة أمامية للسائق وأحزمة أمان نشطة للراكب',
    'Dual Air Bags Front and Sides/Active Belts': 'وسائد هوائية أمامية وجانبية وأحزمة أمان نشطة',
    'Driver Front Air Bag/Passenger Unknown': 'وسادة أمامية للسائق؛ حالة وسادة الراكب غير معروفة',
    'Dual Air Bags Front Head and Sides/Active Belts': 'وسائد هوائية أمامية للرأس والجانبين وأحزمة أمان نشطة',
    'SUV/Crossover': 'دفع رباعي / كروس أوفر', 'SUV': 'مركبة رياضية متعددة الاستخدامات',
    'Sedan': 'سيدان', 'Truck': 'شاحنة', 'Hatchback': 'هاتشباك',
    'Minivan': 'ميني فان', 'Coupe': 'كوبيه', 'Pickup': 'بيك أب',
    'Crew Cab': 'مقصورة طاقم', 'Passenger Van': 'فان ركاب',
    'Sport Utility': 'مركبة رياضية متعددة الاستخدامات', 'Motorcycle': 'دراجة نارية',
    'Travel Trailer': 'مقطورة سفر', 'Boat': 'قارب', 'Motor Home': 'منزل متنقل',
    'Vehicle': 'مركبة', 'Complete': 'مكتملة', 'Body Only': 'الهيكل فقط',
    'Partially Dismantled': 'مفككة جزئياً', 'Frame Only': 'الإطار فقط',
    'Present': 'موجود', 'Collision': 'تصادم', 'Other': 'أخرى',
    'Water': 'أضرار مياه', 'Theft': 'سرقة', 'Fire': 'حريق',
    'Repairable-Collision': 'قابل للإصلاح - أضرار تصادم',
    'Branded if rebuilt': 'يعاد تصنيفها بعد إعادة البناء',
    'Collision damage': 'أضرار تصادم', 'Rebuilt': 'معاد بناؤه', 'Clear': 'سليم',
    'United States': 'الولايات المتحدة', 'Mexico': 'المكسيك', 'Japan': 'اليابان',
    'Canada': 'كندا', 'South Korea': 'كوريا الجنوبية', 'Germany': 'ألمانيا',
    'United Kingdom': 'المملكة المتحدة', 'China': 'الصين', 'France': 'فرنسا',
    'Italy': 'إيطاليا', 'Brazil': 'البرازيل', 'Sweden': 'السويد', 'Spain': 'إسبانيا',
    'Vehicle class': 'فئة المركبة', 'Vehicle segment': 'تصنيف المركبة',
    'Country of origin': 'بلد المنشأ', 'Airbag equipment': 'تجهيزات الوسائد الهوائية',
    'Vehicle condition': 'حالة المركبة', 'Loss type': 'نوع الخسارة',
    'Catalytic converter': 'المحول الحفاز', 'Title and valuation': 'الملكية والتقييم',
    'Title brand': 'تصنيف سند الملكية', 'Title code': 'رمز سند الملكية',
    'Title notes': 'ملاحظات سند الملكية',
    'Estimated repair cost': 'تكلفة الإصلاح التقديرية',
    'Actual cash value': 'القيمة النقدية الفعلية',
    'Auction yard position': 'موقع المركبة في ساحة المزاد',
    'Lane': 'المسار', 'Aisle': 'الممر', 'Slot': 'الخانة',
    'Bill of Sale': 'فاتورة بيع', 'Salvage': 'إنقاذ', 'Original': 'أصلي',
    'Water Damage': 'أضرار مياه', 'Licensed Dealers Only': 'للتجار المرخصين فقط',
    'All Buyers': 'جميع المشترين', 'Title type': 'نوع سند الملكية',
    'Seller and buyer information': 'معلومات البائع والمشتري',
    'Seller / provider': 'البائع / شركة التأمين',
    'Buyer eligibility': 'شروط أهلية المشتري', 'Branch state': 'ولاية فرع المزاد',
}

locale_en = json.loads(PATHS['en'].read_text(encoding='utf-8'))
locale_ar = json.loads(PATHS['ar'].read_text(encoding='utf-8'))
for key in translations_ar:
    locale_en.setdefault(key, key)
    locale_ar.setdefault(key, translations_ar[key])

# Self-host IBM Plex Sans Arabic from public/fonts (no npm dependency changes).
font_css = r"""

/* Arabic typography: self-hosted IBM Plex Sans Arabic; English remains unchanged. */
@font-face {
  font-family: 'IBM Plex Sans Arabic';
  src: url('/fonts/ibm-plex-sans-arabic-400.woff2') format('woff2');
  font-style: normal;
  font-weight: 400;
  font-display: swap;
}
@font-face {
  font-family: 'IBM Plex Sans Arabic';
  src: url('/fonts/ibm-plex-sans-arabic-500.woff2') format('woff2');
  font-style: normal;
  font-weight: 500;
  font-display: swap;
}
@font-face {
  font-family: 'IBM Plex Sans Arabic';
  src: url('/fonts/ibm-plex-sans-arabic-600.woff2') format('woff2');
  font-style: normal;
  font-weight: 600;
  font-display: swap;
}
@font-face {
  font-family: 'IBM Plex Sans Arabic';
  src: url('/fonts/ibm-plex-sans-arabic-700.woff2') format('woff2');
  font-style: normal;
  font-weight: 700;
  font-display: swap;
}
html[lang='ar'] body,
html[lang='ar'] body *:not(code):not(pre) {
  font-family: 'IBM Plex Sans Arabic', sans-serif;
}
"""
if "IBM Plex Sans Arabic" not in texts['index_css']:
    texts['index_css'] += font_css

# Validate JSON before writing anything.
json.dumps(locale_en, ensure_ascii=False)
json.dumps(locale_ar, ensure_ascii=False)

# Back up all changed files, then write.
timestamp = datetime.now().strftime('%Y%m%d-%H%M%S')
write_data = dict(texts)
write_data['en'] = json.dumps(locale_en, ensure_ascii=False, indent=2) + '\n'
write_data['ar'] = json.dumps(locale_ar, ensure_ascii=False, indent=2) + '\n'
for name, content in write_data.items():
    path = PATHS[name]
    backup = path.with_name(path.name + f'.bak-details-{timestamp}')
    shutil.copy2(path, backup)
    path.write_text(content, encoding='utf-8')
    print(f'Updated: {path}')
    print(f'Backup:  {backup}')

print('\nPatch applied. BodyStyleName/body style was NOT added to the detail page.')
print('Font files must be copied into public/fonts before build; no npm dependency was added.')
print('NoOfAirbags, WheelsMissing and SpareTireInd were intentionally excluded because the sampled data is not useful/reliable.')
