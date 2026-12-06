import os, django
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "carshisto.settings")
django.setup()
from cars.models import Car, CarPriceSnapshot
from cars.price_history import prices_from_car
import pandas as pd
from cars.utils import updateAuctionInfo
from django.core.exceptions import ObjectDoesNotExist
import time,calendar, requests
from cars.utils import getbodyApi
import pytz
from zoneinfo import ZoneInfo
from datetime import datetime, timezone
from random import randint
from pathlib import Path
# ----------------------------------


# cars = Car.objects.filter(auction="Copart",imageH2=None,imageL2=None,lotSold=False,mkn__in=["TOYOTA","KIA","HYUNDAI","MERCEDES-BENZ","GENESIS","BMW"])

# total = len(cars)

# for car in cars:
#     try:
#         total = total - 1
#         car.save()
#         print(total)
#         # body = getbodyApi(car.vin, car.bstl)
#         # print(f"{car.lot_number} {body}")
#         # lot = Car.objects.filter(lot_number=car.lot_number).update(bstl=body)
#     except:
#         pass
    
# # ----------------------------------


def copartImagesAdder():
    cars = Car.objects.filter(auction="Copart",imageL2=None)

    total = len(cars)

    for car in cars:
        try:
            total = total - 1
            print(f"{total} Left current lot {car.lot_number}")
            if not car.imageH2 and not car.imageL2:
                # time.sleep(40)
                car.save(fetch_data=False)
                # car.save()
            else:
                print(f"{car.lot_number} Exists !!")
                pass
        except:
            print("Error 26 !!!!")
            pass

def copartDelSold(lotNumber):
    lotsReset = Car.objects.filter(auction='Copart', lotSold=False)

    lot_set = {str(x) for x in lotNumber}

    import re

    for x in lotsReset:
        m = re.search(r'(\d{8})', str(x.lot_number))
        if not m:
            print(f'Skipping invalid lot_number: {x.lot_number!r}')
            continue

        if m.group(1) not in lot_set:
            print(f'Setting {x} to Sold')
            Car.objects.filter(pk=x.pk).update(lotSold=True)


copartUnsold = []



def to_number(val):
    try:
        return int(float(val))
    except:
        return None



def parse_copart_datetime(lot):
    try:
        dat = str(lot.get('Sale Date M/D/CY', ''))
        time_raw = str(lot.get('Sale time (HHMM)', ''))
        tz = str(lot.get('Time Zone', ''))

        yer = int(dat[0:4])
        mon = int(dat[4:6])
        dy = int(dat[6:8])

        # Safe hour parsing
        if len(time_raw) >= 2 and time_raw[:2].isdigit():
            hou = int(time_raw[:2])
            if not (0 <= hou <= 23):
                print(f"❌ Invalid hour {hou} → forcing 0")
                hou = 0
        else:
            print(f"❌ Bad time format: {time_raw}")
            hou = 0

        tz_map = {
            "PDT": "-07:00", "CDT": "-05:00", "EDT": "-04:00",
            "HST": "-10:00", "PST": "-08:00", "CST": "-06:00",
            "EST": "-05:00", "MST": "-07:00"
        }

        locTime = tz_map.get(tz, "-00:00")

        date_str = f"{yer}-{mon:02d}-{dy:02d} {hou:02d}:00:00{locTime}"
        date_obj = datetime.strptime(date_str, "%Y-%m-%d %H:%M:%S%z")

        local_date = date_obj.astimezone(pytz.timezone('Africa/Tripoli'))

        return local_date, local_date.timestamp()

    except Exception as e:
        print(f"❌ Date parse failed: {lot.get('Lot number')} → {e}")
        return None, None




def get_lot_url(lotNumber):
    return f"https://www.copart.com/lot/{lotNumber}"


def parse_images(imgURL):
    coImgH, coImgL = "", ""

    if isinstance(imgURL, str) and "_" in imgURL:
        parts = imgURL.split("_")[-3:]
        if len(parts) == 3:
            base = f"{parts[0]}_{parts[1]}"
            tail = parts[2]

            coImgH = f"https://{base}{tail.replace('thb','_hrs')}"
            coImgL = f"https://{base}{tail.replace('thb','_ful')}"

    return coImgH, coImgL


def safe_float(val, default=0):
    try:
        return float(val)
    except:
        return default


def normalize_copart_lot_number(value):
    if pd.isna(value):
        return None

    try:
        from decimal import Decimal, InvalidOperation
        number = Decimal(str(value).strip())
    except (InvalidOperation, ValueError):
        return None

    if not number.is_finite() or number != number.to_integral_value():
        return None

    return str(int(number))


def copartScript():
    data = pd.read_csv(f'{file_name}.csv', low_memory=False)
    records = data.to_dict(orient='records')

    copartUnsold.clear()

    # New cars waiting for bulk insert
    new_cars = []

    # Prevent duplicate (auction, lot_number) inside the same CSV
    new_car_keys = set()

    # Counters
    updated_count = 0
    prepared_count = 0
    update_errors = 0
    prep_errors = 0
    skipped_duplicates = 0
    skipped_invalid = 0

    total_records = len(records)

    print(f"🚗 Starting Copart processing: {total_records} records")

    for index, lot in enumerate(records, start=1):

        try:
            sale_date = str(lot.get('Sale Date M/D/CY', '')).strip()

            if sale_date in ['0', '', 'nan']:
                skipped_invalid += 1
                continue

            lotNumber = normalize_copart_lot_number(lot.get('Lot number'))

            if lotNumber is None:
                skipped_invalid += 1
                continue

            print(f"Processing {lotNumber} ({index}/{total_records})")

            copartUnsold.append(lotNumber)

            # --------------------------------------------------
            # DATETIME
            # --------------------------------------------------

            local_date, coEpochTime = parse_copart_datetime(lot)

            if not local_date:
                skipped_invalid += 1
                continue

            # --------------------------------------------------
            # BASIC VALUES
            # --------------------------------------------------

            lot_url = get_lot_url(lotNumber)

            # Check whether this lot already exists
            currentLot = Car.objects.filter(
                lot_number=lot_url,
                auction='Copart'
            ).first()

            # --------------------------------------------------
            # COMMON FIELDS
            # --------------------------------------------------

            coMake = str(
                lot.get('Make', '')
            ).replace(" ", "-").lower()

            modelDetail = str(
                lot.get('Model Detail', '')
            )

            modelYear = (
                modelDetail
                .replace(" ", "-")
                .replace("/", "")
                .replace(".", "")
                .lower()
            )

            coYard = (
                f"{lot.get('Location state', '')} - "
                f"{lot.get('Location city', '')}"
            )

            coSlug = (
                f"{lot.get('Year')}-{coMake}-{modelYear}-"
                f"{coYard.replace(' ', '').replace('/', '').replace('&', '').replace('.', '').lower()}"
            )

            coImgH, coImgL = parse_images(
                lot.get('Image Thumbnail')
            )

            coBuyNow = to_number(
                lot.get('Buy-It-Now Price')
            )

            if coBuyNow == 0:
                coBuyNow = None

            coRunnDrive = {
                "Vehicle Starts": "ENGINE START PROGRAM",
                "Run & Drive Verified": "RUNS AND DRIVES"
            }.get(
                lot.get('Runs/Drives'),
                "ENHANCED VEHICLES"
            )

            coOdoCode = (
                "ACTUAL"
                if lot.get('Odometer Brand') == 'A'
                else "NOT ACTUAL"
            )

            # ==================================================
            # EXISTING CAR -> UPDATE
            # ==================================================

            if currentLot:

                try:
                    currentLot.hb = lot.get(
                        'High Bid =non-vix,Sealed=Vix'
                    )

                    currentLot.bnp = coBuyNow
                    currentLot.lcy = lot.get('Year')
                    currentLot.lmg = lot.get('Model Group')
                    currentLot.StockNumber = lotNumber
                    currentLot.slug = coSlug
                    currentLot.yn = coYard
                    currentLot.ad = local_date
                    currentLot.copartEpoch = coEpochTime
                    currentLot.lotSold = False

                    currentLot.skip_price_history = True
                    currentLot.save(fetch_data=False)

                    # Record the CSV's actual Copart HB/BNP values.
                    # Do not use currentBid here: this CSV update path
                    # updates hb and bnp, not the dynamic currentBid field.
                    try:
                        from cars.price_history import record_price_snapshot

                        record_price_snapshot(
                            car_id=currentLot.pk,
                            current_bid=currentLot.hb,
                            buy_now=currentLot.bnp,
                            sold=currentLot.lotSold,
                            source=CarPriceSnapshot.SOURCE_SCRAPER,
                        )
                    except Exception as snapshot_error:
                        print(
                            f"⚠️ PRICE SNAPSHOT ERROR {lotNumber}: "
                            f"{snapshot_error}"
                        )

                    updated_count += 1

                except Exception as e:

                    update_errors += 1

                    print(
                        f"❌ UPDATE ERROR {lotNumber}: {e}"
                    )

            # ==================================================
            # NEW CAR -> PREPARE FOR BULK INSERT
            # ==================================================

            else:

                try:

                    # Unique key used by your DB constraint:
                    # unique_car_per_auction_and_lot
                    car_key = (
                        'Copart',
                        lot_url
                    )

                    # Prevent duplicate rows inside this CSV
                    if car_key in new_car_keys:

                        skipped_duplicates += 1

                        print(
                            f"⚠️ DUPLICATE IN CSV - skipping {lotNumber}"
                        )

                        continue

                    new_car_keys.add(car_key)

                    new_cars.append(
                        Car(
                            lot_number=lot_url,
                            auction='Copart',
                            ess=lot.get('Sale Status'),
                            slug=coSlug,
                            lcy=lot.get('Year'),
                            lmg=lot.get('Model Group'),
                            vin=lot.get('VIN', ''),
                            bstl="PICKUP",
                            yn=coYard,
                            hb=lot.get(
                                'High Bid =non-vix,Sealed=Vix'
                            ),
                            lotSold=False,
                            lcd=coRunnDrive,
                            egn=lot.get('Engine', ''),
                            drv=lot.get('Drive', ''),
                            ad=local_date,
                            copartEpoch=coEpochTime,
                            orr=to_number(
                                lot.get('Odometer')
                            ),
                            ld=(
                                f"{lot.get('Year')} "
                                f"{coMake} "
                                f"{modelDetail}"
                            ).lower(),
                            hk=lot.get(
                                'Has Keys-Yes or No'
                            ),
                            bnp=coBuyNow,
                            imageH1=coImgH,
                            imageL1=coImgL,
                            seller=lot.get(
                                'Seller Name', ''
                            ),
                            dd=lot.get(
                                'Damage Description'
                            ),
                            sdd=lot.get(
                                'Secondary Damage'
                            ),
                            mkn=lot.get('Make'),
                            modelGroup=lot.get(
                                'Model Group'
                            ),
                            clr=lot.get('Color'),
                            ord=coOdoCode,
                            StockNumber=lotNumber
                        )
                    )

                    prepared_count += 1

                except Exception as e:

                    prep_errors += 1

                    print(
                        f"❌ PREP ERROR {lotNumber}: {e}"
                    )

        except Exception as e:

            print(
                f"❌ GENERAL ERROR processing row "
                f"{index}: {e}"
            )

            continue

    # ==========================================================
    # BULK INSERT
    # ==========================================================

    inserted_or_skipped = 0

    if new_cars:

        print(
            f"\n📦 Preparing bulk insert: "
            f"{len(new_cars)} unique new lots"
        )

        try:

            Car.objects.bulk_create(
                new_cars,
                batch_size=500,
                ignore_conflicts=True
            )

            inserted_or_skipped = len(new_cars)

            print(
                f"✅ BULK INSERT FINISHED: "
                f"{len(new_cars)} records processed"
            )

        except Exception as e:

            print(
                f"❌ BULK CREATE ERROR: {e}"
            )

            # --------------------------------------------------
            # FALLBACK
            # If PostgreSQL still rejects the bulk operation,
            # insert one-by-one so ONE bad record cannot stop
            # the rest.
            # --------------------------------------------------

            print(
                "⚠️ Starting one-by-one fallback insert..."
            )

            fallback_created = 0
            fallback_skipped = 0
            fallback_errors = 0

            for car in new_cars:

                try:

                    Car.objects.create(
                        lot_number=car.lot_number,
                        auction=car.auction,
                        ess=car.ess,
                        slug=car.slug,
                        lcy=car.lcy,
                        lmg=car.lmg,
                        vin=car.vin,
                        bstl=car.bstl,
                        yn=car.yn,
                        hb=car.hb,
                        lotSold=car.lotSold,
                        lcd=car.lcd,
                        egn=car.egn,
                        drv=car.drv,
                        ad=car.ad,
                        copartEpoch=car.copartEpoch,
                        orr=car.orr,
                        ld=car.ld,
                        hk=car.hk,
                        bnp=car.bnp,
                        imageH1=car.imageH1,
                        imageL1=car.imageL1,
                        seller=car.seller,
                        dd=car.dd,
                        sdd=car.sdd,
                        mkn=car.mkn,
                        modelGroup=car.modelGroup,
                        clr=car.clr,
                        ord=car.ord,
                        StockNumber=car.StockNumber
                    )

                    fallback_created += 1

                except Exception as e:

                    error_text = str(e)

                    if (
                        'unique_car_per_auction_and_lot'
                        in error_text
                        or 'duplicate key value'
                        in error_text
                    ):

                        fallback_skipped += 1

                        print(
                            f"⚠️ Already exists: "
                            f"{car.lot_number}"
                        )

                    else:

                        fallback_errors += 1

                        print(
                            f"❌ INSERT ERROR "
                            f"{car.lot_number}: {e}"
                        )

            print(
                f"📊 FALLBACK RESULT: "
                f"created={fallback_created}, "
                f"duplicates={fallback_skipped}, "
                f"errors={fallback_errors}"
            )

    else:

        print(
            "ℹ️ No new Copart lots to insert."
        )

    # ==========================================================
    # ==========================================================
    # PRICE HISTORY FOR NEW / CONFLICTED COPART LOTS
    # ==========================================================

    snapshot_created = 0
    snapshot_unchanged = 0
    snapshot_skipped_no_price = 0
    snapshot_errors = 0

    if new_cars:

        try:
            from cars.price_history import _money

            lot_numbers = [
                car.lot_number
                for car in new_cars
                if car.lot_number
            ]

            db_cars = list(
                Car.objects.filter(
                    auction="Copart",
                    lot_number__in=lot_numbers
                )
            )

            if db_cars:

                car_ids = [car.pk for car in db_cars]

                latest_snapshots = (
                    CarPriceSnapshot.objects
                    .filter(car_id__in=car_ids)
                    .order_by(
                        "car_id",
                        "-recorded_at",
                        "-id"
                    )
                    .distinct("car_id")
                )

                latest_by_car_id = {
                    snapshot.car_id: snapshot
                    for snapshot in latest_snapshots
                }

                snapshots_to_create = []

                for car in db_cars:

                    try:
                        # CSV HB/BNP are authoritative here.
                        current_bid = _money(car.hb)
                        buy_now = _money(car.bnp)
                        sold = bool(car.lotSold)

                        if current_bid is None and buy_now is None:
                            snapshot_skipped_no_price += 1
                            continue

                        latest = latest_by_car_id.get(car.pk)

                        if latest is not None:
                            if (
                                latest.current_bid == current_bid
                                and latest.buy_now == buy_now
                                and latest.sold == sold
                            ):
                                snapshot_unchanged += 1
                                continue

                        snapshots_to_create.append(
                            CarPriceSnapshot(
                                car_id=car.pk,
                                current_bid=current_bid,
                                buy_now=buy_now,
                                sold=sold,
                                source=CarPriceSnapshot.SOURCE_SCRAPER,
                            )
                        )

                    except Exception as e:

                        snapshot_errors += 1

                        print(
                            f"⚠️ SNAPSHOT PREP ERROR "
                            f"{car.lot_number}: {e}"
                        )

                if snapshots_to_create:

                    CarPriceSnapshot.objects.bulk_create(
                        snapshots_to_create,
                        batch_size=1000
                    )

                    snapshot_created = len(snapshots_to_create)

            print(
                f"📈 CSV PRICE HISTORY: "
                f"created={snapshot_created}, "
                f"unchanged={snapshot_unchanged}, "
                f"no_price={snapshot_skipped_no_price}, "
                f"errors={snapshot_errors}"
            )

        except Exception as e:

            print(
                f"❌ CSV PRICE HISTORY ERROR: {e}"
            )

    # ==========================================================

    # SUMMARY
    # ==========================================================

    print("\n" + "=" * 60)
    print("COPART PROCESSING SUMMARY")
    print("=" * 60)

    print(
        f"📄 CSV records:        {total_records}"
    )

    print(
        f"🔄 Updated:             {updated_count}"
    )

    print(
        f"🆕 Prepared new:        {prepared_count}"
    )

    print(
        f"⚠️ CSV duplicates:      {skipped_duplicates}"
    )

    print(
        f"⚠️ Invalid/skipped:     {skipped_invalid}"
    )

    print(
        f"❌ Update errors:       {update_errors}"
    )

    print(
        f"❌ Preparation errors:  {prep_errors}"
    )

    print("=" * 60)

    # ==========================================================
    # MARK MISSING CARS AS SOLD
    # ==========================================================

    print(
        "\n🔎 Checking Copart cars missing from current CSV..."
    )

    try:

        copartDelSold(copartUnsold)

        print(
            "✅ copartDelSold() completed"
        )

    except Exception as e:

        print(
            f"❌ copartDelSold ERROR: {e}"
        )

    print(
        "\n✅ Copart processing finished."
    )



data = {'authKey':'YPYU91EI'}

head = {"Cookie": "ConstructorioID_client_id=4d0e6b36-8491-48d2-8b6c-5b89694f0461; OAID=35edd73da2b263e0b872fa9e9d5ae46d; urc=prsja91k; dkw9qlkz=pF9wlxTnsPOnFgqo3bmw; _fbp=fb.1.1719330414478.431233151940068903; g2app.username=sss%40gmail.com; fs_uid=#o-1YQSMD-na1#f1a32167-1c67-40b2-aadd-abe4c4ba086f:886db942-1732-4554-a6d3-54ddcca19f8b:1726861231639::8#b3f54278#/1750704800; _ga_VGLHM5HD8N=GS1.1.1727376368.1.0.1727376368.0.0.0; QuantumMetricUserID=ef17eb157f3dc06d460cb69497a5dc19; anonymousCrmId=89fbe415-0a8d-4254-bd2e-0ccdfe094fdd; lhnContact=6c2199cf-da64-4f09-9e3a-fe336d8e9847-22724-TO6tbjJ; lhnContact=6c2199cf-da64-4f09-9e3a-fe336d8e9847-22724-TO6tbjJ; _gcl_au=1.1.1388752211.1734885945; _gid=GA1.2.1556183211.1737471815; lhnStorageType=cookie; classicSearchResultsView=false; g2app.search-table-rows=20; ghac=awe58g9i4oidfg33; visid_incap_242093=AX5vjSYoSiS6S6+9G+t23CtkeGYAAAAAjkIPAAAAAACAav65ASn+RZ/z5yh5TUlbVTXkJA9EkyI+; g2usersessionid=09aae8d0376104ede2085375a0faf59e; nlbi_242093=/1HlabWdr1356xwqie/jegAAAABKcWcIO2Z9iBKdFz0QaD++; incap_ses_184_242093=MKGmFYqkgC7ecgE/J7ONAsP8mGcAAAAAJ8tT6A4h6X0ivUHS0WXHvw==; userLang=en; timezone=Africa%2FTripoli; _clck=w69q67%7C2%7Cfsy%7C1%7C1635; QuantumMetricSessionID=6e5e2ec1a34be5469f3e524bc00b165b; OAGEO=LY%7CTarabulus%7CTagiura%7CLV-3477%7C32.88167%7C13.35056%7C%7C092%7C%7CLibya+Telecom+%26+Technology%7CDSL; usersessionid=a464acc53ef4b4804afa8864eaa2ad5e; __gads=ID=81940a0fe9e3d726:T=1719232934:RT=1738079432:S=ALNI_MY9BJUV3E1WmhsS5yQZbFRvCBtW1g; __gpi=UID=00000e592ed726d0:T=1719232934:RT=1738079432:S=ALNI_MYIp4qni0sRaUWIg-GOskQVcjDblA; __eoi=ID=e362b7ab5025bb23:T=1734886129:RT=1738079432:S=AA-AfjZwALF-1ivP92m_LfRxTmE-; lhnJWT=eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJhdWQiOiJ2aXNpdG9yIiwiZG9tYWluIjoiIiwiZXhwIjoxNzM4MTY1ODMzLCJpYXQiOjE3MzgwNzk0MzMsImlzcyI6eyJhcHAiOiJqc19zZGsiLCJjbGllbnQiOjIyNzI0LCJjbGllbnRfbGV2ZWwiOiJiYXNpYyIsImxobnhfZmVhdHVyZXMiOltdLCJ2aXNpdG9yX3RyYWNraW5nIjp0cnVlfSwianRpIjoiNmMyMTk5Y2YtZGE2NC00ZjA5LTllM2EtZmUzMzZkOGU5ODQ3IiwicmVzb3VyY2UiOnsiaWQiOiI2YzIxOTljZi1kYTY0LTRmMDktOWUzYS1mZTMzNmQ4ZTk4NDctMjI3MjQtVE82dGJqSiIsInR5cGUiOiJFbGl4aXIuTGhuRGIuTW9kZWwuQ29yZS5WaXNpdG9yIn19.DTExbCylTAVV2sH2wZN4mHDoF8OQsvV14cj5uljrVsI; lhnJWT=eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJhdWQiOiJ2aXNpdG9yIiwiZG9tYWluIjoiIiwiZXhwIjoxNzM4MTY1ODMzLCJpYXQiOjE3MzgwNzk0MzMsImlzcyI6eyJhcHAiOiJqc19zZGsiLCJjbGllbnQiOjIyNzI0LCJjbGllbnRfbGV2ZWwiOiJiYXNpYyIsImxobnhfZmVhdHVyZXMiOltdLCJ2aXNpdG9yX3RyYWNraW5nIjp0cnVlfSwianRpIjoiNmMyMTk5Y2YtZGE2NC00ZjA5LTllM2EtZmUzMzZkOGU5ODQ3IiwicmVzb3VyY2UiOnsiaWQiOiI2YzIxOTljZi1kYTY0LTRmMDktOWUzYS1mZTMzNmQ4ZTk4NDctMjI3MjQtVE82dGJqSiIsInR5cGUiOiJFbGl4aXIuTGhuRGIuTW9kZWwuQ29yZS5WaXNpdG9yIn19.DTExbCylTAVV2sH2wZN4mHDoF8OQsvV14cj5uljrVsI; lhnRefresh=ae26ef76-5e4e-4b75-bcb3-5d55d0e6c0d1; lhnRefresh=ae26ef76-5e4e-4b75-bcb3-5d55d0e6c0d1; G2JSESSIONID=E14315E52FE9828CB2356C65EA29A887-n1; C2BID=434963; userCategory=LIM; g2app.logged-in-member-name=Abdulsalam%20Alzarouq; auctionWebClient=434963-UX386071YSH5TD7H; crmid=89fbe415-0a8d-4254-bd2e-0ccdfe094fdd; b_ihv=true; devDet=touchWeb; OptanonConsent=isGpcEnabled=0&datestamp=Tue+Jan+28+2025+18%3A33%3A52+GMT%2B0200+(Eastern+European+Standard+Time)&version=202403.1.0&browserGpcFlag=0&isIABGlobal=false&hosts=&consentId=7e2060d1-6013-4571-9850-5003291179e6&interactionCount=1&isAnonUser=1&landingPath=NotLandingPage&groups=C0001%3A1%2CC0002%3A1%2CC0003%3A1%2CC0004%3A1%2CC0005%3A1&AwaitingReconsent=false; copartTimezonePref=%7B%22displayStr%22%3A%22GMT%2B2%22%2C%22offset%22%3A2%2C%22dst%22%3Afalse%2C%22windowsTz%22%3A%22Africa%2FTripoli%22%7D; _ga=GA1.2.140529270.1719173932; FCNEC=%5B%5B%22AKsRol_iBqsuh-DaYOiZCeIEb1G9JfvZotXnpiqr5IZdOTZiKHgcH5zJrcMEliDsCmQiHJYutKPOtb37t4l6L7C3ILOCa3kAvD4lh322-qOZ6o3tAQIEb7MbFu0Y4-gm1TAo49RGIN1yXxG_pY-t87BhG1th88Zm3A%3D%3D%22%5D%5D; _uetsid=e3307840d80811ef99a20dd992162d6c; _uetvid=d1de98c0319d11ef97a961a0ee31058b; nlbi_242093_2147483392=DwPfYTEE7jX/vVGuie/jegAAAADBAt4X3LOUUUx0CTZ4/OMJ; reese84=3:1Msx6iCkZDYTWXA+0Aa/Gg==:ZWr2VVhmgiesxIwud9GK6jWZMWJojLzCa84JiTgnhGDfJoKnabbojOtdn0zb7FAusRIIzeNYrQPDhpE1Jj45Dl6S9vbWfnXfOaZv118p2UhCLYbCgVftmi3EQ+sSDQxtwYKL9Uc3Na5mlC4HiKHGBoiz6zEqU5rDmIQfjPDiSB6/nLr0X9i0wiCmDZFyMJK4VHfI+7MqFAwaUwWGflkwTG5nZWugB37ziuCeP/oL3TqL9rK/vRtIzr7H2fb+4P3a6pQ2WtEHPwGoi5kUxfD2mSJ8eCpB17O7h18nwW/uMwsjKSBzzR7N/+OCWiKxQytMoqTvlVaVwrVHkG5Qw5dY+xqtTwOOk8aZJFzA8xAUtlB/E8DkmSzq3MmD05xgc0apt/GxaShrHVhfvbT4br31MfYCP3KkkXACMTFfda+jbJI2UySX4DTx2TwA83UlHswa0efTAMiipsLBHfNaiqChMdYR3as4XwT5LpUau8y4Rtw=:W+VdqCW48uejtiBXMFZrst9dBHp+DL5YDbMTelQ5EyQ=; _clsk=4hjfqr%7C1738082807577%7C7%7C0%7Cq.clarity.ms%2Fcollect; _gat_UA-90930613-6=1; _ga_VMJJLGQLHF=GS1.1.1738079430.558.1.1738082814.60.0.0",
"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"}

url = "https://inventory.copart.io/FTPLSTDM/salesdata.cgi?authKey=YPYU91EI"

file_name = int(time.time())
max_retries = 5
download_ok = False

for attempt in range(1, max_retries + 1):
    req = None
    temp_file = f"{file_name}.csv.part"

    try:
        print(f"Downloading Copart CSV (attempt {attempt}/{max_retries})...")

        req = requests.get(
            url,
            headers=head,
            json=data,
            stream=True,
            timeout=(30, 300)
        )

        if req.status_code != 200:
            print(f"❌ HTTP ERROR: {req.status_code}")
            req.close()
            break

        total = int(req.headers.get("Content-Length", 0))
        downloaded = 0

        with open(temp_file, "wb") as f:
            for chunk in req.iter_content(chunk_size=1024 * 1024):
                if chunk:
                    f.write(chunk)
                    downloaded += len(chunk)

        req.close()

        # If the server supplied Content-Length, verify the complete file.
        if total and downloaded != total:
            raise IOError(
                f"Incomplete download: {downloaded} bytes received, "
                f"{total - downloaded} bytes missing"
            )

        final_file = f"{file_name}.csv"
        Path(temp_file).rename(final_file)

        print(
            f"✅ CSV download complete: {final_file} "
            f"({downloaded / 1024 / 1024:.2f} MB)"
        )

        download_ok = True
        copartScript()
        break

    except Exception as e:
        if req is not None:
            try:
                req.close()
            except Exception:
                pass

        print(f"❌ DOWNLOAD ERROR attempt {attempt}/{max_retries}: {e}")

        try:
            Path(temp_file).unlink(missing_ok=True)
        except Exception:
            pass

        if attempt < max_retries:
            wait = attempt * 10
            print(f"⏳ Retrying in {wait} seconds...")
            time.sleep(wait)
        else:
            print("❌ All CSV download attempts failed.")
    # copartImagesAdder()
    print(f"A sleep ZZZZ!!! since {file_name}")
    # time.sleep(20000)
else:
    print("Err")
    pass
req.close()



