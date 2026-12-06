from django.urls import reverse
from django.db import models
from django.db.models import Case, DateTimeField, F, When
from django.conf import settings
from .utils import checkCarAuction, getbodyApi, normalize_body_style, updateAuctionInfo, getCopartInfoNew, getCoparImages
from carshisto.settings import MEDIA_ROOT
import os, time
import re
from decimal import Decimal, InvalidOperation
from django.utils import timezone
from datetime import datetime


_TRACKED_FIELDS = {
    "bnp",
    "hb",
    "decimalHighBidAmount",
    "minimumBidAmount",
}


class CarManager(models.Manager):
    def create(self, **kwargs):
        # Extract custom argument
        fetch_data = kwargs.pop("fetch_data", True)

        # Create instance without saving yet
        obj = self.model(**kwargs)

        # Save with your custom flag
        obj.save(fetch_data=fetch_data)

        return obj


# Field names ingested verbatim from IAAI's inventoryView.attributes payload.
IAAI_ATTRIBUTE_FIELDS = [
    'Action',
    'Aisle',
    'AllowPresaleInspection',
    'AuctionId',
    'BathroomDamage',
    'Battery',
    'BodyStyleCode',
    'BodyStyleName',
    'BranchLink',
    'BranchNumber',
    'BuiltInd',
    'BuyNowCloseDateTime',
    'CATIndicator',
    'CATText',
    'CertState',
    'CheckDigit',
    'ChromeDataInd',
    'ColorCode',
    'ConditionReportId',
    'ConditionReportURL',
    'CoolantLevel1',
    'CoolantLevel2',
    'CostOfRepairDocId',
    'CreatedDateTime',
    'CRExists',
    'CRLinkID',
    'CubicInchDisplacement',
    'DisplayLaneRunDateTime',
    'DisplayLocationACInd',
    'DisplayPremiumReport',
    'DriveLineTypeCode',
    'ECRExists',
    'ECRLinkID',
    'EmailTextForShare',
    'EngineDamage1',
    'EngineDamage2',
    'EngineHours1',
    'EngineHours2',
    'EngineInfo',
    'EngineInfo1',
    'EngineInfo2',
    'EngineRuns1',
    'EngineRuns2',
    'EngineSoundLink',
    'EngineStarts1',
    'EngineStarts2',
    'Flushed',
    'GeneratorHours',
    'HeavyVehicleFeeMsgInd',
    'HoursOfOperation',
    'Hubometer',
    'HybridIndicator',
    'Id',
    'IsACEBranch',
    'IsBranchVirtual',
    'IsDisplayProvider',
    'IsExcludedFromDDR',
    'IsGSAStock',
    'IsMarhabaBranch',
    'IsMaskACV',
    'IsOffsite',
    'IsShrinkWrap',
    'IsSpecialty',
    'IsUpStreamBranchStock',
    'KeyImageLink',
    'Lane',
    'LeadingImageID',
    'LoadingServicesAvailable',
    'LocationHours',
    'LocationOffsiteSaleInd',
    'LocID',
    'LocLatitude',
    'LocLongitude',
    'LocName',
    'Market',
    'MaterialParticularInd',
    'MinimumBidAmount',
    'Navigation',
    'NoOfAirbags',
    'OBDIIDocumentImageID',
    'OffsiteSaleInd',
    'OilLevel',
    'OilLevel1',
    'OilLevel2',
    'OnlineLocationName',
    'OperableInd',
    'PartsInfoExists',
    'Phone',
    'Pickled',
    'PickupInstructions',
    'PresaleOffsiteNote',
    'PresaleOtherInfo',
    'PromoText',
    'ProviderACV',
    'ProviderDesc',
    'ProviderGroupId',
    'ProviderTypeTimedAuction',
    'PublicAuctionInd',
    'Radiator',
    'RDProvider',
    'ReeferHours',
    'Reserve',
    'RestraintType',
    'SegmentCode',
    'SegmentDesc',
    'ShippingEligibility',
    'ShippingEligibilityTransport',
    'ShowConditionReportURL',
    'ShowDamageLinkMsg',
    'ShowDamageLinkMsgForTitleMax',
    'ShowLocationOnline',
    'ShowProvider',
    'SiteSaleIndicator',
    'Slot',
    'SpareTireInd',
    'Stall',
    'StorageLocationBranch',
    'StorageLocationBranchLink',
    'StorageLocationId',
    'StorageLocationLatitude',
    'StorageLocationLongitude',
    'Synonyms',
    'TBOInd',
    'TemplateType',
    'Tenant',
    'TimedAuctionIndicator',
    'TireFrontSize',
    'TireMake',
    'TireRearSize',
    'TowingServicesAvailable',
    'TrailerDamage',
    'TransmissionCode',
    'TransmissionDesc',
    'VehicleCondition',
    'VehicleGrade',
    'VersionId',
    'VIN',
    'VINMask',
    'VINStatus',
    'WheelsMissing',
    'WheelType',
    'WindowStickerInd',
    'Winterized',
]


def iaai_vehicle_info_value(json_data, key):
    """Look up a value by key in IAAI's inventoryView.vehicleInformation.$values.

    The list order shifts between lots, so entries must be matched by key,
    not by index.
    """
    try:
        for item in json_data['inventoryView']['vehicleInformation']['$values']:
            if item.get('key') == key and item.get('value'):
                return item['value']
    except Exception:
        pass
    return ""


def iaai_buy_now_amount(json_data):
    """Extract IAAI's buy-now amount from its changing response shapes."""
    attributes = (json_data.get('inventoryView') or {}).get('attributes') or {}
    prebid = (
        (json_data.get('auctionInformation') or {}).get('prebidInformation')
        or {}
    )
    for value in (
        attributes.get('buyNowAmount'),
        prebid.get('buyNowPrice'),
        prebid.get('buyNowOfferAmount'),
    ):
        if value in (None, ''):
            continue
        cleaned = re.sub(r'[^\d.]', '', str(value))
        if not cleaned:
            continue
        try:
            amount = int(Decimal(cleaned))
        except (InvalidOperation, ValueError):
            continue
        if amount > 0:
            return amount
    return 0


def parse_datetime(value, trim=0):
    if not value:
        return None

    if trim:
        value = value[:-trim]

    value = value.strip()

    # IAAI may return either 12-hour or 24-hour datetime formats.
    formats = (
        "%m/%d/%Y %I:%M:%S %p",  # Example: 09/17/2026 10:02:32 PM
        "%m/%d/%Y %H:%M:%S",     # Example: 09/17/2026 22:02:32
    )

    for fmt in formats:
        try:
            dt = datetime.strptime(value, fmt)
            break
        except ValueError:
            continue
    else:
        raise ValueError(
            f"time data {value!r} does not match supported datetime formats"
        )

    if timezone.is_naive(dt):
        dt = timezone.make_aware(dt)

    return dt


def conEpochtoTime(time):
    try:
        import datetime
        epoch_time = time
        date_time = datetime.datetime.fromtimestamp( epoch_time )
        return date_time
    except:
        print("Error 17")
        pass

# Create your models here.
class Car(models.Model):
    vin = models.CharField(null=True, blank=True, max_length=300, db_index=True)
    lot_number = models.CharField(null=True, blank=True, max_length=300, db_index=True)
    seller = models.CharField(null=True, blank=True, max_length=300)
    auction = models.CharField(null=True, blank=True, max_length=300, db_index=True)
    auction_date = models.BigIntegerField(null=True, blank=True, db_index=True)
    egn = models.CharField(null=True, blank=True, max_length=300)
    clr = models.CharField(null=True, blank=True, max_length=300)
    tmtp = models.CharField(null=True, blank=True, max_length=300)
    lcy = models.IntegerField(null=True, blank=True, db_index=True)
    soldToMember = models.IntegerField(null=True, blank=True, db_index=True)
    ft = models.CharField(null=True, blank=True, max_length=300)
    hk = models.CharField(null=True, blank=True, max_length=300, db_index=True)
    mkn = models.CharField(null=True, blank=True, max_length=300, db_index=True)
    tgc = models.CharField(null=True, blank=True, max_length=300)
    lmg = models.CharField(null=True, blank=True, max_length=300)
    modelGroup = models.CharField(null=True, blank=True, max_length=300, db_index=True)
    slug = models.SlugField(null=True, blank=True, max_length=250, db_index=True)


    buyTodayBid = models.CharField(null=True, blank=True, max_length=300)
    buyerNumber = models.CharField(null=True, blank=True, max_length=300)
    scn = models.CharField(null=True, blank=True, max_length=300)
    currentBid = models.CharField(null=True, blank=True, max_length=300, db_index=True)
    sellerReserveMet = models.CharField(null=True, blank=True, max_length=300)
    lotSold = models.BooleanField(null=True, default=False, db_index=True)
    # Optional verified auction engine video, stored per auction record.
    video_url = models.URLField(max_length=1000, null=True, blank=True)
    video_checked_at = models.DateTimeField(null=True, blank=True)
    saleStatus = models.CharField(null=True, blank=True, max_length=300, db_index=True)
    # Last time price/sold status was refreshed on-demand (see cars/live_refresh.py).
    detailsRefreshedAt = models.DateTimeField(null=True, blank=True)
    vehicleTypeCode = models.CharField(null=True, blank=True, max_length=300)
    odometerUOM = models.CharField(null=True, blank=True, max_length=300)
    lotPlugAcv = models.CharField(null=True, blank=True, max_length=300)
    la = models.CharField(null=True, blank=True, max_length=300)
    rc = models.CharField(null=True, blank=True, max_length=300)
    obc = models.CharField(null=True, blank=True, max_length=300)
    orr = models.IntegerField(null=True, blank=True)
    orr1 = models.IntegerField(null=True, blank=True)
    ord = models.CharField(null=True, blank=True, max_length=300)
    ld = models.CharField(null=True, blank=True, max_length=300, db_index=True)
    yn = models.CharField(null=True, blank=True, max_length=300, db_index=True)
    ad = models.DateTimeField(null=True, blank=True, db_index=True)
    copartEpoch = models.CharField(null=True, blank=True, max_length=300, db_index=True)
    lad = models.DateTimeField(null=True, blank=True)
    cy = models.CharField(null=True, blank=True, max_length=300)
    at = models.CharField(null=True, blank=True, max_length=300)
    aan = models.CharField(null=True, blank=True, max_length=300)
    hb = models.CharField(null=True, blank=True, max_length=300)
    ss = models.CharField(null=True, blank=True, max_length=300)
    bndc = models.CharField(null=True, blank=True, max_length=300)
    bnp = models.FloatField(blank=True, null=True, db_index=True)
    ts = models.CharField(null=True, blank=True, max_length=300)
    stt = models.CharField(null=True, blank=True, max_length=300)
    td = models.CharField(null=True, blank=True, max_length=300)
    tgd = models.CharField(null=True, blank=True, max_length=300)
    locCity = models.CharField(null=True, blank=True, max_length=300)
    locState = models.CharField(null=True, blank=True, max_length=300)
    dd = models.CharField(null=True, blank=True, max_length=300)
    sdd = models.CharField(null=True, blank=True, max_length=300)
    ltnte = models.CharField(null=True, blank=True, max_length=300)
    ess = models.CharField(null=True, blank=True, max_length=300)
    lcd = models.CharField(null=True, blank=True, max_length=300)
    drv = models.CharField(null=True, blank=True, max_length=300, db_index=True)
    vehTypDesc = models.CharField(null=True, blank=True, max_length=300)
    bstl = models.CharField(null=True, blank=True, max_length=300)
    last_sale_price = models.FloatField(null=True,blank=True)
    
    # Copart "sub-lot" flag: the car sits at an offsite sub-lot, which costs an
    # extra inland pickup fee (see the shipping estimate in the React UI).
    slfg = models.BooleanField(default=False)
    

    # IAAI

    SalvageId = models.CharField(null=True, blank=True, max_length=300)
    StockNumber = models.CharField(null=True, blank=True, max_length=300, db_index=True)
    Year = models.CharField(null=True, blank=True, max_length=300, db_index=True)
    Make = models.CharField(null=True, blank=True, max_length=300, db_index=True)
    Model = models.CharField(null=True, blank=True, max_length=300, db_index=True)
    Series = models.CharField(null=True, blank=True, max_length=300)
    InventoryType = models.CharField(null=True, blank=True, max_length=300)
    InventorySubType = models.CharField(null=True, blank=True, max_length=300)
    InventoryCategory = models.CharField(null=True, blank=True, max_length=300)
    InventoryStatus = models.CharField(null=True, blank=True, max_length=300)
    Title = models.CharField(null=True, blank=True, max_length=300)
    TitleBrand = models.CharField(null=True, blank=True, max_length=300)
    TitleCode = models.CharField(null=True, blank=True, max_length=300)
    WhoCanBuy = models.CharField(null=True, blank=True, max_length=300)
    PrimaryDamageCode = models.CharField(null=True, blank=True, max_length=300)
    PrimaryDamageDesc = models.CharField(null=True, blank=True, max_length=300)
    SecondaryDamageCode = models.CharField(null=True, blank=True, max_length=300)
    SecondaryDamageDesc = models.CharField(null=True, blank=True, max_length=300)
    LossTypeCode = models.CharField(null=True, blank=True, max_length=300)
    LossTypeDesc = models.CharField(null=True, blank=True, max_length=300)
    Keys = models.CharField(null=True, blank=True, max_length=300, db_index=True)
    KeyFOB = models.CharField(null=True, blank=True, max_length=300)
    StartsCode = models.CharField(null=True, blank=True, max_length=300)
    StartsDesc = models.CharField(null=True, blank=True, max_length=300)
    ODOValue = models.IntegerField(null=True, blank=True,default=0, db_index=True)
    ODOBrand = models.CharField(null=True, blank=True, max_length=300)
    ODOUoM = models.CharField(null=True, blank=True, max_length=300)
    AirbagState = models.CharField(null=True, blank=True, max_length=300)
    RunAndDrive = models.CharField(null=True, blank=True, max_length=300)
    Name = models.CharField(null=True, blank=True, max_length=300)
    Address = models.CharField(null=True, blank=True, max_length=300)
    City = models.CharField(null=True, blank=True, max_length=300)
    State = models.CharField(null=True, blank=True, max_length=300)
    Zip = models.CharField(null=True, blank=True, max_length=300)
    Link360 = models.CharField(null=True, blank=True, max_length=300)
    ProviderName = models.CharField(null=True, blank=True, max_length=300)
    ProviderGroup = models.CharField(null=True, blank=True, max_length=300)
    ProviderType = models.CharField(null=True, blank=True, max_length=300)
    Origin = models.CharField(null=True, blank=True, max_length=300)
    bodyStyleName = models.CharField(null=True, blank=True, max_length=300)
    Cylinders = models.CharField(null=True, blank=True, max_length=300) 
    CylindersDesc = models.CharField(null=True, blank=True, max_length=300)
    DriveLineType = models.CharField(null=True, blank=True, max_length=300)
    DriveLineTypeDesc = models.CharField(null=True, blank=True, max_length=300, db_index=True)
    EngineSize = models.CharField(null=True, blank=True, max_length=300)
    Segment = models.CharField(null=True, blank=True, max_length=300)
    ExteriorColor = models.CharField(null=True, blank=True, max_length=300)
    FuelTypeCode = models.CharField(null=True, blank=True, max_length=300)
    FuelTypeDesc = models.CharField(null=True, blank=True, max_length=300)
    FuelTypeOriginalDesc = models.CharField(null=True, blank=True, max_length=300)
    InteriorColor = models.CharField(null=True, blank=True, max_length=300)
    VehicleClass = models.CharField(null=True, blank=True, max_length=300)
    Transmission = models.CharField(null=True, blank=True, max_length=300)
    CountryOfOrigin = models.CharField(null=True, blank=True, max_length=300)
    BranchName = models.CharField(null=True, blank=True, max_length=300, db_index=True)
    decimalHighBidAmount = models.CharField(null=True, blank=True, max_length=300)
    BranchState = models.CharField(null=True, blank=True, max_length=300)
    Currency = models.CharField(null=True, blank=True, max_length=300)
    TitleState = models.CharField(null=True, blank=True, max_length=300)
    TitleStateName = models.CharField(null=True, blank=True, max_length=300)
    EngineInformation = models.CharField(null=True, blank=True, max_length=300)
    CatalyticConverter = models.CharField(null=True, blank=True, max_length=300)
    minimumBidAmount = models.FloatField(blank=True, null=True, db_index=True)
    startBid = models.FloatField(blank=True, null=True)
    timedAuctionInd = models.BooleanField(default=False)
    timedAuctionCloseTime = models.DateTimeField(null=True, blank=True)
    TitleSaleDoc = models.CharField(null=True, blank=True, max_length=300)
    startCode = models.CharField(null=True, blank=True, max_length=300)
    EstRepairCost = models.CharField(null=True, blank=True, max_length=300)
    TitleNotes = models.CharField(null=True, blank=True, max_length=300)

    # --- IAAI raw attribute fields (auto-ingested from inventoryView.attributes) ---
    Action = models.TextField(null=True, blank=True)
    Aisle = models.TextField(null=True, blank=True)
    AllowPresaleInspection = models.TextField(null=True, blank=True)
    AuctionId = models.TextField(null=True, blank=True)
    BathroomDamage = models.TextField(null=True, blank=True)
    Battery = models.TextField(null=True, blank=True)
    BodyStyleCode = models.TextField(null=True, blank=True)
    BodyStyleName = models.TextField(null=True, blank=True)
    BranchLink = models.TextField(null=True, blank=True)
    BranchNumber = models.TextField(null=True, blank=True)
    BuiltInd = models.TextField(null=True, blank=True)
    BuyNowCloseDateTime = models.TextField(null=True, blank=True)
    CATIndicator = models.TextField(null=True, blank=True)
    CATText = models.TextField(null=True, blank=True)
    CertState = models.TextField(null=True, blank=True)
    CheckDigit = models.TextField(null=True, blank=True)
    ChromeDataInd = models.TextField(null=True, blank=True)
    ColorCode = models.TextField(null=True, blank=True)
    ConditionReportId = models.TextField(null=True, blank=True)
    ConditionReportURL = models.TextField(null=True, blank=True)
    CoolantLevel1 = models.TextField(null=True, blank=True)
    CoolantLevel2 = models.TextField(null=True, blank=True)
    CostOfRepairDocId = models.TextField(null=True, blank=True)
    CreatedDateTime = models.TextField(null=True, blank=True)
    CRExists = models.TextField(null=True, blank=True)
    CRLinkID = models.TextField(null=True, blank=True)
    CubicInchDisplacement = models.TextField(null=True, blank=True)
    DisplayLaneRunDateTime = models.TextField(null=True, blank=True)
    DisplayLocationACInd = models.TextField(null=True, blank=True)
    DisplayPremiumReport = models.TextField(null=True, blank=True)
    DriveLineTypeCode = models.TextField(null=True, blank=True)
    ECRExists = models.TextField(null=True, blank=True)
    ECRLinkID = models.TextField(null=True, blank=True)
    EmailTextForShare = models.TextField(null=True, blank=True)
    EngineDamage1 = models.TextField(null=True, blank=True)
    EngineDamage2 = models.TextField(null=True, blank=True)
    EngineHours1 = models.TextField(null=True, blank=True)
    EngineHours2 = models.TextField(null=True, blank=True)
    EngineInfo = models.TextField(null=True, blank=True)
    EngineInfo1 = models.TextField(null=True, blank=True)
    EngineInfo2 = models.TextField(null=True, blank=True)
    EngineRuns1 = models.TextField(null=True, blank=True)
    EngineRuns2 = models.TextField(null=True, blank=True)
    EngineSoundLink = models.TextField(null=True, blank=True)
    EngineStarts1 = models.TextField(null=True, blank=True)
    EngineStarts2 = models.TextField(null=True, blank=True)
    Flushed = models.TextField(null=True, blank=True)
    GeneratorHours = models.TextField(null=True, blank=True)
    HeavyVehicleFeeMsgInd = models.TextField(null=True, blank=True)
    HoursOfOperation = models.TextField(null=True, blank=True)
    Hubometer = models.TextField(null=True, blank=True)
    HybridIndicator = models.TextField(null=True, blank=True)
    Id = models.TextField(null=True, blank=True)
    IsACEBranch = models.TextField(null=True, blank=True)
    IsBranchVirtual = models.TextField(null=True, blank=True)
    IsDisplayProvider = models.TextField(null=True, blank=True)
    IsExcludedFromDDR = models.TextField(null=True, blank=True)
    IsGSAStock = models.TextField(null=True, blank=True)
    IsMarhabaBranch = models.TextField(null=True, blank=True)
    IsMaskACV = models.TextField(null=True, blank=True)
    IsOffsite = models.TextField(null=True, blank=True)
    IsShrinkWrap = models.TextField(null=True, blank=True)
    IsSpecialty = models.TextField(null=True, blank=True)
    IsUpStreamBranchStock = models.TextField(null=True, blank=True)
    KeyImageLink = models.TextField(null=True, blank=True)
    Lane = models.TextField(null=True, blank=True)
    LeadingImageID = models.TextField(null=True, blank=True)
    LoadingServicesAvailable = models.TextField(null=True, blank=True)
    LocationHours = models.TextField(null=True, blank=True)
    LocationOffsiteSaleInd = models.TextField(null=True, blank=True)
    LocID = models.TextField(null=True, blank=True)
    LocLatitude = models.TextField(null=True, blank=True)
    LocLongitude = models.TextField(null=True, blank=True)
    LocName = models.TextField(null=True, blank=True)
    Market = models.TextField(null=True, blank=True)
    MaterialParticularInd = models.TextField(null=True, blank=True)
    MinimumBidAmount = models.TextField(null=True, blank=True)
    Navigation = models.TextField(null=True, blank=True)
    NoOfAirbags = models.TextField(null=True, blank=True)
    OBDIIDocumentImageID = models.TextField(null=True, blank=True)
    OffsiteSaleInd = models.TextField(null=True, blank=True)
    OilLevel = models.TextField(null=True, blank=True)
    OilLevel1 = models.TextField(null=True, blank=True)
    OilLevel2 = models.TextField(null=True, blank=True)
    OnlineLocationName = models.TextField(null=True, blank=True)
    OperableInd = models.TextField(null=True, blank=True)
    PartsInfoExists = models.TextField(null=True, blank=True)
    Phone = models.TextField(null=True, blank=True)
    Pickled = models.TextField(null=True, blank=True)
    PickupInstructions = models.TextField(null=True, blank=True)
    PresaleOffsiteNote = models.TextField(null=True, blank=True)
    PresaleOtherInfo = models.TextField(null=True, blank=True)
    PromoText = models.TextField(null=True, blank=True)
    ProviderACV = models.TextField(null=True, blank=True)
    ProviderDesc = models.TextField(null=True, blank=True)
    ProviderGroupId = models.TextField(null=True, blank=True)
    ProviderTypeTimedAuction = models.TextField(null=True, blank=True)
    PublicAuctionInd = models.TextField(null=True, blank=True)
    Radiator = models.TextField(null=True, blank=True)
    RDProvider = models.TextField(null=True, blank=True)
    ReeferHours = models.TextField(null=True, blank=True)
    Reserve = models.TextField(null=True, blank=True)
    RestraintType = models.TextField(null=True, blank=True)
    SegmentCode = models.TextField(null=True, blank=True)
    SegmentDesc = models.TextField(null=True, blank=True)
    ShippingEligibility = models.TextField(null=True, blank=True)
    ShippingEligibilityTransport = models.TextField(null=True, blank=True)
    ShowConditionReportURL = models.TextField(null=True, blank=True)
    ShowDamageLinkMsg = models.TextField(null=True, blank=True)
    ShowDamageLinkMsgForTitleMax = models.TextField(null=True, blank=True)
    ShowLocationOnline = models.TextField(null=True, blank=True)
    ShowProvider = models.TextField(null=True, blank=True)
    SiteSaleIndicator = models.TextField(null=True, blank=True)
    Slot = models.TextField(null=True, blank=True)
    SpareTireInd = models.TextField(null=True, blank=True)
    Stall = models.TextField(null=True, blank=True)
    StorageLocationBranch = models.TextField(null=True, blank=True)
    StorageLocationBranchLink = models.TextField(null=True, blank=True)
    StorageLocationId = models.TextField(null=True, blank=True)
    StorageLocationLatitude = models.TextField(null=True, blank=True)
    StorageLocationLongitude = models.TextField(null=True, blank=True)
    Synonyms = models.TextField(null=True, blank=True)
    TBOInd = models.TextField(null=True, blank=True)
    TemplateType = models.TextField(null=True, blank=True)
    Tenant = models.TextField(null=True, blank=True)
    TimedAuctionIndicator = models.TextField(null=True, blank=True)
    TireFrontSize = models.TextField(null=True, blank=True)
    TireMake = models.TextField(null=True, blank=True)
    TireRearSize = models.TextField(null=True, blank=True)
    TowingServicesAvailable = models.TextField(null=True, blank=True)
    TrailerDamage = models.TextField(null=True, blank=True)
    TransmissionCode = models.TextField(null=True, blank=True)
    TransmissionDesc = models.TextField(null=True, blank=True)
    VehicleCondition = models.TextField(null=True, blank=True)
    VehicleGrade = models.TextField(null=True, blank=True)
    VersionId = models.TextField(null=True, blank=True)
    VIN = models.TextField(null=True, blank=True)
    VINMask = models.TextField(null=True, blank=True)
    VINStatus = models.TextField(null=True, blank=True)
    WheelsMissing = models.TextField(null=True, blank=True)
    WheelType = models.TextField(null=True, blank=True)
    WindowStickerInd = models.TextField(null=True, blank=True)
    Winterized = models.TextField(null=True, blank=True)
    YearMakeModelSeries = models.CharField(null=True, blank=True, max_length=300)
    buyNowAmount = models.IntegerField(null=True, blank=True)
    DisplLiters = models.CharField(null=True, blank=True, max_length=300)
    auctionStatusDescription = models.CharField(null=True, blank=True, max_length=300)
    createdDateTime = models.DateTimeField(null=True, blank=True)
    ModifiedDateTime = models.DateTimeField(null=True, blank=True)
    auctionDateTimecropped = models.DateTimeField(null=True, blank=True)
    AuctionDateTime = models.DateTimeField(null=True, blank=True, db_index=True)
    LastUpdated = models.DateTimeField(null=True, blank=True)
    ActualCashValue = models.CharField(null=True, blank=True, max_length=300)

    imageH1 = models.URLField(max_length=300, null=True, blank=True)
    imageH2 = models.URLField(max_length=300, null=True, blank=True)
    imageH3 = models.URLField(max_length=300, null=True, blank=True)
    imageH4 = models.URLField(max_length=300, null=True, blank=True)
    imageH5 = models.URLField(max_length=300, null=True, blank=True)
    imageH6 = models.URLField(max_length=300, null=True, blank=True)
    imageH7 = models.URLField(max_length=300, null=True, blank=True)
    imageH8 = models.URLField(max_length=300, null=True, blank=True)
    imageH9 = models.URLField(max_length=300, null=True, blank=True)
    imageH10 = models.URLField(max_length=300, null=True, blank=True)
    imageH11 = models.URLField(max_length=300, null=True, blank=True)
    imageH12 = models.URLField(max_length=300, null=True, blank=True)
    imageH13 = models.URLField(max_length=300, null=True, blank=True)
    imageH14 = models.URLField(max_length=300, null=True, blank=True)
    imageH15 = models.URLField(max_length=300, null=True, blank=True)
    imageH16 = models.URLField(max_length=300, null=True, blank=True)


    imageL1 = models.URLField(max_length=300, null=True, blank=True)
    imageL2 = models.URLField(max_length=300, null=True, blank=True)
    imageL3 = models.URLField(max_length=300, null=True, blank=True)
    imageL4 = models.URLField(max_length=300, null=True, blank=True)
    imageL5 = models.URLField(max_length=300, null=True, blank=True)
    imageL6 = models.URLField(max_length=300, null=True, blank=True)
    imageL7 = models.URLField(max_length=300, null=True, blank=True)
    imageL8 = models.URLField(max_length=300, null=True, blank=True)
    imageL9 = models.URLField(max_length=300, null=True, blank=True)
    imageL10 = models.URLField(max_length=300, null=True, blank=True)
    imageL11 = models.URLField(max_length=300, null=True, blank=True)
    imageL12 = models.URLField(max_length=300, null=True, blank=True)
    imageL13 = models.URLField(max_length=300, null=True, blank=True)
    imageL14 = models.URLField(max_length=300, null=True, blank=True)
    imageL15 = models.URLField(max_length=300, null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    # The auction date, wherever the provider happens to store it: Copart in
    # `ad`, IAAI in `AuctionDateTime`. The search API filters and sorts on it,
    # which a CASE expression can never do from an index. Generated by the
    # database so no write path (save, bulk_create, raw update) can leave it
    # stale. Matched case-sensitively because a generated column cannot call
    # upper() (no determinable collation) - ingest writes exactly these two
    # spellings.
    unified_auction_date = models.GeneratedField(
        expression=Case(
            When(auction="Copart", then=F("ad")),
            When(auction="Iaai", then=F("AuctionDateTime")),
            output_field=DateTimeField(),
        ),
        output_field=DateTimeField(null=True),
        db_persist=True,
    )

    # Curated by staff for the gated /selected/ showcase page. Defaults to
    # False so existing rows are untouched. Indexed because the showcase
    # query filters on it.
    is_featured = models.BooleanField(default=False, db_index=True)

    # Row-level history is intentionally disabled: migration 0103 dropped the
    # HistoricalCar table, and the scrapers rewrite millions of rows, so every
    # save would copy a full ~370-column row into the history table.
    # history = HistoricalRecords(excluded_fields=['vin','lot_number','seller','auction','auction_date','egn','clr','tmtp','lcy','ft','hk','mkn','modelGroup','buyerNumber','scn','sellerReserveMet','vehicleTypeCode','odometerUOM','odometerUOM','lotPlugAcv','la','rc','obc','orr','orr1','ord','ld','yn','cy','at','aan','ss','ts','stt','td','tgd','tgc','locCity','locState','dd','sdd','ltnte','ess','lcd','drv','vehTypDesc','soldToMember'])

    class Meta:
        indexes = [
            models.Index(fields=["auction", "ad"], name="car_auction_ad_idx"),
            models.Index(fields=["auction", "AuctionDateTime"], name="car_auction_date_idx"),
            # Serves both the "future auctions only" range filter and the
            # search ordering in one scan; `id` is the tie-breaker the API
            # sorts on.
            models.Index(
                fields=["unified_auction_date", "id"],
                name="car_unified_auction_idx",
            ),
            # Make -> model facet (Copart mkn/modelGroup, IAAI Make/Model):
            # lets the DISTINCT model list be read from the index instead of
            # fetching every row of a make from the 370-column heap.
            models.Index(fields=["mkn", "modelGroup"], name="car_mkn_modelgroup_idx"),
            models.Index(fields=["Make", "Model"], name="car_make_model_idx"),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["auction", "lot_number"], 
                name="unique_car_per_auction_and_lot"
            )
        ]
    def __str__(self):
        return f'{self.auction} [{self.vin} {self.lot_number} {self.slug}]'

# -----------------------


    objects = CarManager()


    TRACKED_HISTORY_FIELDS = (
        "bnp",
        "hb",
        "currentBid",
        "buyTodayBid",
        "decimalHighBidAmount",
        "buyNowAmount",
        "minimumBidAmount",
        "lotSold",
        "last_sale_price",
    )
    # TRACKED_HISTORY_FIELDS = (
    #     "bnp",
    #     "hb",
    #     "decimalHighBidAmount",
    #     "minimumBidAmount",
    # )

    def tracked_fields_changed(self):
        """Compare price-history fields with their pre-save values.

        CopartService supplies explicit originals. For ordinary model saves,
        read the persisted values for fields whose originals were not supplied.
        """
        sentinel = object()
        originals = {}
        missing = []

        for field in self.TRACKED_HISTORY_FIELDS:
            value = getattr(self, f"_original_{field}", sentinel)
            if value is sentinel:
                missing.append(field)
            else:
                originals[field] = value

        if missing:
            if not self.pk:
                return True

            persisted = (
                type(self).objects
                .filter(pk=self.pk)
                .values(*missing)
                .first()
            )
            if persisted is None:
                return True

            originals.update(persisted)

        return any(
            originals[field] != getattr(self, field)
            for field in self.TRACKED_HISTORY_FIELDS
        )

    def is_sub_lot(self):
        """Whether the vehicle requires the extra inland pickup fee.

        Copart uses ``slfg``.
        IAAI uses ``OffsiteSaleInd``.
        """
        if self.auction == "Copart":
            return bool(self.slfg)

        if self.auction == "Iaai":
            return str(self.OffsiteSaleInd).strip().lower() == "true"

        return False
    # @property
    # def is_sub_lot(self):
    #     """Car sits away from the main yard, so inland pickup costs extra.

    #     Copart calls it a sub-lot (``slfg``), IAAI an offsite sale
    #     (``LocationOffsiteSaleInd``, stored as the text "True"/"False").
    #     """

    #     if self.slfg:
    #         return True
    #     return str(self.LocationOffsiteSaleInd).strip().lower() == "true"



    def save(self, *args, fetch_data=True, iaai_data=None, **kwargs):
        if fetch_data:
            if not Car.objects.filter(lot_number=self.lot_number).exists():            
                if checkCarAuction(self.lot_number) == "Copart":
                    # Get Images first
                    try:
                        # print("Lot Not exists Getting images now")
                        copartImages = getCoparImages(self.lot_number)

                        try:
                            self.imageH1 = copartImages["data"]["imagesList"]["IMAGE"][0]["highResUrl"] 
                            # print(copartImages["data"]["imagesList"]["IMAGE"][0]["highResUrl"])
                            
                        except:
                            self.imageH1 = ""
                            # print("Error getting image 1")

                        try:
                            self.imageH2 = copartImages["data"]["imagesList"]["IMAGE"][1]["highResUrl"]
                            # print(copartImages["data"]["imagesList"]["IMAGE"][1]["highResUrl"])
                        except:
                            self.imageH2 = ""
                            # print("Error getting image 2")
                        try:
                            self.imageH3 = copartImages["data"]["imagesList"]["IMAGE"][2]["highResUrl"]
                        except:
                            self.imageH3 = ""

                        try:
                            self.imageH4 = copartImages["data"]["imagesList"]["IMAGE"][3]["highResUrl"] 
                        except:
                            self.imageH4 = ""

                        try:
                            self.imageH5 = copartImages["data"]["imagesList"]["IMAGE"][4]["highResUrl"]
                        except:
                            self.imageH5 = ""

                        try:
                            self.imageH6 = copartImages["data"]["imagesList"]["IMAGE"][5]["highResUrl"]
                        except:
                            self.imageH6 = ""

                        try:
                            self.imageH7 = copartImages["data"]["imagesList"]["IMAGE"][6]["highResUrl"]
                        except:
                            self.imageH7 = ""

                        try:
                            self.imageH8 = copartImages["data"]["imagesList"]["IMAGE"][7]["highResUrl"] 
                        except:
                            self.imageH8 = ""

                        try:
                            self.imageH9 = copartImages["data"]["imagesList"]["IMAGE"][8]["highResUrl"]
                        except:
                            self.imageH9 = ""

                        try:
                            self.imageH10 = copartImages["data"]["imagesList"]["IMAGE"][9]["highResUrl"] 
                        except:
                            self.imageH10 = ""
                        try:
                            self.imageH11 = copartImages["data"]["imagesList"]["IMAGE"][10]["highResUrl"] 
                        except:
                            self.imageH11 = ""
                        try:
                            self.imageH12 = copartImages["data"]["imagesList"]["IMAGE"][11]["highResUrl"] 
                        except:
                            self.imageH12 = ""
                        try:
                            self.imageH13 = copartImages["data"]["imagesList"]["IMAGE"][12]["highResUrl"] 
                        except:
                            self.imageH13 = ""
                        try:
                            self.imageH14 = copartImages["data"]["imagesList"]["IMAGE"][13]["highResUrl"] 
                        except:
                            self.imageH14 = ""
                        try:
                            self.imageH15 = copartImages["data"]["imagesList"]["IMAGE"][14]["highResUrl"] 
                        except:
                            self.imageH15 = ""
                        try:
                            self.imageH16 = copartImages["data"]["imagesList"]["IMAGE"][15]["highResUrl"] 
                        except:
                            self.imageH16 = ""


                            # # Full Images



                        try:
                            self.imageL1 = copartImages["data"]["imagesList"]["IMAGE"][0]["fullUrl"]    
                        except:
                            self.imageL1 = ""

                        try:
                            self.imageL2 = copartImages["data"]["imagesList"]["IMAGE"][1]["fullUrl"]  
                        except:
                            self.imageL2 = ""

                        try:
                            self.imageL3 = copartImages["data"]["imagesList"]["IMAGE"][2]["fullUrl"]    
                        except:
                            self.imageL3 = ""

                        try:
                            self.imageL4 = copartImages["data"]["imagesList"]["IMAGE"][3]["fullUrl"]    
                        except:
                            self.imageL4 = ""

                        try:
                            self.imageL5 = copartImages["data"]["imagesList"]["IMAGE"][4]["fullUrl"]    
                        except:
                            self.imageL5 = ""

                        try:
                            self.imageL6 = copartImages["data"]["imagesList"]["IMAGE"][5]["fullUrl"]    
                        except:
                            self.imageL6 = ""

                        try:
                            self.imageL7 = copartImages["data"]["imagesList"]["IMAGE"][6]["fullUrl"]   
                        except:
                            self.imageL7 = ""

                        try:
                            self.imageL8 = copartImages["data"]["imagesList"]["IMAGE"][7]["fullUrl"]
                        except:
                            self.imageL8 = ""

                        try:
                            self.imageL9 = copartImages["data"]["imagesList"]["IMAGE"][8]["fullUrl"]    
                        except:
                            self.imageL9 = ""

                        try:
                            self.imageL10 = copartImages["data"]["imagesList"]["IMAGE"][9]["fullUrl"]    
                        except:
                            self.imageL10 = ""

                        try:
                            self.imageL11 = copartImages["data"]["imagesList"]["IMAGE"][10]["fullUrl"]   
                        except:
                            self.imageL11 = ""

                        try:
                            self.imageL12 = copartImages["data"]["imagesList"]["IMAGE"][11]["fullUrl"]
                        except:
                            self.imageL12 = ""

                        try:
                            self.imageL13 = copartImages["data"]["imagesList"]["IMAGE"][12]["fullUrl"]
                        except:
                            self.imageL13 = ""

                        try:
                            self.imageL14 = copartImages["data"]["imagesList"]["IMAGE"][13]["fullUrl"]
                        except:
                            self.imageL14 = ""

                        try:
                            self.imageL15 = copartImages["data"]["imagesList"]["IMAGE"][14]["fullUrl"]
                        except:
                            self.imageL15 = ""

                    except:
                        copartImages = ''
                    # Get Images first
                    # print("AUction is Copart models 188")
                    alInfo = getCopartInfoNew(self.lot_number)
                    try:
                        self.buyTodayBid = alInfo["data"]["lotDetails"]["dynamicLotDetails"]["buyTodayBid"]
                    except:
                        self.buyTodayBid = ""
                    try:
                        self.buyerNumber = alInfo["data"]["lotDetails"]["dynamicLotDetails"]["buyerNumber"]
                    except:
                        self.buyerNumber = ""

                    try:
                        self.slug = alInfo["data"]["lotDetails"]["ldu"]
                    except:
                        self.slug = ""


                    try:
                        self.lcy = alInfo["data"]["lotDetails"]["lcy"]
                    except:
                        self.lcy = ""
                    try:
                        self.clr = alInfo["data"]["lotDetails"]["clr"]
                    except:
                        self.clr = ""

                    self.auction = "Copart"

                    try:
                        self.scn = alInfo["data"]["lotDetails"]["scn"]
                    except:
                        self.scn = ""

                    try:
                        self.stt = alInfo["data"]["lotDetails"]["stt"]
                    except:
                        self.stt = ""

                    
                    try:
                        bodyCopart = alInfo["data"]["lotDetails"]["bstl"]
                    except:
                        bodyCopart = ""
                    
                    try:
                        self.bstl = getbodyApi(self.vin, bodyCopart)
                    except:
                        self.bstl = ""

                    try:
                        self.slfg = bool(alInfo["data"]["lotDetails"]["slfg"])
                    except:
                        self.slfg = False

                    try:
                        self.lotSold = alInfo["data"]["lotDetails"]["lotSold"]
                    except:
                        self.lotSold = ""

                    try:
                        self.ts = alInfo["data"]["lotDetails"]["ts"]
                    except:
                        self.ts = ""

                    try:
                        self.locCity = alInfo["data"]["lotDetails"]["locCity"]
                    except:
                        self.locCity = ""

                    try:
                        self.td = alInfo["data"]["lotDetails"]["td"]
                    except:
                        self.td = ""

                    try:
                        self.lcd = alInfo["data"]["lotDetails"]["lcd"]
                    except:
                        self.lcd = ""
                    
                    try:
                        self.ltnte = alInfo["data"]["lotDetails"]["ltnte"]
                    except:
                        self.ltnte = ""

                    try:
                        self.cy = alInfo["data"]["lotDetails"]["cy"]
                    except:
                        self.cy = ""

                    try:
                        self.at = alInfo["data"]["lotDetails"]["at"]
                    except:
                        self.at = ""

                    try:
                        self.locState = alInfo["data"]["lotDetails"]["locState"]
                    except:
                        self.locState = ""


                    try:
                        self.ess = alInfo["data"]["lotDetails"]["ess"]
                    except:
                        self.ess = ""

                    try:
                        self.bnp = alInfo["data"]["lotDetails"]["bnp"]
                    except:
                        self.bnp = ""

                    try:
                        self.sdd = alInfo["data"]["lotDetails"]["sdd"]
                    except:
                        self.sdd = ""

                    try:
                        self.aan = alInfo["data"]["lotDetails"]["aan"]
                    except:
                        self.aan = ""

                    try:
                        self.bndc = alInfo["data"]["lotDetails"]["bndc"]
                    except:
                        self.bndc = ""

                    try:
                        self.tgd = alInfo["data"]["lotDetails"]["tgd"]
                    except:
                        self.tgd = ""
                    try:
                        self.tgc = alInfo["data"]["lotDetails"]["tgc"]
                    except:
                        self.tgc = ""
                    try:
                        self.soldToMember = int(alInfo["data"]["lotDetails"]["soldToMember"])
                    except:
                        self.soldToMember = 0

                    try:
                        self.ss = alInfo["data"]["lotDetails"]["ss"]
                    except:
                        self.ss = ""

                    try:
                        self.ord = alInfo["data"]["lotDetails"]["ord"]
                        # print(alInfo["data"]["lotDetails"]["ord"])
                    except:
                        self.ord = ""

                    try:
                        self.hb = alInfo["data"]["lotDetails"]["hb"]
                    except:
                        self.hb = 0

                    try:
                        self.lad = conEpochtoTime(int(alInfo["data"]["lotDetails"]["lad"])/1000)
                    except:
                        self.lad = ""
                    try:
                        self.rc = alInfo["data"]["lotDetails"]["rc"]
                    except:
                        self.rc = ""
                    try:
                        self.yn = alInfo["data"]["lotDetails"]["yn"]
                    except:
                        self.yn = ""
                    try:
                        self.obc = alInfo["data"]["lotDetails"]["obc"]
                    except:
                        self.obc = ""
                    try:
                        self.dd = alInfo["data"]["lotDetails"]["dd"]
                    except:
                        self.dd = ""


                    try:
                        self.saleStatus = alInfo["data"]["lotDetails"]["saleStatus"]
                    except:
                        self.saleStatus = ""

                    try:
                        self.odometerUOM = alInfo["data"]["lotDetails"]["odometerUOM"]
                    except:
                        self.odometerUOM = ""

                    try:
                        self.la = alInfo["data"]["lotDetails"]["la"]
                    except:
                        self.la = ""


                    try:
                        self.lotPlugAcv = alInfo["data"]["lotDetails"]["lotPlugAcv"]
                    except:
                        self.lotPlugAcv = ""


                    try:
                        self.Zip = alInfo["data"]["lotDetails"]["zip"]
                    except:
                        self.Zip = ""



                    try:
                        self.orr = alInfo["data"]["lotDetails"]["orr"]
                    except:
                        self.orr = ""


                    try:
                        self.ld = alInfo["data"]["lotDetails"]["ld"]
                    except:
                        self.ld = ""


                    try:
                        self.vehicleTypeCode = alInfo["data"]["lotDetails"]["vehicleTypeCode"]
                    except:
                        self.vehicleTypeCode = ""

                    try:
                        self.ad = conEpochtoTime(int(alInfo["data"]["lotDetails"]["ad"])/1000)
                    except:
                        self.ad = ""
                    try:
                        self.copartEpoch = str(int(alInfo["data"]["lotDetails"]["ad"])/1000)
                    except:
                        self.copartEpoch = ''
                    try:
                        self.egn = alInfo["data"]["lotDetails"]["egn"]
                    except:
                        self.egn = ""

                    try:
                        self.drv = alInfo["data"]["lotDetails"]["drv"]
                    except:
                        self.drv = ""

                    try:
                        self.vehTypDesc = alInfo["data"]["lotDetails"]["vehTypDesc"]
                    except:
                        self.vehTypDesc = ""

                    try:
                        self.currentBid = alInfo["data"]["lotDetails"]["currentBid"]
                    except:
                        self.currentBid = 0


                    try:
                        self.sellerReserveMet = alInfo["data"]["lotDetails"]["sellerReserveMet"]
                    except:
                        self.sellerReserveMet = ""




                    try:
                        self.tmtp = alInfo["data"]["lotDetails"]["tmtp"]
                    except:
                        self.tmtp = ""


                    try:
                        self.ft = alInfo["data"]["lotDetails"]["ft"]
                    except:
                        self.ft = ""


                    try:
                        self.hk = alInfo["data"]["lotDetails"]["hk"]
                    except:
                        self.hk = ""


                    try:
                        self.mkn = alInfo["data"]["lotDetails"]["mkn"]
                    except:
                        self.mkn = ""

                    try:
                        self.modelGroup = alInfo["data"]["lotDetails"]["Model Group"]
                    except:
                        self.modelGroup = ""

                elif checkCarAuction(self.lot_number) == "Iaai":
                    # print("Iaai auction model")
                    # from iaai_utils import getIaaiInfo  # lazy: scraper deps loaded only when save() actually scrapes
                    
                    from iaai_utils import getIaaiInfo

                    # A masked VIN is an authentication failure.
                    # Do not reset/retry with the same desktop-managed cookie.
                    json_data = getIaaiInfo(self.lot_number)




                    # Reject failed or malformed IAAI responses before changing fields.
                    # A genuine "Sold" response continues through the existing sold branch.
                    if json_data != "Sold":
                        if not isinstance(json_data, dict):
                            raise ValueError(
                                f"Invalid IAAI response for {self.lot_number}: "
                                f"{json_data!r}"
                            )
                        _inventory = json_data.get("inventoryView")
                        _attrs = (
                            _inventory.get("attributes")
                            if isinstance(_inventory, dict)
                            else None
                        )
                        if not isinstance(_attrs, dict):
                            raise ValueError(
                                f"IAAI response has no inventory attributes "
                                f"for {self.lot_number}"
                            )

                    if json_data != "Sold":
                        # print("Lot not sold and not script error Iaai models")
                        self.lotSold = False
                        try:
                            self.dd = json_data['inventoryView']['attributes']['PrimaryDamageDesc']
                        except:
                            self.dd = ""
                        try:
                            self.Id = json_data['inventoryView']['attributes']['Id']
                        except:
                            self.Id = ""
                        try:
                            self.SalvageId = json_data['inventoryView']['attributes']['SalvageId']
                        except:
                            self.SalvageId = ""
                        try:
                            self.StockNumber = json_data['inventoryView']['attributes']['StockNumber']
                        except:
                            self.StockNumber = ""
                        try:
                            self.Year = json_data['inventoryView']['attributes']['Year']
                        except:
                            self.Year = ""
                        try:
                            self.Make = json_data['inventoryView']['attributes']['Make']
                        except:
                            self.Make =""
                        try:
                            self.Model = json_data['inventoryView']['attributes']['Model']
                        except:
                            self.Model = ""
                        try:
                            self.Series = json_data['inventoryView']['attributes']['Series']
                        except:
                            self.Series = ""
                        try:
                            self.InventoryType = json_data['inventoryView']['attributes']['InventoryType']
                        except:
                            self.InventoryType = ""
                        try:
                            self.slug = json_data['inventoryView']['attributes']['YearMakeModelSeries'].replace(" ", "-").replace(".", "").replace("(", "").replace(")", "").replace("+", "").replace("/", "").replace("'", "")
                        except:
                            self.slug = ""
                        try:
                            self.InventorySubType = json_data['inventoryView']['attributes']['InventorySubType']
                        except:
                            self.InventorySubType = ""
                        self.buyNowAmount = iaai_buy_now_amount(json_data)
                        try:
                            self.InventoryCategory = json_data['inventoryView']['attributes']['InventoryCategory']
                        except:
                            self.InventoryCategory = ""
                        try:
                            self.InventoryStatus = json_data['inventoryView']['attributes']['InventoryStatus']
                        except:
                            self.InventoryStatus = ""
                        try:
                            self.Title = json_data['inventoryView']['attributes']['Title']
                        except:
                            self.Title = ""
                        try:
                            self.TitleBrand = json_data['inventoryView']['attributes']['TitleBrand']
                        except:
                            self.TitleBrand = ""
                        try:
                            self.TitleNotes = json_data['inventoryView']['attributes']['TitleNotes']
                        except:
                            self.TitleNotes = ""
                        try:
                            self.TitleCode = json_data['inventoryView']['attributes']['TitleCode']
                        except:
                            self.TitleCode = ""
                        try:
                            self.WhoCanBuy = json_data['inventoryView']['attributes']['WhoCanBuy']
                        except:
                            self.WhoCanBuy = ""
                        try:
                            self.PrimaryDamageCode = json_data['inventoryView']['attributes']['PrimaryDamageCode']
                        except:
                            self.PrimaryDamageCode = ""
                        try:
                            self.PrimaryDamageDesc = json_data['inventoryView']['attributes']['PrimaryDamageDesc']
                        except:
                            self.PrimaryDamageDesc = ""
                        if not self.PrimaryDamageDesc:
                            self.PrimaryDamageDesc = iaai_vehicle_info_value(json_data, 'PrimaryDamage')
                        _attrs = json_data['inventoryView'].get('attributes') or {}
                        for _field in IAAI_ATTRIBUTE_FIELDS:
                            try:
                                setattr(self, _field, _attrs.get(_field))
                            except Exception:
                                pass
                        try:
                            self.SecondaryDamageCode = json_data['inventoryView']['attributes']['SecondaryDamageCode']
                        except:
                            self.SecondaryDamageCode = ""
                        try:
                            self.SecondaryDamageDesc = json_data['inventoryView']['attributes']['SecondaryDamageDesc']
                        except:
                            self.SecondaryDamageDesc = ""
                        try:
                            self.LossTypeCode = json_data['inventoryView']['attributes']['LossTypeCode']
                        except:
                            self.LossTypeCode = ""
                        try:
                            self.LossTypeDesc = json_data['inventoryView']['attributes']['LossTypeDesc']
                        except:
                            self.LossTypeDesc = ""
                        try:
                            self.Keys = json_data['inventoryView']['attributes']['Keys']
                        except:
                            self.Keys = ""
                        try:
                            self.decimalHighBidAmount = json_data['auctionInformation']['prebidInformation']['decimalHighBidAmount']
                        except:
                            self.decimalHighBidAmount = 0
                        try:
                            self.startBid = json_data['auctionInformation']['prebidInformation']['startBid']
                        except:
                            self.startBid = None
                        try:
                            self.timedAuctionInd = bool(json_data['auctionInformation']['prebidInformation']['timedAuctionInd'])
                        except:
                            try:
                                self.timedAuctionInd = str(json_data['inventoryView']['attributes']['TimedAuctionIndicator']).strip().lower() == 'true'
                            except:
                                self.timedAuctionInd = False

                        self.timedAuctionCloseTime = parse_datetime(
                            json_data['auctionInformation']['prebidInformation']['timedAuctionCloseTimeCST'],
                            trim=7,
                        )
                        
                        try:
                            self.auctionStatusDescription = json_data['auctionInformation']['prebidInformation']['auctionStatusDescription']
                        except:
                            self.auctionStatusDescription = ""
                        try:
                            self.KeyFOB = json_data['inventoryView']['attributes']['KeyFOB']
                        except:
                            self.KeyFOB = ""
                        try:
                            self.StartsCode = json_data['inventoryView']['attributes']['StartsCode']
                        except:
                            self.StartsCode = ""
                        try:
                            self.StartsDesc = json_data['inventoryView']['attributes']['StartsDesc']
                        except:
                            self.StartsDesc = ""
                        try:
                            self.ODOValue = int(json_data['inventoryView']['attributes']['ODOValue'])
                        except:
                            self.ODOValue = 0
                        try:
                            self.ODOBrand = json_data['inventoryView']['attributes']['ODOBrand']
                        except:
                            self.ODOBrand = ""
                        try:
                            self.ODOUoM = json_data['inventoryView']['attributes']['ODOUoM']
                        except:
                            self.ODOUoM = ""
                        try:
                            self.AirbagState = json_data['inventoryView']['attributes']['AirbagState']
                        except:
                            self.AirbagState = ""
                        try:
                            self.RunAndDrive = json_data['inventoryView']['attributes']['RunAndDrive']
                        except:
                            self.RunAndDrive = ""
                        try:
                            self.Name = json_data['inventoryView']['attributes']['Name']
                        except:
                            self.Name = ""
                        try:
                            self.Address = json_data['inventoryView']['attributes']['Address']
                        except:
                            self.Address = ""
                        try:
                            self.City = json_data['inventoryView']['attributes']['City']
                        except:
                            self.City = ""
                        try:
                            self.State = json_data['inventoryView']['attributes']['State']
                        except:
                            self.State = ""
                        try:
                            self.Zip = json_data['inventoryView']['attributes']['Zip']
                        except:
                            self.Zip = ""
                        try:
                            self.Link360 = json_data['inventoryView']['attributes']['Link360']
                        except:
                            self.Link360 = ""
                        try:
                            self.ProviderName = json_data['inventoryView']['attributes']['ProviderName']
                        except:
                            self.ProviderName = ""
                        try:
                            self.ProviderGroup = json_data['inventoryView']['attributes']['ProviderGroup']
                        except:
                            self.ProviderGroup = ""
                        try:
                            self.minimumBidAmount = json_data['inventoryView']['attributes']['MinimumBidAmount']
                        except:
                            self.minimumBidAmount = ""
                        try:
                            self.ProviderType = json_data['inventoryView']['attributes']['ProviderType']
                        except:
                            self.ProviderType = ""
                        try:
                            self.Origin = json_data['inventoryView']['attributes']['Origin']
                        except:
                            self.Origin = ""
                        try:
                            self.bodyStyleName = json_data['inventoryView']['attributes']['BodyStyleName']
                        except:
                            self.bodyStyleName = ""
                        try:
                            self.Cylinders = json_data['inventoryView']['attributes']['Cylinders']
                        except:
                            self.Cylinders = ""
                        try:
                            self.CylindersDesc = json_data['inventoryView']['attributes']['CylindersDesc']
                        except:
                            self.CylindersDesc = ""
                        try:
                            self.DriveLineTypeDesc = json_data['inventoryView']['attributes']['DriveLineTypeDesc']
                        except:
                            self.DriveLineTypeDesc = ""
                        try:
                            self.DriveLineType = json_data['inventoryView']['attributes']['DriveLineType']
                        except:
                            self.DriveLineType = ""
                        try:
                            self.EngineSize = json_data['inventoryView']['attributes']['EngineSize']
                        except:
                            self.EngineSize = ""

                        _iaai_attrs = (
                            json_data.get("inventoryView", {}).get("attributes", {})
                            if isinstance(json_data, dict) else {}
                        )
                        if not isinstance(_iaai_attrs, dict):
                            _iaai_attrs = {}

                        _iaai_body_candidates = (
                            _iaai_attrs.get("BodyStyleName"),
                            _iaai_attrs.get("Segment"),
                            _iaai_attrs.get("VehicleClass"),
                        )

                        bodyIaai = next(
                            (
                                str(value).strip()
                                for value in _iaai_body_candidates
                                if normalize_body_style(value)
                            ),
                            "",
                        )

                        self.Segment = getbodyApi(
                            self.vin,
                            bodyIaai,
                            verify_pickup=False,
                        )
                        try:
                            self.ExteriorColor = json_data['inventoryView']['attributes']['ExteriorColor']
                        except:
                            self.ExteriorColor = ""
                        try:
                            self.FuelTypeCode = json_data['inventoryView']['attributes']['FuelTypeCode']
                        except:
                            self.FuelTypeCode = ""
                        try:
                            self.FuelTypeDesc = json_data['inventoryView']['attributes']['FuelTypeDesc']
                        except:
                            self.FuelTypeDesc = ""
                        try:
                            self.FuelTypeOriginalDesc = json_data['inventoryView']['attributes']['FuelTypeOriginalDesc']
                        except:
                            self.FuelTypeOriginalDesc = ""
                        try:
                            self.InteriorColor = json_data['inventoryView']['attributes']['InteriorColor']
                        except:
                            self.InteriorColor = ""
                        try:
                            self.VehicleClass = json_data['inventoryView']['attributes']['VehicleClass']
                        except:
                            self.VehicleClass = ""
                        try:
                            self.Transmission = json_data['inventoryView']['attributes']['Transmission']
                        except:
                            self.Transmission = ""
                        try:
                            self.CountryOfOrigin = json_data['inventoryView']['attributes']['CountryOfOrigin']
                        except:
                            self.CountryOfOrigin = ""
                        try:
                            self.BranchName = json_data['inventoryView']['attributes']['BranchName']
                        except:
                            self.BranchName = ""
                        try:
                            self.BranchState = json_data['inventoryView']['attributes']['BranchState']
                        except:
                            self.BranchState = ""
                        try:
                            self.Currency = json_data['inventoryView']['attributes']['Currency']
                        except:
                            self.Currency = ""
                        try:
                            self.TitleState = json_data['inventoryView']['attributes']['TitleState']
                        except:
                            self.TitleState = ""
                        try:
                            self.TitleStateName = json_data['inventoryView']['attributes']['TitleStateName']
                        except:
                            self.TitleStateName = ""
                        try:
                            self.EngineInformation = json_data['inventoryView']['attributes']['EngineInformation']
                        except:
                            self.EngineInformation = ""
                        try:
                            self.CatalyticConverter = json_data['inventoryView']['attributes']['CatalyticConverter']
                        except:
                            self.CatalyticConverter = ""
                        try:
                            self.EstRepairCost = json_data['inventoryView']['attributes']['EstRepairCost']
                        except:
                            self.EstRepairCost = ""
                        try:
                            self.YearMakeModelSeries = json_data['inventoryView']['attributes']['YearMakeModelSeries'].replace(" ", "-").replace(".", "")
                        except:
                            self.YearMakeModelSeries = ""
                        try:
                            self.DisplLiters = json_data['inventoryView']['attributes']['DisplLiters']
                        except:
                            self.DisplLiters = ""
                        try:
                            self.ActualCashValue = json_data['inventoryView']['saleInformation']['$values'][5]['value'].replace("$", "").replace("USD","")
                        except:
                            self.ActualCashValue = ""
                        self.TitleSaleDoc = iaai_vehicle_info_value(json_data, 'TitleSaleDoc')
                        self.startCode = iaai_vehicle_info_value(json_data, 'StartCode')

                        try:
                            self.CreatedDateTime = datetime.strptime(
                                json_data['inventoryView']['attributes']['CreatedDateTime'],
                                "%m/%d/%Y %I:%M:%S %p %z"
                            )
                        except Exception:
                            self.CreatedDateTime = None

                        try:
                            modified_dt = json_data['inventoryView']['attributes'].get('ModifiedDateTime')

                            if modified_dt:
                                try:
                                    self.ModifiedDateTime = datetime.strptime(
                                        modified_dt,
                                        "%m/%d/%Y %H:%M:%S %z"
                                    )
                                except ValueError:
                                    self.ModifiedDateTime = datetime.strptime(
                                        modified_dt,
                                        "%m/%d/%Y %I:%M:%S %p %z"
                                    )
                            else:
                                self.ModifiedDateTime = None
                        except Exception:
                            self.ModifiedDateTime = None

                        try:
                            auction_dt = json_data['inventoryView']['attributes'].get('AuctionDateTime')

                            if auction_dt:
                                try:
                                    self.AuctionDateTime = datetime.strptime(
                                        auction_dt,
                                        "%m/%d/%Y %H:%M:%S %z"
                                    )
                                except ValueError:
                                    self.AuctionDateTime = datetime.strptime(
                                        auction_dt,
                                        "%m/%d/%Y %I:%M:%S %p %z"
                                    )
                            else:
                                self.AuctionDateTime = None

                        except Exception:
                            self.AuctionDateTime = None

                        self.LastUpdated = parse_datetime(
                            json_data['inventoryView']['attributes']['LastUpdated']
                        )

                
                        try:
                            imageH1 = json_data['inventoryView']['imageDimensions']['keys']['$values'][0]['k']
                            self.imageH1 = f"https://vis.iaai.com/resizer?imageKeys={imageH1}&width=845&height=633"
                        except:
                            self.imageH1 = ""
                        try:
                            imageH2 = json_data['inventoryView']['imageDimensions']['keys']['$values'][1]['k']
                            self.imageH2 = f"https://vis.iaai.com/resizer?imageKeys={imageH2}&width=845&height=633"
                        except:
                            self.imageH2 = ""
                        try:
                            imageH3 = json_data['inventoryView']['imageDimensions']['keys']['$values'][2]['k']
                            self.imageH3 = f"https://vis.iaai.com/resizer?imageKeys={imageH3}&width=845&height=633"
                        except:
                            self.imageH3 = ""
                        try:
                            imageH4 = json_data['inventoryView']['imageDimensions']['keys']['$values'][3]['k']
                            self.imageH4 = f"https://vis.iaai.com/resizer?imageKeys={imageH4}&width=845&height=633"
                        except:
                            self.imageH4 = ""
                        try:
                            imageH5 = json_data['inventoryView']['imageDimensions']['keys']['$values'][4]['k']
                            self.imageH5 = f"https://vis.iaai.com/resizer?imageKeys={imageH5}&width=845&height=633"
                        except:
                            self.imageH5 = ""

                        try:
                            imageH6 = json_data['inventoryView']['imageDimensions']['keys']['$values'][5]['k']
                            self.imageH6 = f"https://vis.iaai.com/resizer?imageKeys={imageH6}&width=845&height=633"
                        except:
                            self.imageH6 = ""

                        try:
                            imageH7 = json_data['inventoryView']['imageDimensions']['keys']['$values'][6]['k']
                            self.imageH7 = f"https://vis.iaai.com/resizer?imageKeys={imageH7}&width=845&height=633"
                        except:
                            self.imageH7 = ""

                        try:
                            imageH8 = json_data['inventoryView']['imageDimensions']['keys']['$values'][7]['k']
                            self.imageH8 = f"https://vis.iaai.com/resizer?imageKeys={imageH8}&width=845&height=633"
                        except:
                            self.imageH8 = ""

                        try:
                            imageH9 = json_data['inventoryView']['imageDimensions']['keys']['$values'][8]['k']
                            self.imageH9 = f"https://vis.iaai.com/resizer?imageKeys={imageH9}&width=845&height=633"
                        except:
                            self.imageH9 = ""

                        try:
                            imageH10 = json_data['inventoryView']['imageDimensions']['keys']['$values'][9]['k']
                            self.imageH10 = f"https://vis.iaai.com/resizer?imageKeys={imageH10}&width=845&height=633"
                        except:
                            self.imageH10 = ""

                        try:
                            imageH11 = json_data['inventoryView']['imageDimensions']['keys']['$values'][10]['k']
                            self.imageH11 = f"https://vis.iaai.com/resizer?imageKeys={imageH11}&width=845&height=633"
                        except:
                            self.imageH11 = ""

                        try:
                            imageH12 = json_data['inventoryView']['imageDimensions']['keys']['$values'][11]['k']
                            self.imageH12 = f"https://vis.iaai.com/resizer?imageKeys={imageH12}&width=845&height=633"
                        except:
                            self.imageH12 = ""

                        try:
                            imageH13 = json_data['inventoryView']['imageDimensions']['keys']['$values'][12]['k']
                            self.imageH13 = f"https://vis.iaai.com/resizer?imageKeys={imageH13}&width=845&height=633"
                        except:
                            self.imageH13 = ""

                        try:
                            imageH14 = json_data['inventoryView']['imageDimensions']['keys']['$values'][13]['k']
                            self.imageH14 = f"https://vis.iaai.com/resizer?imageKeys={imageH14}&width=845&height=633"
                        except:
                            self.imageH14 = ""

                        try:
                            imageH15 = json_data['inventoryView']['imageDimensions']['keys']['$values'][14]['k']
                            self.imageH15 = f"https://vis.iaai.com/resizer?imageKeys={imageH15}&width=845&height=633"
                        except:
                            self.imageH15 = ""

                        try:
                            imageH16 = json_data['inventoryView']['imageDimensions']['keys']['$values'][15]['k']
                            self.imageH16 = f"https://vis.iaai.com/resizer?imageKeys={imageH16}&width=845&height=633"
                        except:
                            self.imageH16 = ""



                        self.auction = "Iaai"
                        try:
                            self.vin = json_data['inventoryView']['attributes']['VIN']
                        except:
                            self.vin = ""

                else:
                    # print("Error models 1043")
                    self.lot_number == "Unknown"

            elif Car.objects.filter(lot_number=self.lot_number).exists():
                # print("Lot exists Models 1041")
                if checkCarAuction(self.lot_number) == "Copart":


                    # Get Images first
                    try:
                        # print("Lot exists Getting images now")
                        copartImages = getCoparImages(self.lot_number)

                        try:
                            self.imageH1 = copartImages["data"]["imagesList"]["IMAGE"][0]["highResUrl"] 
                            # print(self.imageH1)
                            
                        except:
                            self.imageH1 = ""
                            # print("Error getting image 1")

                        try:
                            self.imageH2 = copartImages["data"]["imagesList"]["IMAGE"][1]["highResUrl"]
                            # print(self.imageH2)
                        except:
                            self.imageH2 = ""
                            # print("Error getting image 2")

                        try:
                            self.imageH3 = copartImages["data"]["imagesList"]["IMAGE"][2]["highResUrl"]
                        except:
                            self.imageH3 = ""

                        try:
                            self.imageH4 = copartImages["data"]["imagesList"]["IMAGE"][3]["highResUrl"] 
                        except:
                            self.imageH4 = ""

                        try:
                            self.imageH5 = copartImages["data"]["imagesList"]["IMAGE"][4]["highResUrl"]
                        except:
                            self.imageH5 = ""

                        try:
                            self.imageH6 = copartImages["data"]["imagesList"]["IMAGE"][5]["highResUrl"]
                        except:
                            self.imageH6 = ""

                        try:
                            self.imageH7 = copartImages["data"]["imagesList"]["IMAGE"][6]["highResUrl"]
                        except:
                            self.imageH7 = ""

                        try:
                            self.imageH8 = copartImages["data"]["imagesList"]["IMAGE"][7]["highResUrl"] 
                        except:
                            self.imageH8 = ""

                        try:
                            self.imageH9 = copartImages["data"]["imagesList"]["IMAGE"][8]["highResUrl"]
                        except:
                            self.imageH9 = ""

                        try:
                            self.imageH10 = copartImages["data"]["imagesList"]["IMAGE"][9]["highResUrl"] 
                        except:
                            self.imageH10 = ""
                        try:
                            self.imageH11 = copartImages["data"]["imagesList"]["IMAGE"][10]["highResUrl"] 
                        except:
                            self.imageH11 = ""
                        try:
                            self.imageH12 = copartImages["data"]["imagesList"]["IMAGE"][11]["highResUrl"] 
                        except:
                            self.imageH12 = ""
                        try:
                            self.imageH13 = copartImages["data"]["imagesList"]["IMAGE"][12]["highResUrl"] 
                        except:
                            self.imageH13 = ""
                        try:
                            self.imageH14 = copartImages["data"]["imagesList"]["IMAGE"][13]["highResUrl"] 
                        except:
                            self.imageH14 = ""
                        try:
                            self.imageH15 = copartImages["data"]["imagesList"]["IMAGE"][14]["highResUrl"] 
                        except:
                            self.imageH15 = ""
                        try:
                            self.imageH16 = copartImages["data"]["imagesList"]["IMAGE"][15]["highResUrl"] 
                        except:
                            self.imageH16 = ""


                            # # Full Images



                        try:
                            self.imageL1 = copartImages["data"]["imagesList"]["IMAGE"][0]["fullUrl"]    
                        except:
                            self.imageL1 = ""

                        try:
                            self.imageL2 = copartImages["data"]["imagesList"]["IMAGE"][1]["fullUrl"]  
                        except:
                            self.imageL2 = ""

                        try:
                            self.imageL3 = copartImages["data"]["imagesList"]["IMAGE"][2]["fullUrl"]    
                        except:
                            self.imageL3 = ""

                        try:
                            self.imageL4 = copartImages["data"]["imagesList"]["IMAGE"][3]["fullUrl"]    
                        except:
                            self.imageL4 = ""

                        try:
                            self.imageL5 = copartImages["data"]["imagesList"]["IMAGE"][4]["fullUrl"]    
                        except:
                            self.imageL5 = ""

                        try:
                            self.imageL6 = copartImages["data"]["imagesList"]["IMAGE"][5]["fullUrl"]    
                        except:
                            self.imageL6 = ""

                        try:
                            self.imageL7 = copartImages["data"]["imagesList"]["IMAGE"][6]["fullUrl"]   
                        except:
                            self.imageL7 = ""

                        try:
                            self.imageL8 = copartImages["data"]["imagesList"]["IMAGE"][7]["fullUrl"]
                        except:
                            self.imageL8 = ""

                        try:
                            self.imageL9 = copartImages["data"]["imagesList"]["IMAGE"][8]["fullUrl"]    
                        except:
                            self.imageL9 = ""

                        try:
                            self.imageL10 = copartImages["data"]["imagesList"]["IMAGE"][9]["fullUrl"]    
                        except:
                            self.imageL10 = ""

                        try:
                            self.imageL11 = copartImages["data"]["imagesList"]["IMAGE"][10]["fullUrl"]   
                        except:
                            self.imageL11 = ""

                        try:
                            self.imageL12 = copartImages["data"]["imagesList"]["IMAGE"][11]["fullUrl"]
                        except:
                            self.imageL12 = ""

                        try:
                            self.imageL13 = copartImages["data"]["imagesList"]["IMAGE"][12]["fullUrl"]
                        except:
                            self.imageL13 = ""

                        try:
                            self.imageL14 = copartImages["data"]["imagesList"]["IMAGE"][13]["fullUrl"]
                        except:
                            self.imageL14 = ""

                        try:
                            self.imageL15 = copartImages["data"]["imagesList"]["IMAGE"][14]["fullUrl"]
                        except:
                            self.imageL15 = ""

                    except:
                        pass
                    # Get Images first


                    try:
                        alInfo = updateAuctionInfo(self.lot_number, self.auction)
                    except: 
                        bodyCopart = getbodyApi(self.vin, None)
                    try:
                        bodyCopart = alInfo["data"]["lotDetails"]["bstl"]
                    except:
                        bodyCopart = ""
                    
                    try:
                        self.bstl = getbodyApi(self.vin, bodyCopart)
                    except:
                        self.bstl = ""

                    try:
                        self.slfg = bool(alInfo["data"]["lotDetails"]["slfg"])
                    except:
                        self.slfg = False

                    try:
                        self.tgd = alInfo["data"]["lotDetails"]["tgd"]
                    except:
                        self.tgd = ""
                    try:
                        self.td = alInfo["data"]["lotDetails"]["td"]
                    except:
                        self.td = ""
                    try:
                        self.tgc = alInfo["data"]["lotDetails"]["tgc"]
                    except:
                        self.tgc = ""

                    try:
                        self.soldToMember = int(alInfo["data"]["lotDetails"]["soldToMember"])
                    except:
                        self.soldToMember = 0


                    try:
                        self.buyTodayBid = alInfo["data"]["lotDetails"]["dynamicLotDetails"]["buyTodayBid"]
                    except:
                        pass
                        
                    try:
                        self.buyerNumber = alInfo["data"]["lotDetails"]["dynamicLotDetails"]["buyerNumber"]
                    except:
                        pass
                    
                    try:
                        self.lotSold = alInfo["data"]["lotDetails"]["lotSold"]
                    except:
                        pass

                    try:
                        self.bnp = alInfo["data"]["lotDetails"]["bnp"]
                    except:
                        pass

                    try:
                        self.hb = alInfo["data"]["lotDetails"]["hb"]
                    except:
                        self.hb = 0
                    try:
                        self.copartEpoch = int(alInfo["data"]["lotDetails"]["ad"])/1000
                    except:
                        pass
                    try:
                        self.ad = conEpochtoTime(int(alInfo["data"]["lotDetails"]["ad"])/1000)
                    except:
                        pass
            
                    try:
                        self.lad = conEpochtoTime(int(alInfo["data"]["lotDetails"]["lad"])/1000)
                    except:
                        pass
                    try:
                        self.lcd = alInfo["data"]["lotDetails"]["lcd"]
                    except:
                        pass

                elif checkCarAuction(self.lot_number) == "Iaai":
                    # from iaai_utils import getIaaiInfo  # lazy: scraper deps loaded only when save() actually scrapes
                    
                    
                    from iaai_utils import getIaaiInfo

                    if iaai_data is not None:
                        json_data = iaai_data
                    else:
                        # Read the desktop-managed cookie; never refresh it here.
                        json_data = getIaaiInfo(self.lot_number)

                    # Reject invalid pre-fetched data for missing-car imports.
                    # Never let a failed scrape create an incomplete new row.
                    if iaai_data is not None:
                        if not isinstance(json_data, dict):
                            raise ValueError(
                                f"Invalid IAAI response for {self.lot_number}: "
                                f"{json_data!r}"
                            )

                        _inventory = json_data.get("inventoryView")
                        _attrs = (
                            _inventory.get("attributes")
                            if isinstance(_inventory, dict)
                            else None
                        )

                        if not isinstance(_attrs, dict):
                            raise ValueError(
                                f"IAAI response has no inventory attributes "
                                f"for {self.lot_number}"
                            )

                        _vin = str(_attrs.get("VIN") or "").strip()
                        _stock = str(_attrs.get("StockNumber") or "").strip()

                        if not _vin or "*" in _vin or not _stock:
                            raise ValueError(
                                f"IAAI response has invalid VIN/StockNumber "
                                f"for {self.lot_number}"
                            )



                    # Reject failed or malformed IAAI responses before changing fields.
                    # A genuine "Sold" response continues through the existing sold branch.
                    if json_data != "Sold":
                        if not isinstance(json_data, dict):
                            raise ValueError(
                                f"Invalid IAAI response for {self.lot_number}: "
                                f"{json_data!r}"
                            )
                        _inventory = json_data.get("inventoryView")
                        _attrs = (
                            _inventory.get("attributes")
                            if isinstance(_inventory, dict)
                            else None
                        )
                        if not isinstance(_attrs, dict):
                            raise ValueError(
                                f"IAAI response has no inventory attributes "
                                f"for {self.lot_number}"
                            )
                        # VIN and StockNumber may be missing for boats
                        # and other valid IAAI items. Masked-VIN detection
                        # is handled by getIaaiInfo() and its retry handler.
                        _vin = str(_attrs.get("VIN") or "").strip()

                    if json_data != "Sold":
                        # print("Lot not sold and not script error Iaai models")
                        self.lotSold = False
                        try:
                            self.Id = json_data['inventoryView']['attributes']['Id']
                        except:
                            self.Id = ""
                        try:
                            self.SalvageId = json_data['inventoryView']['attributes']['SalvageId']
                        except:
                            self.SalvageId = ""
                        try:
                            self.StockNumber = json_data['inventoryView']['attributes']['StockNumber']
                        except:
                            self.StockNumber = ""
                        try:
                            self.Year = json_data['inventoryView']['attributes']['Year']
                        except:
                            self.Year = ""
                        try:
                            self.Make = json_data['inventoryView']['attributes']['Make']
                        except:
                            self.Make =""
                        self.buyNowAmount = iaai_buy_now_amount(json_data)
                        try:
                            self.Model = json_data['inventoryView']['attributes']['Model']
                        except:
                            self.Model = ""
                        try:
                            self.Series = json_data['inventoryView']['attributes']['Series']
                        except:
                            self.Series = ""
                        try:
                            self.InventoryType = json_data['inventoryView']['attributes']['InventoryType']
                        except:
                            self.InventoryType = ""
                        try:
                            self.slug = json_data['inventoryView']['attributes']['YearMakeModelSeries'].replace(" ", "-").replace(".", "").replace("(", "").replace(")", ""). replace("+", ""). replace("/", "")
                        except:
                            self.slug = ""
                        try:
                            self.InventorySubType = json_data['inventoryView']['attributes']['InventorySubType']
                        except:
                            self.InventorySubType = ""
                        self.buyNowAmount = iaai_buy_now_amount(json_data)
                        try:
                            self.InventoryCategory = json_data['inventoryView']['attributes']['InventoryCategory']
                        except:
                            self.InventoryCategory = ""
                        try:
                            self.InventoryStatus = json_data['inventoryView']['attributes']['InventoryStatus']
                        except:
                            self.InventoryStatus = ""
                        try:
                            self.Title = json_data['inventoryView']['attributes']['Title']
                        except:
                            self.Title = ""
                        try:
                            self.TitleBrand = json_data['inventoryView']['attributes']['TitleBrand']
                        except:
                            self.TitleBrand = ""
                        try:
                            self.TitleNotes = json_data['inventoryView']['attributes']['TitleNotes']
                        except:
                            self.TitleNotes = ""
                        try:
                            self.TitleCode = json_data['inventoryView']['attributes']['TitleCode']
                        except:
                            self.TitleCode = ""
                        try:
                            self.WhoCanBuy = json_data['inventoryView']['attributes']['WhoCanBuy']
                        except:
                            self.WhoCanBuy = ""
                        try:
                            self.PrimaryDamageCode = json_data['inventoryView']['attributes']['PrimaryDamageCode']
                        except:
                            self.PrimaryDamageCode = ""
                        try:
                            self.PrimaryDamageDesc = json_data['inventoryView']['attributes']['PrimaryDamageDesc']
                        except:
                            self.PrimaryDamageDesc = ""
                        if not self.PrimaryDamageDesc:
                            self.PrimaryDamageDesc = iaai_vehicle_info_value(json_data, 'PrimaryDamage')
                        _attrs = json_data['inventoryView'].get('attributes') or {}
                        for _field in IAAI_ATTRIBUTE_FIELDS:
                            try:
                                setattr(self, _field, _attrs.get(_field))
                            except Exception:
                                pass
                        try:
                            self.SecondaryDamageCode = json_data['inventoryView']['attributes']['SecondaryDamageCode']
                        except:
                            self.SecondaryDamageCode = ""
                        try:
                            self.SecondaryDamageDesc = json_data['inventoryView']['attributes']['SecondaryDamageDesc']
                        except:
                            self.SecondaryDamageDesc = ""
                        try:
                            self.LossTypeCode = json_data['inventoryView']['attributes']['LossTypeCode']
                        except:
                            self.LossTypeCode = ""
                        try:
                            self.LossTypeDesc = json_data['inventoryView']['attributes']['LossTypeDesc']
                        except:
                            self.LossTypeDesc = ""
                        try:
                            self.Keys = json_data['inventoryView']['attributes']['Keys']
                        except:
                            self.Keys = ""
                        try:
                            self.decimalHighBidAmount = json_data['auctionInformation']['prebidInformation']['decimalHighBidAmount']
                        except:
                            self.decimalHighBidAmount = 0
                        try:
                            self.startBid = json_data['auctionInformation']['prebidInformation']['startBid']
                        except:
                            self.startBid = None
                        try:
                            self.timedAuctionInd = bool(json_data['auctionInformation']['prebidInformation']['timedAuctionInd'])
                        except:
                            try:
                                self.timedAuctionInd = str(json_data['inventoryView']['attributes']['TimedAuctionIndicator']).strip().lower() == 'true'
                            except:
                                self.timedAuctionInd = False

                        try:
                            self.timedAuctionCloseTime = datetime.strptime(
                                json_data['auctionInformation']['prebidInformation']['timedAuctionCloseTimeCST'],
                                "%m/%d/%Y %I:%M:%S %p %z"
                            )
                        except Exception:
                            self.timedAuctionCloseTime = None
                            
                        try:
                            self.auctionStatusDescription = json_data['auctionInformation']['prebidInformation']['auctionStatusDescription']
                        except:
                            self.auctionStatusDescription = ""
                        try:
                            self.KeyFOB = json_data['inventoryView']['attributes']['KeyFOB']
                        except:
                            self.KeyFOB = ""
                        try:
                            self.StartsCode = json_data['inventoryView']['attributes']['StartsCode']
                        except:
                            self.StartsCode = ""
                        try:
                            self.StartsDesc = json_data['inventoryView']['attributes']['StartsDesc']
                        except:
                            self.StartsDesc = ""
                        try:
                            self.ODOValue = int(json_data['inventoryView']['attributes']['ODOValue'])
                        except:
                            self.ODOValue = 0
                        try:
                            self.ODOBrand = json_data['inventoryView']['attributes']['ODOBrand']
                        except:
                            self.ODOBrand = ""
                        try:
                            self.ODOUoM = json_data['inventoryView']['attributes']['ODOUoM']
                        except:
                            self.ODOUoM = ""
                        try:
                            self.AirbagState = json_data['inventoryView']['attributes']['AirbagState']
                        except:
                            self.AirbagState = ""
                        try:
                            self.RunAndDrive = json_data['inventoryView']['attributes']['RunAndDrive']
                        except:
                            self.RunAndDrive = ""
                        try:
                            self.Name = json_data['inventoryView']['attributes']['Name']
                        except:
                            self.Name = ""
                        try:
                            self.Address = json_data['inventoryView']['attributes']['Address']
                        except:
                            self.Address = ""
                        try:
                            self.City = json_data['inventoryView']['attributes']['City']
                        except:
                            self.City = ""
                        try:
                            self.State = json_data['inventoryView']['attributes']['State']
                        except:
                            self.State = ""
                        try:
                            self.Zip = json_data['inventoryView']['attributes']['Zip']
                        except:
                            self.Zip = ""
                        try:
                            self.Link360 = json_data['inventoryView']['attributes']['Link360']
                        except:
                            self.Link360 = ""
                        try:
                            self.ProviderName = json_data['inventoryView']['attributes']['ProviderName']
                        except:
                            self.ProviderName = ""
                        try:
                            self.ProviderGroup = json_data['inventoryView']['attributes']['ProviderGroup']
                        except:
                            self.ProviderGroup = ""
                        try:
                            self.minimumBidAmount = json_data['inventoryView']['attributes']['MinimumBidAmount']
                        except:
                            self.minimumBidAmount = ""
                        try:
                            self.ProviderType = json_data['inventoryView']['attributes']['ProviderType']
                        except:
                            self.ProviderType = ""
                        try:
                            self.Origin = json_data['inventoryView']['attributes']['Origin']
                        except:
                            self.Origin = ""
                        try:
                            self.bodyStyleName = json_data['inventoryView']['attributes']['BodyStyleName']
                        except:
                            self.bodyStyleName = ""
                        try:
                            self.Cylinders = json_data['inventoryView']['attributes']['Cylinders']
                        except:
                            self.Cylinders = ""
                        try:
                            self.CylindersDesc = json_data['inventoryView']['attributes']['CylindersDesc']
                        except:
                            self.CylindersDesc = ""
                        try:
                            self.DriveLineTypeDesc = json_data['inventoryView']['attributes']['DriveLineTypeDesc']
                        except:
                            self.DriveLineTypeDesc = ""
                        try:
                            self.DriveLineType = json_data['inventoryView']['attributes']['DriveLineType']
                        except:
                            self.DriveLineType = ""
                        try:
                            self.EngineSize = json_data['inventoryView']['attributes']['EngineSize']
                        except:
                            self.EngineSize = ""

                        _iaai_attrs = (
                            json_data.get("inventoryView", {}).get("attributes", {})
                            if isinstance(json_data, dict) else {}
                        )
                        if not isinstance(_iaai_attrs, dict):
                            _iaai_attrs = {}

                        _iaai_body_candidates = (
                            _iaai_attrs.get("BodyStyleName"),
                            _iaai_attrs.get("Segment"),
                            _iaai_attrs.get("VehicleClass"),
                        )

                        bodyIaai = next(
                            (
                                str(value).strip()
                                for value in _iaai_body_candidates
                                if normalize_body_style(value)
                            ),
                            "",
                        )

                        self.Segment = getbodyApi(
                            self.vin,
                            bodyIaai,
                            verify_pickup=False,
                        )
                        try:
                            self.ExteriorColor = json_data['inventoryView']['attributes']['ExteriorColor']
                        except:
                            self.ExteriorColor = ""
                        try:
                            self.FuelTypeCode = json_data['inventoryView']['attributes']['FuelTypeCode']
                        except:
                            self.FuelTypeCode = ""
                        try:
                            self.FuelTypeDesc = json_data['inventoryView']['attributes']['FuelTypeDesc']
                        except:
                            self.FuelTypeDesc = ""
                        try:
                            self.FuelTypeOriginalDesc = json_data['inventoryView']['attributes']['FuelTypeOriginalDesc']
                        except:
                            self.FuelTypeOriginalDesc = ""
                        try:
                            self.InteriorColor = json_data['inventoryView']['attributes']['InteriorColor']
                        except:
                            self.InteriorColor = ""
                        try:
                            self.VehicleClass = json_data['inventoryView']['attributes']['VehicleClass']
                        except:
                            self.VehicleClass = ""
                        try:
                            self.Transmission = json_data['inventoryView']['attributes']['Transmission']
                        except:
                            self.Transmission = ""
                        try:
                            self.CountryOfOrigin = json_data['inventoryView']['attributes']['CountryOfOrigin']
                        except:
                            self.CountryOfOrigin = ""
                        try:
                            self.BranchName = json_data['inventoryView']['attributes']['BranchName']
                        except:
                            self.BranchName = ""
                        try:
                            self.BranchState = json_data['inventoryView']['attributes']['BranchState']
                        except:
                            self.BranchState = ""
                        try:
                            self.Currency = json_data['inventoryView']['attributes']['Currency']
                        except:
                            self.Currency = ""
                        try:
                            self.TitleState = json_data['inventoryView']['attributes']['TitleState']
                        except:
                            self.TitleState = ""
                        try:
                            self.TitleStateName = json_data['inventoryView']['attributes']['TitleStateName']
                        except:
                            self.TitleStateName = ""
                        try:
                            self.EngineInformation = json_data['inventoryView']['attributes']['EngineInformation']
                        except:
                            self.EngineInformation = ""
                        try:
                            self.CatalyticConverter = json_data['inventoryView']['attributes']['CatalyticConverter']
                        except:
                            self.CatalyticConverter = ""
                        try:
                            self.EstRepairCost = json_data['inventoryView']['attributes']['EstRepairCost']
                        except:
                            self.EstRepairCost = ""
                        try:
                            self.YearMakeModelSeries = json_data['inventoryView']['attributes']['YearMakeModelSeries'].replace(" ", "-").replace(".", "")
                        except:
                            self.YearMakeModelSeries = ""
                        try:
                            self.DisplLiters = json_data['inventoryView']['attributes']['DisplLiters']
                        except:
                            self.DisplLiters = ""
                        try:
                            self.ActualCashValue = json_data['inventoryView']['saleInformation']['$values'][5]['value'].replace("$", "").replace("USD","")
                        except:
                            self.ActualCashValue = ""
                        self.TitleSaleDoc = iaai_vehicle_info_value(json_data, 'TitleSaleDoc')
                        self.startCode = iaai_vehicle_info_value(json_data, 'StartCode')


                        try:
                            self.CreatedDateTime = datetime.strptime(
                                json_data['inventoryView']['attributes']['CreatedDateTime'],
                                "%m/%d/%Y %I:%M:%S %p %z"
                            )
                        except Exception:
                            self.CreatedDateTime = None



                        try:
                            modified_dt = json_data['inventoryView']['attributes'].get('ModifiedDateTime')

                            if modified_dt:
                                try:
                                    self.ModifiedDateTime = datetime.strptime(
                                        modified_dt,
                                        "%m/%d/%Y %H:%M:%S %z"
                                    )
                                except ValueError:
                                    self.ModifiedDateTime = datetime.strptime(
                                        modified_dt,
                                        "%m/%d/%Y %I:%M:%S %p %z"
                                    )
                            else:
                                self.ModifiedDateTime = None
                        except Exception:
                            self.ModifiedDateTime = None
                            
                        try:
                            auction_dt = json_data['inventoryView']['attributes'].get('AuctionDateTime')

                            if auction_dt:
                                try:
                                    self.AuctionDateTime = datetime.strptime(
                                        auction_dt,
                                        "%m/%d/%Y %H:%M:%S %z"
                                    )
                                except ValueError:
                                    self.AuctionDateTime = datetime.strptime(
                                        auction_dt,
                                        "%m/%d/%Y %I:%M:%S %p %z"
                                    )
                            else:
                                self.AuctionDateTime = None

                        except Exception:
                            self.AuctionDateTime = None

                        self.LastUpdated = parse_datetime(
                            json_data['inventoryView']['attributes']['LastUpdated']
                        )


                        try:
                            imageH1 = json_data['inventoryView']['imageDimensions']['keys']['$values'][0]['k']
                            self.imageH1 = f"https://vis.iaai.com/resizer?imageKeys={imageH1}&width=845&height=633"
                        except:
                            self.imageH1 = ""
                        try:
                            imageH2 = json_data['inventoryView']['imageDimensions']['keys']['$values'][1]['k']
                            self.imageH2 = f"https://vis.iaai.com/resizer?imageKeys={imageH2}&width=845&height=633"
                        except:
                            self.imageH2 = ""
                        try:
                            imageH3 = json_data['inventoryView']['imageDimensions']['keys']['$values'][2]['k']
                            self.imageH3 = f"https://vis.iaai.com/resizer?imageKeys={imageH3}&width=845&height=633"
                        except:
                            self.imageH3 = ""
                        try:
                            imageH4 = json_data['inventoryView']['imageDimensions']['keys']['$values'][3]['k']
                            self.imageH4 = f"https://vis.iaai.com/resizer?imageKeys={imageH4}&width=845&height=633"
                        except:
                            self.imageH4 = ""
                        try:
                            imageH5 = json_data['inventoryView']['imageDimensions']['keys']['$values'][4]['k']
                            self.imageH5 = f"https://vis.iaai.com/resizer?imageKeys={imageH5}&width=845&height=633"
                        except:
                            self.imageH5 = ""

                        try:
                            imageH6 = json_data['inventoryView']['imageDimensions']['keys']['$values'][5]['k']
                            self.imageH6 = f"https://vis.iaai.com/resizer?imageKeys={imageH6}&width=845&height=633"
                        except:
                            self.imageH6 = ""

                        try:
                            imageH7 = json_data['inventoryView']['imageDimensions']['keys']['$values'][6]['k']
                            self.imageH7 = f"https://vis.iaai.com/resizer?imageKeys={imageH7}&width=845&height=633"
                        except:
                            self.imageH7 = ""

                        try:
                            imageH8 = json_data['inventoryView']['imageDimensions']['keys']['$values'][7]['k']
                            self.imageH8 = f"https://vis.iaai.com/resizer?imageKeys={imageH8}&width=845&height=633"
                        except:
                            self.imageH8 = ""

                        try:
                            imageH9 = json_data['inventoryView']['imageDimensions']['keys']['$values'][8]['k']
                            self.imageH9 = f"https://vis.iaai.com/resizer?imageKeys={imageH9}&width=845&height=633"
                        except:
                            self.imageH9 = ""

                        try:
                            imageH10 = json_data['inventoryView']['imageDimensions']['keys']['$values'][9]['k']
                            self.imageH10 = f"https://vis.iaai.com/resizer?imageKeys={imageH10}&width=845&height=633"
                        except:
                            self.imageH10 = ""

                        try:
                            imageH11 = json_data['inventoryView']['imageDimensions']['keys']['$values'][10]['k']
                            self.imageH11 = f"https://vis.iaai.com/resizer?imageKeys={imageH11}&width=845&height=633"
                        except:
                            self.imageH11 = ""

                        try:
                            imageH12 = json_data['inventoryView']['imageDimensions']['keys']['$values'][11]['k']
                            self.imageH12 = f"https://vis.iaai.com/resizer?imageKeys={imageH12}&width=845&height=633"
                        except:
                            self.imageH12 = ""

                        try:
                            imageH13 = json_data['inventoryView']['imageDimensions']['keys']['$values'][12]['k']
                            self.imageH13 = f"https://vis.iaai.com/resizer?imageKeys={imageH13}&width=845&height=633"
                        except:
                            self.imageH13 = ""

                        try:
                            imageH14 = json_data['inventoryView']['imageDimensions']['keys']['$values'][13]['k']
                            self.imageH14 = f"https://vis.iaai.com/resizer?imageKeys={imageH14}&width=845&height=633"
                        except:
                            self.imageH14 = ""

                        try:
                            imageH15 = json_data['inventoryView']['imageDimensions']['keys']['$values'][14]['k']
                            self.imageH15 = f"https://vis.iaai.com/resizer?imageKeys={imageH15}&width=845&height=633"
                        except:
                            self.imageH15 = ""

                        try:
                            imageH16 = json_data['inventoryView']['imageDimensions']['keys']['$values'][15]['k']
                            self.imageH16 = f"https://vis.iaai.com/resizer?imageKeys={imageH16}&width=845&height=633"
                        except:
                            self.imageH16 = ""


                        self.auction = "Iaai"
                        try:
                            self.vin = json_data['inventoryView']['attributes']['VIN']
                        except:
                            self.vin = ""

                    else:
                        print('Iaai lot Sold!!!!')
                        self.lotSold = True


            pass



        skip_history = (
            getattr(self, "skip_price_history", False)
            or (
                self.pk
                and not self.tracked_fields_changed()
            )
        )

        try:
            super().save(*args, **kwargs)
        finally:
            if hasattr(self, "skip_history_when_saving"):
                del self.skip_history_when_saving

        if not skip_history:
            from cars.price_history import record_from_car
            record_from_car(self)


    def get_absolute_url(self):
        # Return the URL for the car detail page
        return reverse('car_detail', args=[self.vin, self.slug])
# # 
# -----------------------

    # def save(self, *args, **kwargs):
    #     if self.lotSold:
    #         print("Lot sold 189")
    #     elif not Car.objects.filter(lot_number=self.lot_number).exists():            
    #         if checkCarAuction(self.lot_number) == "Copartt":
    #             pass
    #         elif checkCarAuction(self.lot_number) == "Iaai":
    #             print("models 194")
    #             json_data = updateAuctionInfo(self.lot_number, self.auction)
    #             if not json_data == "Script error":
    #                 try:
    #                     self.vin = json_data['inventoryView']['attributes']['VIN']
    #                 except:
    #                     pass
    #             else:
    #                 print("Error 202")
    #                 pass
    #         else:
    #             self.lot_number == "Unknown"

    #     elif Car.objects.filter(lot_number=self.lot_number).exists():
    #         print("Models 208")
    #         rowIaai = getIaaiInfo(self.lot_number)
    #         newVin = rowIaai['inventoryView']['attributes']['VIN']
    #         self.vin = newVin
    
    #         try:
    #             imageH1 = rowIaai['inventoryView']['imageDimensions']['keys']['$values'][0]['k']
    #             self.imageH1 = f"https://vis.iaai.com/resizer?imageKeys={imageH1}&width=845&height=633"
    #         except:
    #             self.imageH1 = ""
    #         try:
    #             imageH2 = rowIaai['inventoryView']['imageDimensions']['keys']['$values'][1]['k']
    #             self.imageH2 = f"https://vis.iaai.com/resizer?imageKeys={imageH2}&width=845&height=633"
    #         except:
    #             self.imageH2 = ""
    #         try:
    #             imageH3 = rowIaai['inventoryView']['imageDimensions']['keys']['$values'][2]['k']
    #             self.imageH3 = f"https://vis.iaai.com/resizer?imageKeys={imageH3}&width=845&height=633"
    #         except:
    #             self.imageH3 = ""
    #         try:
    #             imageH4 = rowIaai['inventoryView']['imageDimensions']['keys']['$values'][3]['k']
    #             self.imageH4 = f"https://vis.iaai.com/resizer?imageKeys={imageH4}&width=845&height=633"
    #         except:
    #             self.imageH4 = ""
    #         try:
    #             imageH5 = rowIaai['inventoryView']['imageDimensions']['keys']['$values'][4]['k']
    #             self.imageH5 = f"https://vis.iaai.com/resizer?imageKeys={imageH5}&width=845&height=633"
    #         except:
    #             self.imageH5 = ""

    #         try:
    #             imageH6 = rowIaai['inventoryView']['imageDimensions']['keys']['$values'][5]['k']
    #             self.imageH6 = f"https://vis.iaai.com/resizer?imageKeys={imageH6}&width=845&height=633"
    #         except:
    #             self.imageH6 = ""

    #         try:
    #             imageH7 = rowIaai['inventoryView']['imageDimensions']['keys']['$values'][6]['k']
    #             self.imageH7 = f"https://vis.iaai.com/resizer?imageKeys={imageH7}&width=845&height=633"
    #         except:
    #             self.imageH7 = ""

    #         try:
    #             imageH8 = rowIaai['inventoryView']['imageDimensions']['keys']['$values'][7]['k']
    #             self.imageH8 = f"https://vis.iaai.com/resizer?imageKeys={imageH8}&width=845&height=633"
    #         except:
    #             self.imageH8 = ""

    #         try:
    #             imageH9 = rowIaai['inventoryView']['imageDimensions']['keys']['$values'][8]['k']
    #             self.imageH9 = f"https://vis.iaai.com/resizer?imageKeys={imageH9}&width=845&height=633"
    #         except:
    #             self.imageH9 = ""

    #         try:
    #             imageH10 = rowIaai['inventoryView']['imageDimensions']['keys']['$values'][9]['k']
    #             self.imageH10 = f"https://vis.iaai.com/resizer?imageKeys={imageH10}&width=845&height=633"
    #         except:
    #             self.imageH10 = ""

    #         try:
    #             imageH11 = rowIaai['inventoryView']['imageDimensions']['keys']['$values'][10]['k']
    #             self.imageH11 = f"https://vis.iaai.com/resizer?imageKeys={imageH11}&width=845&height=633"
    #         except:
    #             self.imageH11 = ""

    #         try:
    #             imageH12 = rowIaai['inventoryView']['imageDimensions']['keys']['$values'][11]['k']
    #             self.imageH12 = f"https://vis.iaai.com/resizer?imageKeys={imageH12}&width=845&height=633"
    #         except:
    #             self.imageH12 = ""

    #         try:
    #             imageH13 = rowIaai['inventoryView']['imageDimensions']['keys']['$values'][12]['k']
    #             self.imageH13 = f"https://vis.iaai.com/resizer?imageKeys={imageH13}&width=845&height=633"
    #         except:
    #             self.imageH13 = ""

    #         try:
    #             imageH14 = rowIaai['inventoryView']['imageDimensions']['keys']['$values'][13]['k']
    #             self.imageH14 = f"https://vis.iaai.com/resizer?imageKeys={imageH14}&width=845&height=633"
    #         except:
    #             self.imageH14 = ""

    #         try:
    #             imageH15 = rowIaai['inventoryView']['imageDimensions']['keys']['$values'][14]['k']
    #             self.imageH15 = f"https://vis.iaai.com/resizer?imageKeys={imageH15}&width=845&height=633"
    #         except:
    #             self.imageH15 = ""

    #         try:
    #             imageH16 = rowIaai['inventoryView']['imageDimensions']['keys']['$values'][15]['k']
    #             self.imageH16 = f"https://vis.iaai.com/resizer?imageKeys={imageH16}&width=845&height=633"
    #         except:
    #             self.imageH16 = ""


    #         # print(rowIaai)
    #     super().save(*args, **kwargs)

class BuyerInfo(models.Model):
    car = models.ForeignKey(Car, on_delete=models.CASCADE)
    buyerName = models.CharField(null=True, blank=True, max_length=250)
    buyerAmount = models.FloatField(null=True, blank=True)

    def __str__(self):
        return f' {self.car}  {self.buyerName}  [{self.buyerAmount}$]'




class CarView(models.Model):
    """Append-only log of car-detail page views, used to compute Popular Now
    rankings. Pruned nightly via cron (rows older than 30 days).
    """
    car = models.ForeignKey(
        Car,
        on_delete=models.CASCADE,
        related_name="view_logs",
        db_index=True,
    )
    viewed_at = models.DateTimeField(auto_now_add=True, db_index=True)
    session_key = models.CharField(max_length=64, null=True, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=512, null=True, blank=True)
    is_bot = models.BooleanField(default=False, db_index=True)
    country_code = models.CharField(max_length=2, null=True, blank=True, db_index=True)
    # Full Referer header, plus its hostname on its own so "where did this
    # traffic come from" can be aggregated without parsing URLs in Python.
    referrer = models.CharField(max_length=512, null=True, blank=True)
    referrer_host = models.CharField(max_length=255, null=True, blank=True, db_index=True)

    class Meta:
        indexes = [
            models.Index(fields=["car", "viewed_at"], name="carview_car_time_idx"),
            models.Index(fields=["viewed_at"],        name="carview_time_idx"),
        ]
        verbose_name = "Car view"
        verbose_name_plural = "Car views"

    def __str__(self):
        return f"view car_id={self.car_id} at {self.viewed_at}"


class SelectedCarsOTP(models.Model):
    """One row per calendar day (UTC) holding the gate code for the public
    /selected/ showcase page. Auto-generated on first access of the day;
    staff can override at /root/selected/ by issuing a new code.
    """
    code = models.CharField(max_length=12, db_index=True)
    valid_date = models.DateField(unique=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True, blank=True,
        related_name="+",
    )

    class Meta:
        ordering = ("-valid_date",)
        verbose_name = "Selected cars OTP"
        verbose_name_plural = "Selected cars OTPs"

    def __str__(self):
        return f"OTP {self.valid_date} = {self.code}"


class SelectedCarsAccess(models.Model):
    """Audit log for every OTP attempt against /selected/. Used by staff at
    /root/selected/ to spot abuse and confirm legitimate access.
    """
    attempted_at = models.DateTimeField(auto_now_add=True, db_index=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True, db_index=True)
    user_agent = models.CharField(max_length=512, null=True, blank=True)
    code_tried = models.CharField(max_length=12, blank=True)
    success = models.BooleanField(default=False, db_index=True)

    class Meta:
        ordering = ("-attempted_at",)
        indexes = [
            models.Index(fields=["ip_address", "attempted_at"],
                         name="selected_ip_time_idx"),
        ]
        verbose_name = "Selected cars access attempt"
        verbose_name_plural = "Selected cars access attempts"

    def __str__(self):
        outcome = "ok" if self.success else "fail"
        return f"[{outcome}] {self.ip_address} @ {self.attempted_at}"


class CarPriceSnapshot(models.Model):
    """One observation of a lot's bid and buy-now price.

    Appended by the scrapers and the on-demand Copart refresh whenever an
    observed price changes, so the detail page can show when the lot was at a
    given price. Deliberately narrow: full row history was dropped because the
    Car table is ~370 columns wide and gets rewritten in full on every crawl.
    """

    SOURCE_SCRAPER = "scraper"
    SOURCE_LIVE = "live"

    car = models.ForeignKey(
        Car, on_delete=models.CASCADE, related_name="price_snapshots"
    )
    recorded_at = models.DateTimeField(auto_now_add=True, db_index=True)
    current_bid = models.DecimalField(
        max_digits=12, decimal_places=2, null=True, blank=True
    )
    buy_now = models.DecimalField(
        max_digits=12, decimal_places=2, null=True, blank=True
    )
    # Copart's ahb: last completed sale price, not the current bid.
    last_sale_price = models.DecimalField(
        max_digits=12, decimal_places=2, null=True, blank=True
    )
    sold = models.BooleanField(default=False)
    source = models.CharField(max_length=16, default=SOURCE_SCRAPER)

    class Meta:
        ordering = ("-recorded_at",)
        indexes = [
            models.Index(fields=["car", "-recorded_at"],
                         name="carprice_car_time_idx"),
        ]
        verbose_name = "Car price snapshot"
        verbose_name_plural = "Car price snapshots"

    def __str__(self):
        return f"{self.car_id} @ {self.recorded_at}: bid={self.current_bid} bnp={self.buy_now}"


class CopartImageRepairFailure(models.Model):
    """Retry/backoff state for Copart lots missing their primary images."""

    car = models.OneToOneField(
        Car,
        on_delete=models.CASCADE,
        related_name="copart_image_repair_failure",
    )
    attempts = models.PositiveIntegerField(default=0)
    next_retry_at = models.DateTimeField(db_index=True)
    last_attempt_at = models.DateTimeField(null=True, blank=True)
    last_error = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Copart image repair retry"
        verbose_name_plural = "Copart image repair retries"

    def __str__(self):
        return f"Copart image repair: car={self.car_id}, attempts={self.attempts}"


class BidCalculatorEvent(models.Model):
    """An anonymized, meaningful calculator state from a vehicle detail page."""

    EVENT_STATE = "state"

    car = models.ForeignKey(
        Car, on_delete=models.CASCADE, related_name="bid_calculator_events"
    )
    occurred_at = models.DateTimeField(auto_now_add=True, db_index=True)
    session_key = models.CharField(max_length=64, null=True, blank=True, db_index=True)
    is_bot = models.BooleanField(default=False, db_index=True)
    event_type = models.CharField(max_length=16, default=EVENT_STATE)
    bid_amount = models.DecimalField(max_digits=12, decimal_places=2)
    total_usd = models.DecimalField(max_digits=12, decimal_places=2)
    exchange_rate = models.DecimalField(
        max_digits=12, decimal_places=4, null=True, blank=True
    )
    body_style = models.CharField(max_length=64, blank=True)
    office_fee_included = models.BooleanField(default=False)
    auction = models.CharField(max_length=16, blank=True, db_index=True)

    class Meta:
        ordering = ("-occurred_at",)
        indexes = [
            models.Index(fields=["car", "-occurred_at"], name="bidcalc_car_time_idx"),
            models.Index(fields=["auction", "-occurred_at"], name="bidcalc_auction_time_idx"),
        ]
        verbose_name = "Bid calculator event"
        verbose_name_plural = "Bid calculator events"

    def __str__(self):
        return f"{self.car_id} @ {self.occurred_at}: bid={self.bid_amount}"
