from django.shortcuts import render, redirect
from .models import Car, BuyerInfo
import json, time
from django.http.response import JsonResponse
from django.utils import timezone as timeZon
from datetime import datetime, timezone
from django.db.models import Q, F
from django.shortcuts import get_object_or_404
from django.views.generic import ListView
from .utils import updateAuctionInfo, getIaaiInfo
from django.core.paginator import Paginator
from django_serverside_datatable.views import ServerSideDatatableView
from django.utils.translation import gettext as _
from rest_framework import generics
from .serializers import CarSerializer
from django.utils.timezone import now
from django.views.generic import TemplateView
from django.shortcuts import render
# import os
# from carshisto import settings
# from django.http import HttpResponse
# from django.views.decorators.csrf import csrf_exempt



class FrontendAppView(TemplateView):
    template_name = "index.html"

    def get(self, request, *args, **kwargs):
        print("FrontendAppView triggered on path:", request.path)
        return render(request, self.template_name)

def is_valid_queryparam(param):
    return param != '' and param is not None

def filter(request):
    now = datetime.today()
    qs = Car.objects.filter(Q(auction='Copart',ad__gte=now)|Q(auction='Iaai',AuctionDateTime__gte=now))
    title_contains_query = request.GET.get('title_contains')
    id_exact_query = request.GET.get('id_exact')
    vin_exact_query = request.GET.get('vin_exact')
    title_or_author_query = request.GET.get('title_or_author')
    odo_min = request.GET.get('odo_min')
    odo_max = request.GET.get('odo_max')
    bnp_min = request.GET.get('bnp_min')
    bnp_max = request.GET.get('bnp_max')
    year_min = request.GET.get('year_min')
    date_max = request.GET.get('date_max')
    make = request.GET.get('make')
    reviewed = request.GET.get('reviewed')
    not_reviewed = request.GET.get('notReviewed')
    # queryset = Car.objects.filter(Q(lot_number__icontains=q) | Q(mkn__icontains=q) | Q(Make__icontains=q) | Q(ld__icontains=q) | Q(Model__icontains=q) | Q(auction__icontains=q)| Q(yn__icontains=q)).order_by('-updated_at')
    if is_valid_queryparam(title_contains_query):
        qs = qs.filter(ld__icontains=title_contains_query)

    elif is_valid_queryparam(id_exact_query):
        qs = qs.filter(id=id_exact_query)
    elif is_valid_queryparam(vin_exact_query):
        qs = qs.filter(vin=vin_exact_query)

    # elif is_valid_queryparam(title_or_author_query):
    #     qs = qs.filter(Q(ld__icontains=title_or_author_query)
    #                    | Q(author__name__icontains=title_or_author_query)
    #                    ).distinct()

    if is_valid_queryparam(odo_min):
        qs = qs.filter(orr__gte=odo_min)

    if is_valid_queryparam(odo_max):
        qs = qs.filter(orr__lt=odo_max)

    if is_valid_queryparam(year_min):
        qs = qs.filter(yn__gte=year_min)

    if is_valid_queryparam(date_max):
        qs = qs.filter(publish_date__lt=date_max)

    if is_valid_queryparam(make) and make != 'Choose...':
        qs = qs.filter(mkn=make)

    if reviewed == 'on':
        qs = qs.filter(reviewed=True)

    elif not_reviewed == 'on':
        qs = qs.filter(reviewed=False)

    return qs

def advancedCarFilter(request):
    qs = filter(request)
    paginator = Paginator(qs, 20)
    page = request.GET.get('page')
    page_obj = paginator.get_page(page)
    context = {
        'queryset': qs,
        'categories': Car.objects.all(),
        'page_obj': page_obj
    }
    return render(request, "advance_search.html", context)



class CarListAPIView(generics.ListAPIView):
    serializer_class = CarSerializer

    def get_queryset(self):
        queryset = Car.objects.all()
        params = self.request.query_params

        # --- Auction filter ---
        auction_param = params.get('auction')
        if auction_param:
            auctions = [a.strip() for a in auction_param.split(',')]
        else:
            auctions = ['Copart', 'Iaai']

        q_total = Q()
        for auction in auctions:
            q_auction = Q(auction__iexact=auction)

            # --- Hide Sold ---
            hide_sold = params.get('hide_sold')
            if hide_sold and hide_sold.lower() == 'true':
                q_auction &= Q(lotSold=False)

            # --- Make ---
            mkn = params.get('mkn')
            if mkn:
                if auction.lower() == 'iaai':
                    q_auction &= Q(Make__iexact=mkn)
                else:
                    q_auction &= Q(mkn__iexact=mkn)

            # --- Model ---
            model = params.get('modelGroup')
            if model:
                if auction.lower() == 'iaai':
                    q_auction &= Q(Model__icontains=model)
                else:
                    q_auction &= Q(ld__icontains=model)

            # --- Year ---
            year_min = params.get('year_min')
            year_max = params.get('year_max')
            if year_min or year_max:
                if auction.lower() == 'iaai':
                    if year_min:
                        q_auction &= Q(Year__gte=int(year_min))
                    if year_max:
                        q_auction &= Q(Year__lte=int(year_max))
                else:  # Copart
                    if year_min:
                        q_auction &= Q(lcy__gte=int(year_min))
                    if year_max:
                        q_auction &= Q(lcy__lte=int(year_max))

            # --- Location ---
            yn = params.get('yn')
            if yn:
                if auction.lower() == 'iaai':
                    q_auction &= Q(BranchName__iexact=yn)
                else:
                    q_auction &= Q(yn__iexact=yn)

            # --- Drivetrain ---
            drive = params.get('drive')
            if drive:
                if auction.lower() == 'iaai':
                    iaai_map = {
                        'FWD': 'FWD',
                        'RWD': 'RWD',
                        'AWD': ['AWD', '4x4', '4x2', '2x4']
                    }
                    val = iaai_map.get(drive)
                    if isinstance(val, list):
                        q_auction &= Q(DriveLineTypeDesc__in=val)
                    else:
                        q_auction &= Q(DriveLineTypeDesc__iexact=val)
                else:  # Copart
                    copart_map = {
                        'FWD': 'Front-wheel Drive',
                        'RWD': 'Rear-wheel drive',
                        'AWD': ['All wheel drive', '4x4 w/Front Whl Drv', '4x4 w/Rear Wheel Drv']
                    }
                    val = copart_map.get(drive)
                    if isinstance(val, list):
                        q_auction &= Q(drv__in=val)
                    else:
                        q_auction &= Q(drv__iexact=val)

            # --- Has Key filter ---
            # Support per-auction params: has_key_copart, has_key_iaai.
            # Fallback to generic has_key if per-auction not provided.
            # If both Copart and Iaai are selected we'll apply a combined
            # key filter after building q_total (so it filters across both fields
            # regardless of the auction on each row).
            raw_copart = params.get('has_key_copart')
            raw_iaai = params.get('has_key_iaai')
            raw_generic = params.get('has_key')

            # We'll defer applying the key filter here when both auctions are requested.
            # Determine which raw value applies for this auction (used only when not both-selected)
            if auction.lower() == 'copart':
                raw_val = raw_copart if raw_copart is not None else raw_generic
            elif auction.lower() == 'iaai':
                raw_val = raw_iaai if raw_iaai is not None else raw_generic
            else:
                raw_val = raw_generic

            # Determine if both auctions are requested (case-insensitive)
            auctions_lower = [a.lower() for a in auctions]
            both_selected = ('copart' in auctions_lower) and ('iaai' in auctions_lower)

            if not both_selected:
                if raw_val is not None and raw_val != '':
                    v = raw_val.strip().lower()
                    # treat yes/true/y/1 as positive, no/false/n/0 as negative
                    if v in ('true', 'yes', 'y', '1'):
                        if auction.lower() == 'iaai':
                            # IAAI KeyFOB expects TRUE/FALSE
                            q_auction &= Q(KeyFOB__iexact='TRUE')
                        else:
                            # Copart hk expects YES/NO
                            q_auction &= Q(hk__iexact='YES')
                    elif v in ('false', 'no', 'n', '0'):
                        if auction.lower() == 'iaai':
                            q_auction &= Q(KeyFOB__iexact='FALSE')
                        else:
                            # Copart may use 'NO' or 'EXM' to indicate key not available
                            q_auction &= (Q(hk__iexact='NO') | Q(hk__iexact='EXM'))

            # --- Buy Now / Minimum Bid ---
            bnp_min = params.get('bnp_min')
            bnp_max = params.get('bnp_max')
            if bnp_min:
                bnp_min = int(bnp_min)
                if auction.lower() == 'iaai':
                    q_auction &= Q(minimumBidAmount__gte=bnp_min)
                else:
                    q_auction &= Q(bnp__gte=bnp_min)
            if bnp_max:
                bnp_max = int(bnp_max)
                if auction.lower() == 'iaai':
                    q_auction &= Q(minimumBidAmount__lte=bnp_max)
                else:
                    q_auction &= Q(bnp__lte=bnp_max)

            # --- Lot Number ---
            lot_number = params.get('lot_number')
            if lot_number:
                if auction.lower() == 'iaai':
                    q_auction &= Q(StockNumber__icontains=lot_number)
                else:  # Copart
                    q_auction &= Q(lot_number__icontains=lot_number)

            q_total |= q_auction  # combine auctions

        queryset = queryset.filter(q_total)

        # If both Copart and Iaai were selected, and any has_key param was provided,
        # apply a combined key filter across both fields regardless of auction.
        auctions_lower = [a.lower() for a in auctions]
        if ('copart' in auctions_lower) and ('iaai' in auctions_lower):
            # Use per-auction params if provided, otherwise generic has_key
            copart_val = params.get('has_key_copart') if params.get('has_key_copart') is not None else params.get('has_key')
            iaai_val = params.get('has_key_iaai') if params.get('has_key_iaai') is not None else params.get('has_key')

            key_q = Q()
            provided = False

            if copart_val is not None and copart_val != '':
                v = copart_val.strip().lower()
                if v in ('true', 'yes', 'y', '1'):
                    key_q |= Q(hk__iexact='YES')
                    provided = True
                elif v in ('false', 'no', 'n', '0'):
                    # Treat EXM as 'no key available' for Copart
                    key_q |= (Q(hk__iexact='NO') | Q(hk__iexact='EXM'))
                    provided = True

            if iaai_val is not None and iaai_val != '':
                v = iaai_val.strip().lower()
                if v in ('true', 'yes', 'y', '1'):
                    key_q |= Q(KeyFOB__iexact='TRUE')
                    provided = True
                elif v in ('false', 'no', 'n', '0'):
                    key_q |= Q(KeyFOB__iexact='FALSE')
                    provided = True

            if provided:
                queryset = queryset.filter(key_q)

        # --- Sorting ---
        sort = params.get('sort')
        if sort == 'auction_date_desc':
            queryset = queryset.order_by('-ad')
        elif sort == 'auction_date_asc':
            queryset = queryset.order_by('ad')

        return queryset.order_by('created_at')
    

    
def unique_locations(request):
    locations = Car.objects.values_list('yn', flat=True).values_list('BranchName', flat=True).distinct()
    return JsonResponse(list(locations), safe=False)

def unique_mkn(request):
    locations = Car.objects.values_list('mkn', flat=True).filter(Q(mkn="BENTLY")|Q(mkn="BMW")|Q(mkn="MAZDA")|Q(mkn="INFINITI")|Q(mkn="CADILLAC")|Q(mkn="CATERPILLAR")|Q(mkn="CHEVROLET")|Q(mkn="CHRYSLER")|Q(mkn="JEEP")|Q(mkn="AUDI")|Q(mkn="DATSUN")|Q(mkn="DODGE")|Q(mkn="FORD")|Q(mkn="GENESIS")|Q(mkn="HYUNDIA")|Q(mkn="KIA")|Q(mkn="TOYOTA")|Q(mkn="YAMAHA")|Q(mkn="MERCEDES-BENZ")|Q(mkn="VOLVO")|Q(mkn="HONDA")|Q(mkn="VOLKSWAGEN")).distinct()
    return JsonResponse(list(locations), safe=False)


class CarsHome(ListView):
    paginate_by = 20
    model = Car
    template_name = 'cars/home.html'

    def get_queryset(self):
        now = datetime.today()
        # return Car.objects.filter(lotSold=False).order_by('-ad')
        # return Car.objects.all().filter(AuctionDateTime__gte=timeZon.localtime())
        return Car.objects.filter(Q(auction='Copart',ad__gte=now)|Q(auction='Iaai',AuctionDateTime__gte=now))
        # return Car.objects.filter(ad__gte=datetime(2024, 11, 17, 0, 0, tzinfo=timezone.utc)).exclude(lotSold=True).order_by('-created_at')
        # return Car.objects.filter(auction="Copart").exclude(bnp=0.0).order_by('ad')
        # return Car.objects.filter().order_by('-ad')

def car_detail_json(request, vin, car_slug):
    car = get_object_or_404(Car, vin=vin, slug=car_slug)

    # Build image fields dynamically
    images = {}
    for i in range(1, 17):
        images[f'imageH{i}'] = getattr(car, f'imageH{i}', None)
        images[f'imageL{i}'] = getattr(car, f'imageL{i}', None)

    buyer_offers = BuyerInfo.objects.filter(car=car).values('buyerName', 'buyerAmount')

    car_data = {

# COPART

    "vin": car.vin,
    "slug": car.slug,
    "yn": car.yn,
    "ld": car.ld,
    "mkn": car.mkn,
    "bstl": car.bstl,
    "model": car.modelGroup,
    "hb": car.hb,
    "drv": car.drv,
    "bnp": car.bnp,
    "lotSold": car.lotSold,
    "lcd": car.lcd,
    "auction": car.auction,
    "BranchName": car.BranchName,
    "Transmission": car.Transmission,
    "EngineInformation": car.EngineInformation,
    "Segment": car.Segment,
    **images,

# IAAI

    "SalvageId": car.SalvageId,
    "StockNumber": car.StockNumber,
    "Year": car.Year,
    "Make": car.Make,
    "Model": car.Model,
    "Series": car.Series,
    "InventoryType": car.InventoryType,
    "InventorySubType": car.InventorySubType,
    "InventoryCategory": car.InventoryCategory,
    "InventoryStatus": car.InventoryStatus,
    "Title": car.Title,
    "TitleBrand": car.TitleBrand,
    "TitleCode": car.TitleCode,
    "WhoCanBuy": car.WhoCanBuy,
    "PrimaryDamageCode": car.PrimaryDamageCode,
    "PrimaryDamageDesc": car.PrimaryDamageDesc,
    "SecondaryDamageCode": car.SecondaryDamageCode,
    "SecondaryDamageDesc": car.SecondaryDamageDesc,
    "LossTypeCode": car.LossTypeCode,
    "LossTypeDesc": car.LossTypeDesc,
    "Keys": car.Keys,
    "KeyFOB": car.KeyFOB,
    "StartsCode": car.StartsCode,
    "StartsDesc": car.StartsDesc,
    "ODOValue": car.ODOValue,
    "ODOBrand": car.ODOBrand,
    "ODOUoM": car.ODOUoM,
    "AirbagState": car.AirbagState,
    "RunAndDrive": car.RunAndDrive,
    "Name": car.Name,
    "Address": car.Address,
    "City": car.City,
    "State": car.State,
    "Zip": car.Zip,
    "Link360": car.Link360,
    "ProviderName": car.ProviderName,
    "ProviderGroup": car.ProviderGroup,
    "ProviderType": car.ProviderType,
    "Origin": car.Origin,
    "bodyStyleName": car.bodyStyleName,
    "Cylinders": car.Cylinders, 
    "CylindersDesc": car.CylindersDesc,
    "DriveLineTypeDesc": car.DriveLineTypeDesc,
    "EngineSize": car.EngineSize,
    "Segment": car.Segment,
    "ExteriorColor": car.ExteriorColor,
    "FuelTypeCode": car.FuelTypeCode,
    "FuelTypeDesc": car.FuelTypeDesc,
    "FuelTypeOriginalDesc": car.FuelTypeOriginalDesc,
    "InteriorColor": car.InteriorColor,
    "VehicleClass": car.VehicleClass,
    "Transmission": car.Transmission,
    "CountryOfOrigin": car.CountryOfOrigin,
    "BranchName": car.BranchName,
    "decimalHighBidAmount": car.decimalHighBidAmount,
    "BranchState": car.BranchState,
    "Currency": car.Currency,
    "TitleState": car.TitleState,
    "TitleStateName": car.TitleStateName,
    "EngineInformation": car.EngineInformation,
    "CatalyticConverter": car.CatalyticConverter,
    "minimumBidAmount": car.minimumBidAmount,
    "TitleSaleDoc": car.TitleSaleDoc,
    "startCode": car.startCode,
    "EstRepairCost": car.EstRepairCost,
    "TitleNotes": car.TitleNotes,
    "YearMakeModelSeries": car.YearMakeModelSeries,
    "DisplLiters": car.DisplLiters,
    "auctionStatusDescription": car.auctionStatusDescription,
    "createdDateTime": car.createdDateTime,
    "ModifiedDateTime": car.ModifiedDateTime,
    "auctionDateTimecropped": car.auctionDateTimecropped,
    "AuctionDateTime": car.AuctionDateTime,
    "LastUpdated": car.LastUpdated,
    "ActualCashValue": car.ActualCashValue,

    }

    return JsonResponse({
        "car": car_data,
        "buyerOffers": list(buyer_offers),
    })

# @csrf_exempt
# def load_translation(request, lang):
#     path = os.path.join(settings.BASE_DIR, 'static', 'locales', lang, 'translation.json')
#     with open(path, 'r', encoding='utf-8') as f:
#         data = json.load(f)
#     return JsonResponse(data)

def carDetails(request, slug, vin, auction):
    output = _("Welcome to my site.")
    car = Car.objects.filter(slug=slug, vin=vin, auction=auction).last()
    buyerOffer = BuyerInfo.objects.filter(car=car)
    # if request.method == "POST":
    #     print("-------------------------------------")
    #     print("request ",request)
    #     print("request.method ",request.method)
    #     print(request.POST)
  
    #     try:
    #         car.save()
    #     except:
    #         print("ERROR --------------------------------------------------- 29")
    #     return redirect('home')
    # elif request.method == "GET":
    #     if car.auction == "Copart":
    #         pass
            # print("Copart 32 views")
            # try:
        #     updateCarInfo = updateAuctionInfo(car.lot_number, car.auction)
        #     copartLotSoldStatus = updateCarInfo["data"]["lotDetails"]["lotSold"]
        #     try:
        #         buyNowCopart = updateCarInfo["data"]["lotDetails"]["bnp"]
        #     except:
        #         buyNowCopart = 0.0
        #     copartCurrentBid = updateCarInfo["data"]["lotDetails"]["hb"]
        #     copartEpochTime = updateCarInfo["data"]["lotDetails"]["ad"]
        #     print(f"Views 34 {copartLotSoldStatus}")
        #     print(f"Views 35 {car.lotSold}")
        #     print(f"Views 44 {buyNowCopart}")
        #     car.lotSold = copartLotSoldStatus
        #     car.bnp = buyNowCopart
        #     car.hb = copartCurrentBid
        #     car.copartEpoch = copartEpochTime
        #     car.ad = copartEpochTime
        #     print(f"Views 37 {car.lotSold}")
            
        #     copartLotSoldStatus = updateCarInfo["data"]["lotDetails"]["lotSold"]
        #     print(f"copartLotSoldStatus {copartLotSoldStatus}")
        #     if car.lotSold and buyNowCopart != 0.0:
        #         print("Copart Lot is sold no need for updating")
        #         print(f"views 22 {car.lotSold}")
        #         if buyNowCopart != 0.0:
        #             print("ALERT ====================================")
        #             print("ALERT ====================================")
        #             print("ALERT ====================================")
        #             print("ALERT ====================================")
        #             print("ALERT ====================================")
        #         else:
        #             pass
        #     # elif not copartLotSoldStatus:
        #     print("Copart Lot not sold will update content now")
            
        #     try:
        #         copartLotSoldStatus = updateCarInfo["data"]["lotDetails"]["lotSold"]
        #     except:
        #         copartLotSoldStatus = False
        #     try:
        #         buyNowCopart = updateCarInfo["data"]["lotDetails"]["bnp"]
        #         Car.objects.filter(slug=slug, vin=vin, auction=auction).update(bnp=buyNowCopart)
        #     except:
        #         pass
        #     try:
        #         copartEpochTime = updateCarInfo["data"]["lotDetails"]["ad"]
        #         Car.objects.filter(slug=slug, vin=vin, auction=auction).update(ad=copartEpochTime)
        #     except:
        #         pass

        #     try:
        #         copartCurrentBid = updateCarInfo["data"]["lotDetails"]["hb"]
        #         Car.objects.filter(slug=slug, vin=vin, auction=auction).update(hb=copartCurrentBid)
        #     except:
        #         pass



        #     if copartLotSoldStatus:
        #         Car.objects.filter(slug=slug, vin=vin, auction=auction).update(lotSold=True)
        #     else:
        #         Car.objects.filter(slug=slug, vin=vin, auction=auction).update(lotSold=False)
        #         # else:
        #         #     print("Error views 71")
        #     # except:
        #     #     print("Error views 73")
        #         pass
        # elif car.auction == "Iaai":
        #     print("If Iaai auction True")
        #     if car.vin.count(vin) != 1:
        #         # print(getIaaiInfo(car.lot_number))
        #         try:
        #             updateIaaiInfo = getIaaiInfo(car.lot_number)
        #             print("If Iaai auction True 88")
        #             if not updateIaaiInfo == "Sold":
        #                 print("Iaai not sold")
        #                 try:
        #                     iaaiInProgress = updateIaaiInfo['auctionInformation']['prebidInformation']['auctionStatusDescription']
        #                     print("views 61 " + str(iaaiInProgress))
        #                     if not iaaiInProgress is None or not iaaiInProgress == "null":
        #                         print("not iaaiInProgress is None or not iaaiInProgress == 'null'")
        #                         # Car.objects.filter(slug=slug, vin=vin, auction=auction).update()
        #                         iaaiHighBidAmount = updateIaaiInfo['auctionInformation']['prebidInformation']['decimalHighBidAmount']
        #                         iaaiMinimumBidAmount = updateIaaiInfo['inventoryView']['attributes']['MinimumBidAmount']
        #                         iaaiStatusDescription = updateIaaiInfo['auctionInformation']['prebidInformation']['auctionStatusDescription']
        #                         iaaiVin = updateIaaiInfo['inventoryView']['attributes']['VIN']                
        #                         Car.objects.filter(slug=slug, vin=vin, auction=auction).update(lotSold=False, decimalHighBidAmount= iaaiHighBidAmount, minimumBidAmount = iaaiMinimumBidAmount, auctionStatusDescription = iaaiStatusDescription, iaaiVin=vin)
        #                         print(iaaiHighBidAmount)
        #                         print(iaaiMinimumBidAmount)
        #                         print(iaaiStatusDescription)
        #                         print(iaaiVin)
        #                     elif iaaiInProgress == "Auction Completed":
        #                         print(f"Views 74 {iaaiInProgress}")
        #                         iaaiHighBidAmount = updateIaaiInfo['auctionInformation']['prebidInformation']['decimalHighBidAmount']
        #                         iaaiMinimumBidAmount = updateIaaiInfo['inventoryView']['attributes']['MinimumBidAmount']
        #                         iaaiStatusDescription = updateIaaiInfo['auctionInformation']['prebidInformation']['auctionStatusDescription']                
        #                         Car.objects.filter(slug=slug, vin=vin, auction=auction).update(lotSold=True, decimalHighBidAmount= iaaiHighBidAmount, minimumBidAmount = iaaiMinimumBidAmount, auctionStatusDescription = iaaiStatusDescription)
        #                         print(iaaiHighBidAmount)
        #                         print(iaaiMinimumBidAmount)
        #                         print(iaaiStatusDescription)
        #                     else:
        #                         print("81 views " + str(iaaiInProgress))
        #                         Car.objects.filter(slug=slug, vin=vin, auction=auction).update(lotSold=True)
        #                 except:
        #                     pass
        #             else:
        #                 print("Iaai lot sold views 87")
        #                 Car.objects.filter(slug=slug, vin=vin, auction=auction).update(lotSold=True)
        #         except:
        #             print("Erro views 124")
        #             pass
        #     else:
        #         print("Lot already exists ...")
        #         pass
    try:
        carCurrentBidCopart = car.hb
    except:
        carCurrentBidCopart = 0
    try:
        lotLocationCopart =  car.yn
    except:
        lotLocationCopart = ''
    try:
        carZipCode = car.Zip[:5]
    except:
        carZipCode = 0

    try: 
        carBodyStyleCopart = car.bstl
    except:
        carBodyStyleCopart = ""
    try:
        try: 
            carTitleStateCopart = car.ts.upper()
        except:
            carTitleStateCopart = car.ts
    except:
        carTitleStateCopart = ''

    try:
        carBodyStyleIaai = car.Segment
    except:
        carBodyStyleIaai = ''

    try:
        carcurrentBidIaai = car.decimalHighBidAmount
    except:
        carcurrentBidIaai = 0

    try:
        try: 
            carTitleStateIaai = car.BranchState.upper()
        except:
            carTitleStateIaai = car.BranchState
    except:
        carTitleStateIaai = ''

    try:
        if not str(car.BranchName) == 'Dream Rides' and not str(car.BranchName) == 'Virtual Lane A' and not str(car.BranchName) == 'Virtual Lane B':
            lotLocationIaai = car.BranchName
        else:
            lotLocationIaai = f"{car.City} ({car.State.replace(' ','')})"
    except:
        lotLocationIaai = ''

    try:
        copartEpoch1 = car.copartEpoch
    except:
        copartEpoch1 = ''

    try:
        auctionDateTimeIaai = car.AuctionDateTime.timestamp()
    except:
        auctionDateTimeIaai = 0
    # shippingDestination = "Savannah"


    data = open('static/ship_fees.json').read()
    jsonData = json.loads(data)
    # time.sleep(30)
    # print(car.auction)
    # print('HERE I AM')
    # time.sleep(30)

    seaSVSEDAN = jsonData["port"]["Savannah"]["seaShipping"]["SEDAN"]
    seaSVSUV = jsonData["port"]["Savannah"]["seaShipping"]["SUV"]
    seaSVPICKUP = jsonData["port"]["Savannah"]["seaShipping"]["PICKUP"]



    seaTXSEDAN = jsonData["port"]["Texas"]["seaShipping"]["SEDAN"]
    seaTXSUV = jsonData["port"]["Texas"]["seaShipping"]["SUV"]
    seaTXPICKUP = jsonData["port"]["Texas"]["seaShipping"]["PICKUP"]



    seaCFSEDAN = jsonData["port"]["California"]["seaShipping"]["SEDAN"]
    seaCFSUV = jsonData["port"]["California"]["seaShipping"]["SUV"]
    seaCFPICKUP = jsonData["port"]["California"]["seaShipping"]["PICKUP"]



    seaSTSEDAN = jsonData["port"]["Seattle"]["seaShipping"]["SEDAN"]
    seaSTSUV = jsonData["port"]["Seattle"]["seaShipping"]["SUV"]
    seaSTPICKUP = jsonData["port"]["Seattle"]["seaShipping"]["PICKUP"]


    seaBMSEDAN = jsonData["port"]["Baltimore"]["seaShipping"]["SEDAN"]
    seaBMSUV = jsonData["port"]["Baltimore"]["seaShipping"]["SUV"]
    seaBMPICKUP = jsonData["port"]["Baltimore"]["seaShipping"]["PICKUP"]
    


    seaNYSEDAN = jsonData["port"]["New York"]["seaShipping"]["SEDAN"]
    seaNYSUV = jsonData["port"]["New York"]["seaShipping"]["SUV"]
    seaNYPICKUP = jsonData["port"]["New York"]["seaShipping"]["PICKUP"]

    if car.auction == "Copart":
        # print("Copart car 165 views")
        inlandShippingGA = jsonData["logistics"][lotLocationCopart]["inlandShipping"][carBodyStyleCopart]["GA"]
        inlandShippingCA = jsonData["logistics"][lotLocationCopart]["inlandShipping"][carBodyStyleCopart]["CA"]
        inlandShippingTX = jsonData["logistics"][lotLocationCopart]["inlandShipping"][carBodyStyleCopart]["TX"]
        inlandShippingNY = jsonData["logistics"][lotLocationCopart]["inlandShipping"][carBodyStyleCopart]["NY"]
        inlandShippingWA = jsonData["logistics"][lotLocationCopart]["inlandShipping"][carBodyStyleCopart]["WA"]
        inlandShippingMD = jsonData["logistics"][lotLocationCopart]["inlandShipping"][carBodyStyleCopart]["MD"]

        # totalCarwithShippingCopartGA = 0
        # totalCarwithShippingCopartCA = 0
        # totalCarwithShippingCopartTX = 0
        # totalCarwithShippingCopartNY = 0
        # totalCarwithShippingCopartWA = 0
        # totalCarwithShippingCopartMD = 0


        # # totalCarwithShippingIaai = 0
        # if carBodyStyleCopart == "SEDAN":
        seaShipping4GA = jsonData["port"]["Savannah"]["seaShipping"][carBodyStyleCopart]
        seaShipping4CA = jsonData["port"]["California"]["seaShipping"][carBodyStyleCopart]
        seaShipping4TX = jsonData["port"]["Texas"]["seaShipping"][carBodyStyleCopart]
        seaShipping4NY = jsonData["port"]["New York"]["seaShipping"][carBodyStyleCopart]
        seaShipping4WA = jsonData["port"]["Seattle"]["seaShipping"][carBodyStyleCopart]
        seaShipping4MD = jsonData["port"]["Baltimore"]["seaShipping"][carBodyStyleCopart]

        totalCarwithShippingCopartGA = float(carCurrentBidCopart) + float(inlandShippingGA) + float(seaShipping4GA)

        totalCarwithShippingCopartCA = float(carCurrentBidCopart) + float(inlandShippingCA) + float(seaShipping4CA)
        totalCarwithShippingCopartTX = float(carCurrentBidCopart) + float(inlandShippingTX) + float(seaShipping4TX)
        totalCarwithShippingCopartNY = float(carCurrentBidCopart) + float(inlandShippingNY) + float(seaShipping4NY)
        totalCarwithShippingCopartWA = float(carCurrentBidCopart) + float(inlandShippingWA) + float(seaShipping4WA)
        totalCarwithShippingCopartMD = float(carCurrentBidCopart) + float(inlandShippingMD) + float(seaShipping4MD)
        # else:
        # seaShipping4GA = 0
        # seaShipping4CA = 0
        # seaShipping4TX = 0
        # seaShipping4NY = 0
        # seaShipping4WA = 0
        # seaShipping4MD = 0
        seaShipping3GA = jsonData["port"]["Savannah"]["seaShipping"][carBodyStyleCopart]
        seaShipping3CA = jsonData["port"]["California"]["seaShipping"][carBodyStyleCopart]
        seaShipping3TX = jsonData["port"]["Texas"]["seaShipping"][carBodyStyleCopart]
        seaShipping3NY = jsonData["port"]["New York"]["seaShipping"][carBodyStyleCopart]
        seaShipping3WA = jsonData["port"]["Seattle"]["seaShipping"][carBodyStyleCopart]
        seaShipping3MD = jsonData["port"]["Baltimore"]["seaShipping"][carBodyStyleCopart]
        totalCarwithShippingCopartGA = float(carCurrentBidCopart) + float(inlandShippingGA) + float(seaShipping3GA)
        totalCarwithShippingIaaiGA = 0
        totalCarwithShippingIaaiCA = 0
        totalCarwithShippingIaaiTX = 0
        totalCarwithShippingIaaiNY = 0
        totalCarwithShippingIaaiWA = 0
        totalCarwithShippingIaaiMD = 0
        totalCarwithShippingCopartCA = float(carCurrentBidCopart) + float(inlandShippingCA) + float(seaShipping3CA)
        totalCarwithShippingCopartTX = float(carCurrentBidCopart) + float(inlandShippingTX) + float(seaShipping3TX)
        totalCarwithShippingCopartNY = float(carCurrentBidCopart) + float(inlandShippingNY) + float(seaShipping3NY)
        totalCarwithShippingCopartWA = float(carCurrentBidCopart) + float(inlandShippingWA) + float(seaShipping3WA)
        totalCarwithShippingCopartMD = float(carCurrentBidCopart) + float(inlandShippingMD) + float(seaShipping3MD)
        #     seaShipping4 = ""
        #     seaShipping3 = jsonData["port"][shippingDestination]["seaShipping"][carBodyStyleCopart]
        
        #     totalCarwithShippingCopartGA = float(carCurrentBidCopart) + float(inlandShippingGA) + float(seaShipping3)
        #     totalCarwithShippingCopartCA = float(carCurrentBidCopart) + float(inlandShippingCA) + float(seaShipping3)
        #     totalCarwithShippingCopartTX = float(carCurrentBidCopart) + float(inlandShippingTX) + float(seaShipping3)
        #     totalCarwithShippingCopartNY = float(carCurrentBidCopart) + float(inlandShippingNY) + float(seaShipping3)
        
    
    elif car.auction == "Iaai":

        # print("iaai car 219 views")
        inlandShippingGA = jsonData["logistics"][lotLocationIaai]["inlandShipping"][carBodyStyleIaai]["GA"]
        inlandShippingCA = jsonData["logistics"][lotLocationIaai]["inlandShipping"][carBodyStyleIaai]["CA"]
        inlandShippingTX = jsonData["logistics"][lotLocationIaai]["inlandShipping"][carBodyStyleIaai]["TX"]
        inlandShippingNY = jsonData["logistics"][lotLocationIaai]["inlandShipping"][carBodyStyleIaai]["NY"]
        inlandShippingWA = jsonData["logistics"][lotLocationIaai]["inlandShipping"][carBodyStyleIaai]["WA"]
        inlandShippingMD = jsonData["logistics"][lotLocationIaai]["inlandShipping"][carBodyStyleIaai]["MD"]

        # seaSVSEDAN = jsonData["port"]["Savannah"]["seaShipping"]["SEDAN"]
        # seaSVSUV = jsonData["port"]["Savannah"]["seaShipping"]["SUV"]
        # seaSVPICKUP = jsonData["port"]["Savannah"]["seaShipping"]["PICKUP"]



        # seaTXSEDAN = jsonData["port"]["Texas"]["seaShipping"]["SEDAN"]
        # seaTXSUV = jsonData["port"]["Texas"]["seaShipping"]["SUV"]
        # seaTXPICKUP = jsonData["port"]["Texas"]["seaShipping"]["PICKUP"]



        # seaCFSEDAN = jsonData["port"]["California"]["seaShipping"]["SEDAN"]
        # seaCFSUV = jsonData["port"]["California"]["seaShipping"]["SUV"]
        # seaCFPICKUP = jsonData["port"]["California"]["seaShipping"]["PICKUP"]



        # seaSTSEDAN = jsonData["port"]["Seattle"]["seaShipping"]["SEDAN"]
        # seaSTSUV = jsonData["port"]["Seattle"]["seaShipping"]["SUV"]
        # seaSTPICKUP = jsonData["port"]["Seattle"]["seaShipping"]["PICKUP"]


        # seaBMSEDAN = jsonData["port"]["Baltimore"]["seaShipping"]["SEDAN"]
        # seaBMSUV = jsonData["port"]["Baltimore"]["seaShipping"]["SUV"]
        # seaBMPICKUP = jsonData["port"]["Baltimore"]["seaShipping"]["PICKUP"]
        


        # seaNYSEDAN = jsonData["port"]["New York"]["seaShipping"]["SEDAN"]
        # seaNYSUV = jsonData["port"]["New York"]["seaShipping"]["SUV"]
        # seaNYPICKUP = jsonData["port"]["New York"]["seaShipping"]["PICKUP"]


        

        totalCarwithShippingCopartGA = 0
        totalCarwithShippingCopartCA = 0
        totalCarwithShippingCopartTX = 0
        totalCarwithShippingCopartNY = 0
        totalCarwithShippingCopartWA = 0
        totalCarwithShippingCopartMD = 0
        
        # totalCarwithShippingIaai = 0
        # if carBodyStyleIaai == "SEDAN":
        #     seaShipping4GA = jsonData["port"]["Savannah"]["seaShipping"][carBodyStyleIaai]
        #     seaShipping4CA = jsonData["port"]["California"]["seaShipping"][carBodyStyleIaai]
        #     seaShipping4TX = jsonData["port"]["Texas"]["seaShipping"][carBodyStyleIaai]
        #     seaShipping4NY = jsonData["port"]["New York"]["seaShipping"][carBodyStyleIaai]
        #     seaShipping4WA = jsonData["port"]["Seattle"]["seaShipping"][carBodyStyleIaai]
        #     seaShipping4MD = jsonData["port"]["Baltimore"]["seaShipping"][carBodyStyleIaai]

        #     seaShipping3GA = 0
        #     seaShipping3CA = 0
        #     seaShipping3TX = 0
        #     seaShipping3NY = 0
        #     seaShipping3WA = 0
        #     seaShipping3MD = 0
        #     totalCarwithShippingIaaiGA = float(carcurrentBidIaai) + float(inlandShippingGA) + float(seaShipping4GA)
        #     totalCarwithShippingIaaiCA = float(carcurrentBidIaai) + float(inlandShippingCA) + float(seaShipping4CA)
        #     totalCarwithShippingIaaiTX = float(carcurrentBidIaai) + float(inlandShippingTX) + float(seaShipping4TX)
        #     totalCarwithShippingIaaiNY = float(carcurrentBidIaai) + float(inlandShippingNY) + float(seaShipping4NY)
        #     totalCarwithShippingIaaiWA = float(carcurrentBidIaai) + float(inlandShippingWA) + float(seaShipping4WA)
        #     totalCarwithShippingIaaiMD = float(carcurrentBidIaai) + float(inlandShippingMD) + float(seaShipping4MD)

        # else:
        #     seaShipping4GA = 0
        #     seaShipping4CA = 0
        #     seaShipping4TX = 0
        #     seaShipping4NY = 0
        #     seaShipping4WA = 0
        #     seaShipping4MD = 0
        #     seaShipping3GA = jsonData["port"]["Savannah"]["seaShipping"][carBodyStyleIaai]
        #     seaShipping3CA = jsonData["port"]["California"]["seaShipping"][carBodyStyleIaai]
        #     seaShipping3TX = jsonData["port"]["Texas"]["seaShipping"][carBodyStyleIaai]
        #     seaShipping3NY = jsonData["port"]["New York"]["seaShipping"][carBodyStyleIaai]
        #     seaShipping3WA = jsonData["port"]["Seattle"]["seaShipping"][carBodyStyleIaai]
        #     seaShipping3MD = jsonData["port"]["Baltimore"]["seaShipping"][carBodyStyleIaai]
        #     totalCarwithShippingIaaiGA = float(carcurrentBidIaai) + float(inlandShippingGA) + float(seaShipping3GA)
        #     totalCarwithShippingIaaiCA = float(carcurrentBidIaai) + float(inlandShippingCA) + float(seaShipping3CA)
        #     totalCarwithShippingIaaiTX = float(carcurrentBidIaai) + float(inlandShippingTX) + float(seaShipping3TX)
        #     totalCarwithShippingIaaiNY = float(carcurrentBidIaai) + float(inlandShippingNY) + float(seaShipping3NY)
        #     totalCarwithShippingIaaiWA = float(carcurrentBidIaai) + float(inlandShippingWA) + float(seaShipping3WA)
        #     totalCarwithShippingIaaiMD = float(carcurrentBidIaai) + float(inlandShippingMD) + float(seaShipping3MD)


    # inlandShippingGA = jsonData["logistics"][lotLocationIaai]["inlandShipping"][carBodyStyleIaai]["GA"]
    # inlandShippingCA = jsonData["logistics"][lotLocationIaai]["inlandShipping"][carBodyStyleIaai]["CA"]
    # inlandShippingTX = jsonData["logistics"][lotLocationIaai]["inlandShipping"][carBodyStyleIaai]["TX"]
    # inlandShippingNY = jsonData["logistics"][lotLocationIaai]["inlandShipping"][carBodyStyleIaai]["NY"]

    # totalCarwithShippingCopartGA = 0
    # totalCarwithShippingCopartCA = 0
    # totalCarwithShippingCopartTX = 0
    # totalCarwithShippingCopartNY = 0

    # if carBodyStyleIaai == "SEDAN":
    #     seaShipping4 = jsonData["port"][shippingDestination]["seaShipping"][carBodyStyleIaai]
    #     seaShipping3 = ""

    #     totalCarwithShippingIaai = float(carcurrentBidIaai) + float(inlandShippingGA) + float(seaShipping4)
    # else:
    #     seaShipping4 = ""
    #     seaShipping3 = jsonData["port"][shippingDestination]["seaShipping"][carBodyStyleIaai]
    #     totalCarwithShippingIaai = float(carcurrentBidIaai) + float(inlandShippingGA) + float(seaShipping3)
        
    context = {
        'car': car,
        'carZipCode': carZipCode,
        'carTitleStateIaai': carTitleStateIaai,
        'carTitleStateCopart': carTitleStateCopart,
        'carBodyStyleIaai': carBodyStyleIaai,
        'inlandShippingGA': inlandShippingGA,
        'inlandShippingCA': inlandShippingCA,
        'inlandShippingTX': inlandShippingTX,
        'inlandShippingNY': inlandShippingNY,
        'inlandShippingWA': inlandShippingWA,
        'inlandShippingMD': inlandShippingMD,
        "seaSVSEDAN": seaSVSEDAN,
        "seaSVSUV": seaSVSUV,
        "seaSVPICKUP": seaSVPICKUP,
        "seaTXSEDAN": seaTXSEDAN,
        "seaTXSUV": seaTXSUV,
        "seaTXPICKUP": seaTXPICKUP,
        "seaCFSEDAN": seaCFSEDAN,
        "seaCFSUV": seaCFSUV,
        "seaCFPICKUP": seaCFPICKUP,
        "seaSTSEDAN": seaSTSEDAN,
        "seaSTSUV": seaSTSUV,
        "seaSTPICKUP": seaSTPICKUP,
        "seaBMSEDAN": seaBMSEDAN,
        "seaBMSUV": seaBMSUV,
        "seaBMPICKUP": seaBMPICKUP,
        "seaNYSEDAN": seaNYSEDAN,
        "seaNYSUV": seaNYSUV,
        "seaNYPICKUP": seaNYPICKUP,
        # 'seaShipping4GA': seaShipping4GA,
        # 'seaShipping3GA': seaShipping3GA,
        # 'seaShipping4CA': seaShipping4CA,
        # 'seaShipping3CA': seaShipping3CA,
        # 'seaShipping4TX': seaShipping4TX,
        # 'seaShipping3TX': seaShipping3TX,
        # 'seaShipping4NY': seaShipping4NY,
        # 'seaShipping3NY': seaShipping3NY,
        # 'seaShipping4WA': seaShipping4WA,
        # 'seaShipping4MD': seaShipping4MD,
        # 'seaShipping3WA': seaShipping3WA,
        # 'seaShipping3MD': seaShipping3MD,
        # "seaShipping4": seaShipping4,
        # "shippingDestination": shippingDestination,
        "totalCarwithShippingCopartGA": totalCarwithShippingCopartGA,
        "totalCarwithShippingCopartCA": totalCarwithShippingCopartCA,
        "totalCarwithShippingCopartTX": totalCarwithShippingCopartTX,
        "totalCarwithShippingCopartNY": totalCarwithShippingCopartNY,
        "totalCarwithShippingCopartWA": totalCarwithShippingCopartWA,
        "totalCarwithShippingCopartMD": totalCarwithShippingCopartMD,
        # 'totalCarwithShippingIaaiGA': totalCarwithShippingIaaiGA,
        # 'totalCarwithShippingIaaiCA': totalCarwithShippingIaaiCA,
        # 'totalCarwithShippingIaaiTX': totalCarwithShippingIaaiTX,
        # 'totalCarwithShippingIaaiNY': totalCarwithShippingIaaiNY,
        # 'totalCarwithShippingIaaiWA': totalCarwithShippingIaaiWA,
        # 'totalCarwithShippingIaaiMD': totalCarwithShippingIaaiMD,
        # "totalCarwithShippingIaai": totalCarwithShippingIaai,
        'copartEpoch1': copartEpoch1,
        'auctionDateTimeIaai': auctionDateTimeIaai,
        'buyerOffer': buyerOffer,
    }

    return render(request, 'cars/car.html', context)

def carApi(request, auction, vin, slug):
    try:
        car = Car.objects.get(auction=auction, vin=vin, slug=slug)
        data = {
            "vin": car.vin,
            "auction": car.auction,
            "slug": car.slug,
            "mkn": car.mkn,
            "modelGroup": car.modelGroup,
            "ld": car.ld,
            "bnp": car.bnp,
            "seller": car.seller,
            "imageL1": car.imageL1
        }
        return JsonResponse(data)
    except Car.DoesNotExist:
        return JsonResponse({"error": "Vehicle not found"}, status=404)

class CarsListView(ListView):
    model = Car
    paginate_by = 12
    template_name = 'search_results.html'
    
    def get_queryset(self):
        if 'q' in self.request.GET:
            # print("Views 507")
            now = datetime.today()
            q = self.request.GET['q'].replace(" ","")
            queryset = Car.objects.filter(Q(lot_number__icontains=q) | Q(mkn__icontains=q) | Q(Make__icontains=q) | Q(ld__icontains=q) | Q(Model__icontains=q) | Q(auction__icontains=q) | Q(yn__icontains=q) | Q(StockNumber__icontains=q)).order_by('created_at')
        else:
            # print("Views 507")
            if self.queryset is not None:
                queryset = self.queryset
                if hasattr(queryset, '_clone'):
                    queryset = queryset._clone()
            elif self.model is not None:
                queryset = self.model._default_manager.all()
            else:
                print("Error")
        return queryset
        
        
        # query = self.request.GET.get("q")
        # if query:
        #     q = (
        #         (Q(lot_number__icontains=query) | Q(mkn__icontains=query) | Q(Make__icontains=query) | Q(ld__icontains=query) | Q(Model__icontains=query) | Q(auction__icontains=query))
        #     )
        #     object_list = Car.objects.filter(q)
        #     return object_list


def index(request):
    return render(request, 'index.html')

def list_cars(request):
    # cars = list(Car.objects.filter(auction="Copart",lotSold=False,ad__gte=datetime(2024, 11, 18, 0, 0, tzinfo=timezone.utc),ad__lte=datetime(2024, 11, 18, 23, 0, tzinfo=timezone.utc)).values_list("vin", "lot_number").values())
    # cars = Car.objects.values_list('imageH1', 'vin', 'lot_number', 'mkn', 'slug', 'auction').filter(auction="Copart",lotSold=False)[50000:50010]
    cars = Car.objects.values_list('imageH1', 'vin', 'lot_number', 'mkn', 'slug', 'auction')
    
    # total = cars.count()
    # draw = request.GET.get('draw')
    # recordsTotal = request.GET.get('recordsTotal')
    # recordsFiltered = request.GET.get('recordsFiltered')
    # request_data = json.loads(request.body)

    # dt_draw = request.GET.get('draw')
    # dt_start = request.GET.get('start')
    # dt_length = request.GET.get('length')
    # orders = request.GET.get('order')
    draw = int(request.GET.get("draw", 0))
    start = int(request.GET.get("start", 0))
    length = int(request.GET.get("length", 0))
    data={"draw": draw,"start": start,"length": length,"cars":list(cars)}
    return JsonResponse(data, safe=False)

class ItemListView(ServerSideDatatableView):
    queryset = Car.objects.all()
    # columns = ['imageH1', 'vin', 'lot_number', 'mkn', 'slug', 'auction', 'created_at', 'egn', 'ad', 'hb']


class ItemListView(ListView):
    model = Car
    template_name = "item_datatable.html"
    # fields = ['imageH1', 'vin', 'lot_number', 'mkn', 'slug', 'auction', 'created_at', 'egn', 'ad', 'hb']
    def get_queryset(self):
        # queryset = Car.objects.filter(auction="Copart",lotSold=False,ad__gte=timeZon.localtime())      
        # queryset = Car.objects.filter(lotSold=False)      
        # Advanced search HERE #
        # <><> #
        
        # queryset = Car.objects.filter(Q(auction="Copart",lotSold=False,ad__gte=timeZon.localtime())|Q(auction="Iaai",lotSold=False,AuctionDateTime__gte=timeZon.localtime()))
        queryset = Car.objects.filter(auction__isnull=False).exclude(Q(mkn='INTE')|Q(mkn='INTERNATIONAL')|Q(mkn='COTTRELL')|Q(mkn='EAGLE')|Q(mkn='CARGO') | Q(mkn='INVADER')|Q(mkn='OTHER')|Q(mkn='HYSTER')|Q(mkn='CROWN')|
                                                                                                                    Q(mkn='WACKEEUSON')|Q(mkn='RAYMOND')|Q(ad__lte=timeZon.localtime())|Q(AuctionDateTime__lte=timeZon.localtime())).filter(Q(mkn="TOYOTA")|Q(mkn="KIA"))
        return queryset
    

    def render_to_response(self, context, **response_kwargs):
        draw = int(self.request.GET.get("draw", "1"))
        length = int(self.request.GET.get("length", "10"))
        start = int(self.request.GET.get("start", "0"))
        order_name = self.request.GET.get("order[0][name]", None)

        # Validate ordering
        allowed_fields = [f.name for f in Car._meta.fields]  # Replace with actual model
        if order_name in allowed_fields:
            qs = self.get_queryset().order_by(order_name)
        else:
            qs = self.get_queryset()

        # Apply filtering
        search_value = self.request.GET.get("search[value]", None)
        if search_value:
            filters = (
                Q(seller__icontains=search_value) |
                Q(lot_number__icontains=search_value) |
                Q(mkn__icontains=search_value) |
                Q(Make__icontains=search_value) |
                Q(ld__icontains=search_value) |
                Q(Model__icontains=search_value) |
                Q(auction__icontains=search_value) |
                Q(yn__icontains=search_value) |
                Q(StockNumber__icontains=search_value) |
                Q(vin__startswith=search_value)
            )
            qs = qs.filter(filters).order_by('-created_at')  # Apply default order when searching

        # Total after filtering
        filtered_count = qs.count()

        # Paginate
        qs = qs[start:start + length]
        # Return response
        return JsonResponse({
            "draw": draw,
            "recordsTotal": self.get_queryset().count(),
            "recordsFiltered": filtered_count,
            "data": list(qs.values()),  # Or use serializers if needed
        }, safe=False)

# def states(request):
#     return render(request, 'cars/states.html')

# def location(request, slug):
#     car = Car.objects.get(slug=slug)
#     buyerOffer = BuyerInfo.objects.filter(car=car)

#     try:
#         carCurrentBidCopart = car.hb
#     except:
#         carCurrentBidCopart = 0
#     try:
#         lotLocationCopart =  car.yn
#     except:
#         lotLocationCopart = ''
#     try:
#         carZipCode = car.Zip[:5]
#     except:
#         carZipCode = 0

#     try: 
#         carBodyStyleCopart = car.bstl
#     except:
#         carBodyStyleCopart = ""
#     try:
#         try: 
#             carTitleStateCopart = car.ts.upper()
#         except:
#             carTitleStateCopart = car.ts
#     except:
#         carTitleStateCopart = ''

#     try:
#         carBodyStyleIaai = car.Segment
#     except:
#         carBodyStyleIaai = ''

#     try:
#         carcurrentBidIaai = car.decimalHighBidAmount
#     except:
#         carcurrentBidIaai = 0

#     try:
#         try: 
#             carTitleStateIaai = car.BranchState.upper()
#         except:
#             carTitleStateIaai = car.BranchState
#     except:
#         carTitleStateIaai = ''

#     try:
#         if not str(car.BranchName) == 'Dream Rides' and not str(car.BranchName) == 'Virtual Lane A' and not str(car.BranchName) == 'Virtual Lane B':
#             lotLocationIaai = car.BranchName
#         else:
#             lotLocationIaai = f"{car.City} ({car.State.replace(' ','')})"
#     except:
#         lotLocationIaai = ''

#     try:
#         copartEpoch1 = car.copartEpoch
#     except:
#         copartEpoch1 = ''

#     try:
#         auctionDateTimeIaai = car.AuctionDateTime.timestamp()
#     except:
#         auctionDateTimeIaai = 0
#     # shippingDestination = "Savannah"

#     data = open('static/ship_fees.json').read()
#     jsonData = json.loads(data)
#     # time.sleep(30)
#     # print(car.auction)
#     # print('HERE I AM')
#     # time.sleep(30)

#     seaSVSEDAN = jsonData["port"]["Savannah"]["seaShipping"]["SEDAN"]
#     seaSVSUV = jsonData["port"]["Savannah"]["seaShipping"]["SUV"]
#     seaSVPICKUP = jsonData["port"]["Savannah"]["seaShipping"]["PICKUP"]



#     seaTXSEDAN = jsonData["port"]["Texas"]["seaShipping"]["SEDAN"]
#     seaTXSUV = jsonData["port"]["Texas"]["seaShipping"]["SUV"]
#     seaTXPICKUP = jsonData["port"]["Texas"]["seaShipping"]["PICKUP"]



#     seaCFSEDAN = jsonData["port"]["California"]["seaShipping"]["SEDAN"]
#     seaCFSUV = jsonData["port"]["California"]["seaShipping"]["SUV"]
#     seaCFPICKUP = jsonData["port"]["California"]["seaShipping"]["PICKUP"]



#     seaSTSEDAN = jsonData["port"]["Seattle"]["seaShipping"]["SEDAN"]
#     seaSTSUV = jsonData["port"]["Seattle"]["seaShipping"]["SUV"]
#     seaSTPICKUP = jsonData["port"]["Seattle"]["seaShipping"]["PICKUP"]


#     seaBMSEDAN = jsonData["port"]["Baltimore"]["seaShipping"]["SEDAN"]
#     seaBMSUV = jsonData["port"]["Baltimore"]["seaShipping"]["SUV"]
#     seaBMPICKUP = jsonData["port"]["Baltimore"]["seaShipping"]["PICKUP"]
    


#     seaNYSEDAN = jsonData["port"]["New York"]["seaShipping"]["SEDAN"]
#     seaNYSUV = jsonData["port"]["New York"]["seaShipping"]["SUV"]
#     seaNYPICKUP = jsonData["port"]["New York"]["seaShipping"]["PICKUP"]


#     # print("Copart car 165 views")
#     inlandShippingGA = jsonData["logistics"][lotLocationCopart]["inlandShipping"][carBodyStyleCopart]["GA"]
#     inlandShippingCA = jsonData["logistics"][lotLocationCopart]["inlandShipping"][carBodyStyleCopart]["CA"]
#     inlandShippingTX = jsonData["logistics"][lotLocationCopart]["inlandShipping"][carBodyStyleCopart]["TX"]
#     inlandShippingNY = jsonData["logistics"][lotLocationCopart]["inlandShipping"][carBodyStyleCopart]["NY"]
#     inlandShippingWA = jsonData["logistics"][lotLocationCopart]["inlandShipping"][carBodyStyleCopart]["WA"]
#     inlandShippingMD = jsonData["logistics"][lotLocationCopart]["inlandShipping"][carBodyStyleCopart]["MD"]

#     # totalCarwithShippingCopartGA = 0
#     # totalCarwithShippingCopartCA = 0
#     # totalCarwithShippingCopartTX = 0
#     # totalCarwithShippingCopartNY = 0
#     # totalCarwithShippingCopartWA = 0
#     # totalCarwithShippingCopartMD = 0


#     # # totalCarwithShippingIaai = 0
#     # if carBodyStyleCopart == "SEDAN":
#     seaShipping4GA = jsonData["port"]["Savannah"]["seaShipping"][carBodyStyleCopart]
#     seaShipping4CA = jsonData["port"]["California"]["seaShipping"][carBodyStyleCopart]
#     seaShipping4TX = jsonData["port"]["Texas"]["seaShipping"][carBodyStyleCopart]
#     seaShipping4NY = jsonData["port"]["New York"]["seaShipping"][carBodyStyleCopart]
#     seaShipping4WA = jsonData["port"]["Seattle"]["seaShipping"][carBodyStyleCopart]
#     seaShipping4MD = jsonData["port"]["Baltimore"]["seaShipping"][carBodyStyleCopart]

#     totalCarwithShippingCopartGA = float(carCurrentBidCopart) + float(inlandShippingGA) + float(seaShipping4GA)

#     totalCarwithShippingCopartCA = float(carCurrentBidCopart) + float(inlandShippingCA) + float(seaShipping4CA)
#     totalCarwithShippingCopartTX = float(carCurrentBidCopart) + float(inlandShippingTX) + float(seaShipping4TX)
#     totalCarwithShippingCopartNY = float(carCurrentBidCopart) + float(inlandShippingNY) + float(seaShipping4NY)
#     totalCarwithShippingCopartWA = float(carCurrentBidCopart) + float(inlandShippingWA) + float(seaShipping4WA)
#     totalCarwithShippingCopartMD = float(carCurrentBidCopart) + float(inlandShippingMD) + float(seaShipping4MD)
#     # else:
#     # seaShipping4GA = 0
#     # seaShipping4CA = 0
#     # seaShipping4TX = 0
#     # seaShipping4NY = 0
#     # seaShipping4WA = 0
#     # seaShipping4MD = 0
#     seaShipping3GA = jsonData["port"]["Savannah"]["seaShipping"][carBodyStyleCopart]
#     seaShipping3CA = jsonData["port"]["California"]["seaShipping"][carBodyStyleCopart]
#     seaShipping3TX = jsonData["port"]["Texas"]["seaShipping"][carBodyStyleCopart]
#     seaShipping3NY = jsonData["port"]["New York"]["seaShipping"][carBodyStyleCopart]
#     seaShipping3WA = jsonData["port"]["Seattle"]["seaShipping"][carBodyStyleCopart]
#     seaShipping3MD = jsonData["port"]["Baltimore"]["seaShipping"][carBodyStyleCopart]
#     totalCarwithShippingCopartGA = float(carCurrentBidCopart) + float(inlandShippingGA) + float(seaShipping3GA)
#     totalCarwithShippingIaaiGA = 0
#     totalCarwithShippingIaaiCA = 0
#     totalCarwithShippingIaaiTX = 0
#     totalCarwithShippingIaaiNY = 0
#     totalCarwithShippingIaaiWA = 0
#     totalCarwithShippingIaaiMD = 0
#     totalCarwithShippingCopartCA = float(carCurrentBidCopart) + float(inlandShippingCA) + float(seaShipping3CA)
#     totalCarwithShippingCopartTX = float(carCurrentBidCopart) + float(inlandShippingTX) + float(seaShipping3TX)
#     totalCarwithShippingCopartNY = float(carCurrentBidCopart) + float(inlandShippingNY) + float(seaShipping3NY)
#     totalCarwithShippingCopartWA = float(carCurrentBidCopart) + float(inlandShippingWA) + float(seaShipping3WA)
#     totalCarwithShippingCopartMD = float(carCurrentBidCopart) + float(inlandShippingMD) + float(seaShipping3MD)
#     #     seaShipping4 = ""
#     #     seaShipping3 = jsonData["port"][shippingDestination]["seaShipping"][carBodyStyleCopart]
    
#     #     totalCarwithShippingCopartGA = float(carCurrentBidCopart) + float(inlandShippingGA) + float(seaShipping3)
#     #     totalCarwithShippingCopartCA = float(carCurrentBidCopart) + float(inlandShippingCA) + float(seaShipping3)
#     #     totalCarwithShippingCopartTX = float(carCurrentBidCopart) + float(inlandShippingTX) + float(seaShipping3)
#     #     totalCarwithShippingCopartNY = float(carCurrentBidCopart) + float(inlandShippingNY) + float(seaShipping3)
    
    
#     context = {
#         'car': car,
#         'carZipCode': carZipCode,
#         'carTitleStateIaai': carTitleStateIaai,
#         'carTitleStateCopart': carTitleStateCopart,
#         'carBodyStyleIaai': carBodyStyleIaai,
#         'inlandShippingGA': inlandShippingGA,
#         'inlandShippingCA': inlandShippingCA,
#         'inlandShippingTX': inlandShippingTX,
#         'inlandShippingNY': inlandShippingNY,
#         'inlandShippingWA': inlandShippingWA,
#         'inlandShippingMD': inlandShippingMD,
#         "seaSVSEDAN": seaSVSEDAN,
#         "seaSVSUV": seaSVSUV,
#         "seaSVPICKUP": seaSVPICKUP,
#         "seaTXSEDAN": seaTXSEDAN,
#         "seaTXSUV": seaTXSUV,
#         "seaTXPICKUP": seaTXPICKUP,
#         "seaCFSEDAN": seaCFSEDAN,
#         "seaCFSUV": seaCFSUV,
#         "seaCFPICKUP": seaCFPICKUP,
#         "seaSTSEDAN": seaSTSEDAN,
#         "seaSTSUV": seaSTSUV,
#         "seaSTPICKUP": seaSTPICKUP,
#         "seaBMSEDAN": seaBMSEDAN,
#         "seaBMSUV": seaBMSUV,
#         "seaBMPICKUP": seaBMPICKUP,
#         "seaNYSEDAN": seaNYSEDAN,
#         "seaNYSUV": seaNYSUV,
#         "seaNYPICKUP": seaNYPICKUP,
#         # 'seaShipping4GA': seaShipping4GA,
#         # 'seaShipping3GA': seaShipping3GA,
#         # 'seaShipping4CA': seaShipping4CA,
#         # 'seaShipping3CA': seaShipping3CA,
#         # 'seaShipping4TX': seaShipping4TX,
#         # 'seaShipping3TX': seaShipping3TX,
#         # 'seaShipping4NY': seaShipping4NY,
#         # 'seaShipping3NY': seaShipping3NY,
#         # 'seaShipping4WA': seaShipping4WA,
#         # 'seaShipping4MD': seaShipping4MD,
#         # 'seaShipping3WA': seaShipping3WA,
#         # 'seaShipping3MD': seaShipping3MD,
#         # "seaShipping4": seaShipping4,
#         # "shippingDestination": shippingDestination,
#         "totalCarwithShippingCopartGA": totalCarwithShippingCopartGA,
#         "totalCarwithShippingCopartCA": totalCarwithShippingCopartCA,
#         "totalCarwithShippingCopartTX": totalCarwithShippingCopartTX,
#         "totalCarwithShippingCopartNY": totalCarwithShippingCopartNY,
#         "totalCarwithShippingCopartWA": totalCarwithShippingCopartWA,
#         "totalCarwithShippingCopartMD": totalCarwithShippingCopartMD,
#         # 'totalCarwithShippingIaaiGA': totalCarwithShippingIaaiGA,
#         # 'totalCarwithShippingIaaiCA': totalCarwithShippingIaaiCA,
#         # 'totalCarwithShippingIaaiTX': totalCarwithShippingIaaiTX,
#         # 'totalCarwithShippingIaaiNY': totalCarwithShippingIaaiNY,
#         # 'totalCarwithShippingIaaiWA': totalCarwithShippingIaaiWA,
#         # 'totalCarwithShippingIaaiMD': totalCarwithShippingIaaiMD,
#         # "totalCarwithShippingIaai": totalCarwithShippingIaai,
#         'copartEpoch1': copartEpoch1,
#         'auctionDateTimeIaai': auctionDateTimeIaai,
#         'buyerOffer': buyerOffer,
#     }

#     return render(request, 'cars/location.html', context)
