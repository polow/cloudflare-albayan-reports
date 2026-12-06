from rest_framework.decorators import api_view
from rest_framework.response import Response
from rest_framework import serializers
from .models import Car
from .cache_utils import cached_build

MODEL_GROUPS_TTL = 6 * 60 * 60

# Placeholder values the auction feeds use when the model is unknown.
_JUNK_MODELS = frozenset({
    '', 'NAN', 'NONE', 'NULL', 'N/A', 'UNKNOWN', 'OTHER', 'ALL OTHER',
    'ALL MODELS', 'BASE',
})


# ---------------------------------------------------------------
# Iaai location fallback: BranchName is sometimes a placeholder
# ('Dream Rides' / 'Virtual Lane A' / 'Virtual Lane B'). Substitute
# Name + (State) so the displayed location and shipping-rate JSON
# lookup match (ship_fees.json uses keys like 'Chicago-South (IL)').
# ---------------------------------------------------------------
_BOGUS_BRANCH = ('Dream Rides', 'Virtual Lane A', 'Virtual Lane B', 'Electric Vehicle Auctions', 'REC RIDES - Online-Exclusive', 'Specialty Division')
 
 
def _iaai_branch_name_fallback(instance):
    try:
        if (str(instance.auction).lower() == 'iaai'
                and str(instance.BranchName) in _BOGUS_BRANCH):
            return f"{instance.Name} ({str(instance.State).replace(' ', '')})"
    except Exception:
        pass
    return instance.BranchName
 
class CarSerializer(serializers.ModelSerializer):
    class Meta:
        model = Car
        fields = '__all__'  # Or list specific fields e.g. ['vin', 'auction', 'currentBid']
 
    def to_representation(self, instance):
        data = super().to_representation(instance)
        data['BranchName'] = _iaai_branch_name_fallback(instance)
        return data


def collapse_model_groups(names):
    """Reduce raw model strings to base models.

    Copart's ``modelGroup`` and IAAI's ``Model`` both mix base models with
    trim/body variants (``SPORTAGE``, ``SPORTAGE LX``, ``SPORTAGE HYBRID``,
    ``SPORTAGE H`` ...). A variant is any name that starts with another
    listed name followed by a space, so it folds into that base; names with
    no such base (``GRAND HIGHLANDER``, ``LAND CRUISER``, ``FORTE5``) stay.
    The search filter matches models with ``icontains``, so selecting the
    base still finds every variant.
    """
    clean = set()
    for name in names:
        norm = ' '.join(str(name or '').upper().split())
        if norm in _JUNK_MODELS or norm.isdigit():
            continue
        clean.add(norm)

    kept = []
    for name in sorted(clean):  # a base sorts before every "BASE ..." variant
        if any(name.startswith(base + ' ') for base in kept):
            continue
        kept.append(name)
    return kept


@api_view(['GET'])
def model_groups_by_make(request):
    make = request.GET.get('mkn')
    if not make:
        return Response([])

    # Accept a single make (?mkn=TOYOTA) or several comma-separated makes
    # (?mkn=TOYOTA,KIA) for the multi-select /search-test sidebar.
    makes = [m.strip() for m in make.split(',') if m.strip()]
    if not makes:
        return Response([])

    # Opt-in IAAI models (search-test passes include_iaai=1). The live /search
    # page (CarListAPIView) never lists IAAI cars, so its Copart-only model
    # dropdown must stay unchanged — hence this is off by default.
    include_iaai = str(request.GET.get('include_iaai', '')).lower() in ('1', 'true', 'yes')

    cache_key = ('model_groups:v2:' + ('iaai:' if include_iaai else '')
                 + ','.join(sorted(m.lower() for m in makes)))

    # Match makes with exact (index-using) equality on a handful of case
    # variants instead of `__iexact`. `mkn__iexact` forces UPPER() over the
    # whole ~multi-million row table (the btree index can't be used), which is
    # slow enough that the browser aborts the request. Copart makes are stored
    # upper-cased; IAAI `Make` casing varies, hence the variants.
    variants = set()
    for m in makes:
        variants.update({m, m.upper(), m.lower(), m.title()})
    variants = list(variants)

    def build():
        groups = set()
        # Copart: model grouping lives in `modelGroup`, keyed off the indexed `mkn`.
        groups.update(
            Car.objects
            .filter(mkn__in=variants)
            .exclude(modelGroup__isnull=True).exclude(modelGroup__exact='')
            .values_list('modelGroup', flat=True)
            .distinct()
        )
        if include_iaai:
            # IAAI: model lives in `Model`, keyed off the indexed `Make`.
            groups.update(
                Car.objects
                .filter(Make__in=variants)
                .exclude(Model__isnull=True).exclude(Model__exact='')
                .values_list('Model', flat=True)
                .distinct()
            )
        return collapse_model_groups(groups)

    # Single-flight: concurrent misses for the same make(s) run one scan and
    # the rest get the previous list instead of piling onto the DB.
    return Response(cached_build(cache_key, MODEL_GROUPS_TTL, build))

# ---------------------------------------------------------------
# Phase 9A3: slim serializer for landing-page car cards
# (~20 fields vs 28 in the public serializer -> ~3x smaller JSON)
# ---------------------------------------------------------------
class CarCardSerializer(serializers.ModelSerializer):
    class Meta:
        model = Car
        fields = (
            'vin', 'slug', 'auction', 'lot_number', 'created_at',
            'mkn', 'modelGroup', 'Make', 'Model',
            'lcy', 'Year',
            'yn', 'BranchName',
            'orr', 'bnp', 'minimumBidAmount', 'decimalHighBidAmount',
            'startBid', 'timedAuctionInd', 'timedAuctionCloseTime',
            'imageH1', 'imageL1',
            'ad', 'AuctionDateTime',
        )
 
    def to_representation(self, instance):
        data = super().to_representation(instance)
        data['BranchName'] = _iaai_branch_name_fallback(instance)
        return data
