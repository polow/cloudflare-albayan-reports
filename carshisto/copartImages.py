import os, django
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "carshisto.settings")
django.setup()
from cars.models import Car
import pandas as pd
from cars.utils import updateAuctionInfo
from django.core.exceptions import ObjectDoesNotExist
import time,calendar, requests
from cars.utils import getbodyApi
import pytz
from zoneinfo import ZoneInfo
from datetime import datetime, timezone




# ----------------------------------

# cars = Car.objects.filter(auction="Copart",imageL2=None).order_by('-created_at')[:10000]

# total = len(cars)

# for car in cars:
#     total = total - 1
#     try:
#         print(f"{total} Left current lot {car.lot_number} ID [{car.id}] ")
#     # if not car.imageH2 and not car.imageL2:
#         car.save()
#         # else:
#         #     print(f"{car.lot_number} Exists !!")
#         #     pass
#     except:
#         print(f"Error ------------------  {car.lot_number}")
#         time.sleep(5)
#         pass
    
# ----------------------------------


# import os, django
# os.environ.setdefault("DJANGO_SETTINGS_MODULE", "carshisto.settings")
# django.setup()


# from cars.models import Car
# from cars.utils import updateAuctionInfo
# from django.core.exceptions import ObjectDoesNotExist


# import time
# import requests


# now = datetime.today()
# lots = Car.objects.filter(auction="Copart",ad__gte=now).order_by('-pk')

# total = len(lots)


# for x in lots:
#     # time.sleep(10)
#     total = int(total) - 1
#     try:
#         print(f"Total {total} lot Number {x}")
#         x.save()
#     except:
#         pass


# ----------------------------------
# IAAI SCRIPT

# def iaaiExtractor():
#     time.sleep(6)
#     try:
#         url = "http://127.0.0.1:8000/admin/cars/car/add/"

#         file = open("./iaailots.txt","r")
#         for line in file:
#             fields = line.split(",")
#             totLost = len(fields)
#             for lot in fields:
#                 print(lot)
#                 totLost = totLost - 1
#                 lotExist = Car.objects.filter(lot_number=f'https://www.iaai.com/VehicleDetail/{lot}~US').exists()
#                 try:
#                     if not lotExist:
#                         print(f"Lot not found, {totLost} LEFT!!")
#                         head = {
#                         "Cookie": "pga4_session=126a1e51-f48d-4d2f-a861-8819371b3335!xEPoVRRHv43P0HU1fzf340up3l6Gz8FoLfV23b4FDqc=; csrftoken=ByPJu9PPpGHCTbzExwFypBq1lWrHcrxY; sessionid=00m1ke2pupzpiqz3odf8joqvqxb0nfrn",
#                         "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
#                         }
#                         data = {"csrfmiddlewaretoken": "huTno83VxAI0Pd69k0361ZwuN42iL2PZISyWI7IAM6fsyevDHmyugqMlYQjPNjcN",
#                                 "vin": "",
#                                 "lot_number": f"https://www.iaai.com/VehicleDetail/{lot}~US",
#                                 "_save": "Save"}
#                         try:
#                             r = requests.post(url, headers=head, data=data)
#                             print(lot)
#                             print(r.status_code)
#                             print(r.reason)
#                             r.close()
#                         except:
#                             print("Error")
#                             pass
#                     else:
#                         print(f"Lot exists {lot} pass!!")
#                         # saveLot = Car.objects.get(lot_number=f'https://www.iaai.com/VehicleDetail/{lot}~US')
#                         # saveLot.save()
                        
#                 except:
#                     print("Error copartImages 106")
#                     pass

#             lotsToDel = Car.objects.filter(lot_number__startswith='https://www.iaai.com',vin=None)
#             lotsReset = Car.objects.filter(auction='Iaai',lotSold=False)
#             # lotsReset = Car.objects.filter(auction='Iaai',lotSold=False).update(lotSold=True)

#             print('Deleting Lots ..')

#             for lot in lotsToDel:
#                 lot.delete()


#             for lot in fields:
#                 Car.objects.filter(lot_number=f'https://www.iaai.com/VehicleDetail/{lot}~US').update(lotSold=False)

#             # for x in lotsReset:
#             #     if int(x.lot_number[35:43]) not in fields:
#             #         print(f'Setting {x} to Sold')
#             #         Car.objects.filter(lot_number=x.lot_number).update(lotSold=True)
#     except:
#         print('copartImages.py Error')
#         pass
# iaaiExtractor()
# --------- -------------------------
# if x[36:43] no in
# if x[36:43] no in lotNumber:

# iaai_scraper.py
import os
import django
import requests
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import math

# --- Setup Django ORM ---
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "yourproject.settings")  # change to your settings path
django.setup()

from cars.models import Car  # import after django.setup()
from bs4 import BeautifulSoup
import urllib.parse

import requests
from bs4 import BeautifulSoup
import urllib.parse
from pathlib import Path
# from concurrent.futures import ThreadPoolExecutor

# >>>>>>>>>>>>>>>>>>>>

# from concurrent.futures import ThreadPoolExecutor
# from django.db import IntegrityError, transaction
# from cars.models import Car  # adjust import to your app
# import os
# import threading

# URL_FILE = "loc_urls.txt"
# MAX_THREADS = 1
# BATCH_WRITE = 10  # how often to update files

# lock = threading.Lock()  # to safely update files across threads

# # ---- Read URLs safely ----
# with open(URL_FILE, "r", encoding="utf-8") as f:
#     urls = [line.strip() for line in f if line.strip()]

# processed = set()
# urls_to_keep = urls.copy()  # initially keep all

# # ---- Worker function ----
# def process_url(url):
#     global urls_to_keep

#     try:
#         with transaction.atomic():
#             car, created = Car.objects.get_or_create(lot_number=url)
#             if created:
#                 print(f"✅ Created: {url}")
#             else:
#                 print(f"♻️ Already exists in DB: {url}")
#     except IntegrityError as e:
#         print(f"❌ IntegrityError for {url}: {e}")
#         return  # skip removing URL from list

#     # Mark as processed
#     processed.add(url)

#     # Safely remove URL from the source list and update file every BATCH_WRITE URLs
#     with lock:
#         if url in urls_to_keep:
#             urls_to_keep.remove(url)

#         if len(processed) % BATCH_WRITE == 0:
#             with open(URL_FILE, "w", encoding="utf-8") as f:
#                 f.write("\n".join(urls_to_keep) + "\n")

# # ---- Multithreading ----
# with ThreadPoolExecutor(max_workers=MAX_THREADS) as executor:
#     executor.map(process_url, urls)

# # ---- Final write to make sure all remaining URLs are saved ----
# with open(URL_FILE, "w", encoding="utf-8") as f:
#     f.write("\n".join(urls_to_keep) + "\n")

# print(f"\n🎯 All URLs processed. Total successful: {len(processed)}")


# <<<<<<<<<<<<<<<


# ---- Read lot IDs safely from comma-separated line ----
with open("iaailots.txt", "r") as f:
    content = f.read()
    lot_ids = [id_.strip() for id_ in content.split(',') if id_.strip()]

# ---- Worker function ----
def process_url(lot_id):
    url = f"https://www.iaai.com/vehicledetail/{lot_id}~US"
    print(url)
    car, created = Car.objects.get_or_create(lot_number=url)
    if not created:
        car.save()  # update existing entry
        print(f"Updated: {lot_id}")
    else:
        print(f"Created: {lot_id}")

# ---- Multithreading ----
MAX_THREADS = 1  # Change as needed
with ThreadPoolExecutor(max_workers=MAX_THREADS) as executor:
    executor.map(process_url, lot_ids)




# import requests
# import xml.etree.ElementTree as ET



# headx = {
#     'Cookie': 'optimizelyEndUserId=oeu1719232931375r0.9991207467823875; _sfid_4446={%22anonymousId%22:%226d524137bb5a6ace%22%2C%22consents%22:[]}; MVCountry=US; FPID=FPID2.2.%2FyOzAhnEEQ6SBUVM0GxwbfcsZPcD9eUl9UpzR%2FRU%2Fo4%3D.1719850011; _fbp=fb.1.1719850021845.85777321835244376; _au_1d=AU1D-0100-001719850411-DA5WEX1G-IUL8; _evga_4ff5={%22uuid%22:%226d524137bb5a6ace%22%2C%22puid%22:%22w3B9hj2bFhIVNKyKUbunD2g65MKW7vfdL_D2CToVCW1GLkJr53fm8WkCHemyGy5ARyNKKU8QwjU0zgQM1mOcHMx2iCtUvFSSfilSGSmncH7ODYjU5hCncCAOIgimb7XaOAGOLySuFUCWfi9PxMxjUg%22%2C%22affinityId%22:%220Of%22}; MyStocksOnly94ce3803-0a7a-42f5-830a-ac8ff84379e1=False; ShowSmartBidOnly94ce3803-0a7a-42f5-830a-ac8ff84379e1=False; MVWhoCanBid94ce3803-0a7a-42f5-830a-ac8ff84379e1=; MVAuctionDate94ce3803-0a7a-42f5-830a-ac8ff84379e1=4; MVBranches94ce3803-0a7a-42f5-830a-ac8ff84379e1=; MVMarket94ce3803-0a7a-42f5-830a-ac8ff84379e1=United%20States; MVPageSize94ce3803-0a7a-42f5-830a-ac8ff84379e1=100; PreviousSortLostVehicles=lostvehicles%3Furl%3DvSMGHF%2FWg9RyiXzAwydYftwvspHN1p8V2lb8pNLsjzj6PWStHlyTf1CDJgG4Qs1T; BVBisStatus94ce3803-0a7a-42f5-830a-ac8ff84379e1=3; MVBidActivity94ce3803-0a7a-42f5-830a-ac8ff84379e1=7; optimizelySession=0; _cc_id=74229790213ec2c0441b7c064f92e95c; _clck=1jvpi73%7C2%7Cfuk%7C0%7C1643; visid_incap_2831011=sSO0uxR0QySoFCvUhd6IHkl56GcAAAAAQUIPAAAAAAAhmt+eKLz6mKIOMQ7NRIt4; MVSort94ce3803-0a7a-42f5-830a-ac8ff84379e1=AuctionDateTime%2BFalse; connectId={"ttl":86400000,"lastUsed":1745696224888,"lastSynced":1745696224888}; FCNEC=%5B%5B%22AKsRol_mNL-CBMLvUTdssPWigEQz0n3SqiU90ppBVmrt4EeP13CBny5DKJ_F_fW5d0OgXmVxgGSwB7gmb8KhQXXAptKdUVe0rEQ9vqjKoUVZ3iXTNDFzegU1toSKsAmUiDBlnnJU2Tpff20ic46_avzAN4rn7j-HUw%3D%3D%22%5D%5D; cto_bidid=fXxRZl8xZGpMcXVieTRTTzZFa1dJNFM5cG5valljenMzSnpTbW5VRXI2T05lMXNndnRVbzVCN1V1d1BHdFhSQk01VXhDbDNYdE03S0M4OU42Njg4dVZQJTJGb1J1JTJGNFEwb3N3YyUyQlk3bExWek1zQVpCYyUzRA; _gtmeec=eyJlbSI6ImE2YWY1Njc4Y2UyY2M4N2RlMGY0NjkzYjc2MzEzYzY2YjNkZjZmODY0OTFiZmNhYWMxZTdiOTA3MTA5YTkzZTciLCJleHRlcm5hbF9pZCI6IjE1ODhjZmUzYzE2YzcwOGRjY2NiZjQ4NWUzMmFjN2MzZWVkYTc3YTAwNWYzOWU5MDZhODFjMmY5ZTRhMDI0OWIifQ%3D%3D; FPAU=1.1.377911623.1752429554; visid_incap_2807936=fnSmCjAsQJCcrc5W0dVoVgeJh2gAAAAAQUIPAAAAAAB7VZJv8rC4XQEdXPYwbAp0; visid_incap_2831003=KDyW+Bz/QnOcZWGqryUBFQuJh2gAAAAAQUIPAAAAAAASIhi4j0aXdgD5++qcBb9Z; LAST_INVITATION_VIEW=1753880971045; DECLINED_DATE=1753881007490; visid_incap_2828227=pyfF/rCqT2CGqMDExKvQ8LEbimgAAAAAQUIPAAAAAAAqqG9XDxhogM/Kwd5AsCCj; TimeZoneMapID=120; IAAITrackingCookie=c480dee4-ceaa-4ecb-ac6d-647dda6e955f; nlbi_2807936=CdV6LgV7g1vxkjDSxRLPjgAAAAAMH1S8fUNwlB39d89oduYM; nlbi_2831003=oETWf/5ua0fyEfaf4T3pMgAAAAAs/6RWWkvwUuKAwyOv4X1X; incap_ses_416_2831003=OjX+Y145xzHLvoEM6u3FBf71mWgAAAAA0B1zQ7PMMw29gwphNSmsKQ==; facebook_email=albayanunitedco@gmail.com; .AspNet.Cookies=chunks-2; nlbi_2828227=1FxOLNFyqH+rTQVDhLBrbgAAAAB/oWoxIpROPj38z8dAuxW5; incap_ses_416_2828227=/27iEfJlyAfv+oEM6u3FBS/2mWgAAAAAnaVQsng1F6iQW+JEoKwxuA==; URLInjection=; incap_ses_416_2807936=2VTbEjB50Surk8wM6u3FBRo3mmgAAAAAE2JXY/Xt/z8lmdNN1MOlOw==; _switch_session_id=46faa9a9-7a6b-43a2-aa15-3b08954b103e; .AspNetCore.Antiforgery.Q7Ul_3t76s0=CfDJ8EK8XbbmplFNojwe0nUUA6ld8cA0rcMixQ1yBtUMkwMg-1rzi-xhdrtVC064nOq6xSM4rMKdXSWrASZHU5NPQNtybztDHBy8OSZr1Hxh7mEgS7G5OvzZ0S71hVWMZZtSB3mQL4H0cfHU-dNl7D2BSno; SearchZipCode=; LanguageCode=; _ga=GA1.1.1767748053.1719850011; ZipCode=; URI=WTs%252bKu%252bNhqcUeT8MjuoCpckVN9B0LelWWaffnv8%252b5yo%253d; X-Forwarded-For_IpAddress=41.254.69.114%2C%20198.143.49.18%3A57700; BrokerPopupIPAddress=704529778-41.254.69.114-704529778; BrokerPopupCountryCode=LY; .AspNetCore.Mvc.CookieTempDataProviderC1=CfDJ8EK8XbbmplFNojwe0nUUA6kGIte7Jjs8guyMcOwYBX7SzbeTQfCts0OPWakTdJKjHyLLYOd82zofs_owuKJ02V_iSeVr7XZccE4oMNHjQpIjrNcCRJmfX0RQPBB-8pMyBW0veIKs9ZplhOsFKhLnFx7lLjTydOGn2tOfUUhnuL7ThWTlXuG5p2hTPKh-Dbqvf2jXqdrbrOmtTBWt1U8N1rapYHIVeVBGorfreUAqNjkOdMis2jPcXROrS9mJmQ1Vu0cPU8GR9zNjJ3ghT7qobgluoSw6l2Vlo9d5H9fif4mF6AjrKLAhfIkKq0olpsqHoVraYhDvlWbBduuTKrIOiAbxOvn7T4J9BkWeABHOjKr3sgw94KUL5TtmN2FYbqneqcoVZ1QAO5SuLW9YhSJR6LOOnpdknq1j82-kdtUnpQzZU4eEu-3aDQlZu1vmygRCFc1h8iJstSW2TXrc6mu75iQ-sXEioNQtKVPaV-FYMLkYgRiwh17eAS18CJRx-ZPx6jqAyLGGvZF4PtE5sw96VfqSwHn8-Q8PrgCXjeZJ0uXJActX_1q1KTnSLS5GpW5YJ0RqATuWEdyKSrYrWLMYsaeZa2VXkOSPSmjoj2gGzi_u6MsTOVf8Z5Ak46Mh-4Kwnh0DVJDk_J-fCh9qbqJuncf7Ap0CKznXBJVKYRaDsZpu81YuUNTMzLWtE5ylLWcKutcqPs4yMGJbTxxYkm1ZrygJ6I9N56Y1pmO1xf7oLdriPpmAD43YI3u3EL2B1LlIMuvDakUrnhVIbW7MSCtvm-cIOKjW-oqpvn15HZ3Mdqluwj2bZlVCXiJN0Q4OiGlFEFjvophjZAWEeHGf6JB2yb9bia8Vu6VOb1KtRWS4sWSrQk61FOCQ3bN6xTXt0vJxRPT-i-GEuyCO4EGTxEYWUsyWKy7RfLCTk75TfVfnhHiwmTqh8XJs24N91wEd19oFecUPq5bqWjwchOrQB6C_yS41gvs4e17G_VTwXuNkEXHRpRXiiR01NEvIzELq1N2DF6labaqNZ9K2Po4MaHYJiOEDAyOVDrSQ5Vion2rPYvCtJPLTOsHNVZjmvkLdAJe57Stu1KHFlIdv1tOM0A2n3Nov_V8gGheiZ72DUwQ-lNgK44Fy23txu8F9ahVt2TMXNU6sLiGjeWy-uJZZP0yu4nYBRZ9c3rLkdIcu572GPZtv4bSJ5VESBY_8-33iNLTyAd2r5lcEtWhd_lCDF53S3YT1MQQUUhZOx74D7VYHmGZkybGy2bqXM159XykuEUCyAetB00RcdwhnQ2ojtjyU6JZkJ3bk0ZKSNoVRC9qFGbtm3TwqqA3Bk4F_HVydpVWMq1AKhSUa2GGR_F_BnXDo40esY9vAE8cJujJ1miPLMI-JI_9IbsZJpLH9S-NhXcBsRhRCz1Fj6L0YDTdZgdxko7po9vVpjTxQ1gO1auLOLswvmklBTt-vf8YIVlgJqnec8_48ZaaMH9Akql6EEZMmWnFle3mv_o82_qNPYtAvTC6lHpoTy3MZ3yRQec1-e_k1wVnOElUnM5YTs8SNfUz4d-mjr_sPH1TUt4sPC3Qn_QGWOIIHM57RgNzkGUjavoZ8dvRqS69mHAoeABKrrAECDgcrby9CMZtpjoguhQjvf89wvl3PFT9sG_XAQTtR2T3RDUsxSibhXBvhaXZt9ePkvtOobXzkxGUXA8rcwgmyBewmw6Djgflc0KVSDtOWaEgCkSyUT52BjsrPfNZ0DDOBM85d4XtdWWXCpQSq0kMBX4iCA89z933JrBkL6v4YdpCedn9eJ9xyVB0A8l-YKr_kMsnD61kovJ1H2rac4ze9dSRLDT_xyhjoto545OWyOIMYNzm6_4yAgMIIzhu-sII6n6vwtWpOIDgcaME_ts5o9K2cY64G5WPz16vflRmmNTPuCjQ-R-6j_sqeE8Bvg1fK_Unv3wk7WLtqlM-D_M07g3aY3prWD_gy8Aso57lTvcpTNuqMGdPxX9lk8exwzC8aopsW6GiRuVaHxA2LFWCgBUCU5K5-shSIq0ryGMNlFIahvbwGEnVGHcDtyCWxadhMHc9mxxUnV4wwkQJ3YMYbPzt2tJ9xj8VaIyKyhAzsAaj4kuhWiJFH5p-aTlClG05cx0WjFuBrRAE7Legt_6MObq561HvFmlWmTSRfHzqhKB7N3l3EkcorKMbckYR2kgPNQtam673y3bKl4yWh5yn2Co6kXI9B1qrYVxqcCvjt-qKzPtEL0eRg2YADOL1EK0mOXMue43ct7ZdlRA2wsswnJFa683r-ceua0ybphzmmQbxCEn1vmWTvny_jwLjQIxKdjk0C5rEJQbAbkc6kO-eQvMYI-obT_LZ9Hq1HimnXgBbi8THbc5lcksGmpF2HVC2oDmJdFsRFG6CI8UPhRd_TFHcxRf5i3PmKJmZM-jBNxb4QoX5xWmhrgyE7ox7Qv42W80X059LvMa3dljVKfFRmzZEZuRBp2AqtWTP8o9q6la3xeMNXRYns-gBrpVQQFX6G_DB1yayiGduJPhcC67LK3b5GfQZ0mqNCKVYAJfZu_X8LOoNrAPsmIORvOy9cbpZ73oI5ytHtMkkPvyjcY8GdSNPUNcwlKJc0UadjRI5XYoFSX5hlTGhhe2VFB2PAHYo6zoGsyhNil-dBbadeX0gDsU9eZT2-BRC_HsjRH3kAYG8BZU8YzlX2KgPppmWeew_1b2vDUU_SyIQan2cOXjfHckZ6pB54ChoQBlrB-o90f2RQ9XOGR6r5tpOuytG7oKsmzAWLZ-Ye4G8Jui4o04rQVFnYxTFTwzT8aucPfYt2hKh1HWheTTHNuhLTD5hzWuQ9IhZ6c5vaTufkfupo8rcaNJOEs_XLKa-wh--cvehNRu5QLsUcIfN3iLqtTrqX8dOJ7d7ViDhQzjFfIceaod_SLENHtQ2EKIoPk-OUMsOiCV-dc0USC6Tn0f6Ry3VDfnLa0827FbyFQKucA7hzWHyZ5-EaKvRXM_-ELwv3V6LmW1EsScLGQAp7HV3YOi6s99QpTPOyN4TViz-x5eCD5RkdevBhn-mc5V5qjxRM24txt5zPVK_2E9r0jZg1VJXKKXYp85NfabvkjN018J-SQALuIBHmCU1dSq5TeYMSka0sfi2rYExPRKDumJrB5ZrxKJl6mZSwYG0PMTi1Y-m5E2PyoN053f5jfXQg_1jfdhzwrjfIgNU4rPVR_t2TcGZ2bOQmjyS3FBwu3LjeHwfJ3uffQK8Bnh72wJRZv-w7o_p2rWDmXX7n9_-95b1ddiLGf4Wnq0TblUd430QoI0nXnhUp3MFfgC7LeGZ7TkXX_tOlFf6H9Ge_4WcJgUBJZRECyczt0HgyfRym2JOYllip2zMQ0uc_q3N2gfFkwBkIVAvXGUeyV_kh95vKCLqeI0v45nw3Wem9Ln9rhjW2VK316pLxOMf7X8ALPvDu92C6HAyjUHpGZL7s2LzZey5T-V3OcSmyFIpQIpJJvz58B7L82wN5baSnLGMB7PcFbw9fq703-YCMzAlUQ0yvjxXNT7b_z7fvBSBXwbWy--sxA5XLKsbSSxLcHRC3LjgDdB31TSqYnTRupJmggFUmG0Wuq38Nzn72H0vXLJiDiEwZ1ZU0GPBYs-MGYXcgPzX62e2ghw6BvSNUAg8UmgOFtiOVx9eE7xD3I8JOcWzbOUv-fK83zejZ0GlyodFHuMIMLDDTS0JZoqkgs2qwhBFumrQP5TltQB_H8uGisKTYy_fsLzzizHPtqG9_ojVi8QYQUStEdTYDAeDnJ3Gh64e3MY-X8axLImzlGidQBGy4DRnEW1X8Q5widow084EOZioL8MlLx1K1li-pjqjQnfoDkSskgiASWSedxH3RFZXe_tt_U1XjVsJ_gY3hU4q6AYBB9xjov3IdsYZQCiDhujTV5G63D5NV9lmM5fFFb5RXBr4zOKPVqfEBr8_f9Ivrk-9iYOKsiS3; .AspNetCore.Mvc.CookieTempDataProviderC2=sIAYwcHf2I8Ld2cF-CdnLM8Z32LlU0o3_2kd0BAnQpt8jvySn2UT6C0rgbS8uPljYmfvSTUOx7qSZd98ARWx9tLBwiYIAfjouWwHdllM0OpihGl9WWj1m6FejUm1V0XydeHSX0W5Xxy4ALeX-BwqiPCqLbZRww7EjBmV4akDy7g781cvjxl9PIOCPKFdI_O4a1brLp7y7gjMA5YoLzSOeU20E_k9nqNoaYtnkweKjkcaUrHirzwpj2968KE6gRwfX0VZRuh2tsp7L9RjYulmE_OJj_4xbLZsTKgZroOY58LVa9K_vOj0ZXPZuxWFex1G2pjTmlqsICdh0vxT9gN-JEuoQkd7DE7Cyd3VQbE4179sapFL7VawUjXHNbtqq_aDCmrywcGAN7LhQtRhekA83t_JfnOpCOwFLXEsUFd0B_FDmCfYluqMHVfZyeXu1gDVrxCtPBaPTPG6MppLoEm2xo239ALBFAakZnzOY5Yfdnb-BYo1wyq6gsMMKuA6qup-YbK8khEkGrYUjOZsf6Y34zC1VHeYqnAqsJb3PufKWyNfGCgDvwtvAnxmW1T2aMd9XNnV4KBAl597x2BPBfUNq5UUWrS5Ux_j5uUn9a7IslKxTIwHz7-CizROcZ-lxvcrhtXI0HZNYheKYYQoM9kyE61IXUOwVWt0vk2Lji33wtpu0ZGSVdbRGjQDKsgUpB2wXAnvhkW5kcKDHWRYspYEr6i3hbDZ0VX2l9gONJJbtIvFfYHdgQGbkQSBxmsYHNqGcYB7Y6A; incap_ses_62_2828227=INEJWJD90kXN70NN5kTcAEXunWgAAAAAGisP+RYZ/sWLt3KAaQ5IpA==; FPLC=A9zR3qYi8wC4IPi%2F6sV2580HaRMwc4mtRRIr27gz9q7CSPVSR4IcoJJsJTwAMVkYvma1tRDLfjYZtS5d9usOZaf9SgLsvmNi9eIrnM7ohkr%2FDl2yAVnj4aK3DSLHiA%3D%3D; trs=False; ZipCode94ce3803-0a7a-42f5-830a-ac8ff84379e1=; PrevKeywords=forte%2Celantra%2Cavalon%2Ccamry%2Ctacoma; kampylePageLoadedTimestamp=1755193190741; incap_ses_62_2807936=IFo9UZieMjYwWjBO5kTcADAtnmgAAAAAAL009FxAHUtR1/MVSkzoZQ==; TAsessionID=3675c3b1-c2b9-4fbd-b94d-c07c78ad8cb4|EXISTING; incap_ses_62_2831003=q6LMfxdQ0R8zZjBO5kTcADQtnmgAAAAABjh+JYfC/TZ7Ml5lqbw0Sw==; nlbi_2831003_2147483392=BKkJE2N0oRJT3oe64T3pMgAAAAAe0qcWovSHgr1GQSY5K8UT; _switch_session=eyJjbGlja2lkcyI6e30sImNvb2tpZXMiOnsiZmJwIjoiZmIuMS4xNzE5ODUwMDIxODQ1Ljg1Nzc3MzIxODM1MjQ0Mzc2IiwiZ2EiOiJHQTEuMS4xNzY3NzQ4MDUzLjE3MTk4NTAwMTEiLCJnaWQiOiJHQTEuMi40Njk1NjI1OTEuMTc1NTAyNTU0MSJ9LCJpcEFkZHJlc3MiOiI0MS4yNTQuNjkuMTE0IiwidXNlckFnZW50IjoiTW96aWxsYS81LjAgKFdpbmRvd3MgTlQgMTAuMDsgV2luNjQ7IHg2NCkgQXBwbGVXZWJLaXQvNTM3LjM2IChLSFRNTCwgbGlrZSBHZWNrbykgQ2hyb21lLzEzOS4wLjAuMCBTYWZhcmkvNTM3LjM2IiwiZW0iOlsiYTZhZjU2NzhjZTJjYzg3ZGUwZjQ2OTNiNzYzMTNjNjZiM2RmNmY4NjQ5MWJmY2FhYzFlN2I5MDcxMDlhOTNlNyJdLCJwaCI6W10sInNpZCI6IjQ2ZmFhOWE5LTdhNmItNDNhMi1hYTE1LTNiMDg5NTRiMTAzZSIsInN0YXJ0X3RpbWUiOjE3NTUxOTY3MjMzNzEsImFjY291bnRfaWQiOiJCWFNMQllUanRGb3o0cHYwIiwidXJsIjoiaHR0cHM6Ly9sb2dpbi5pYWFpLmNvbS9JZGVudGl0eS9BY2NvdW50L0xvZ2luP1JldHVyblVybD0lMkZjb25uZWN0JTJGYXV0aG9yaXplJTJGY2FsbGJhY2slM0ZjbGllbnRfaWQlM0RBdWN0aW9uQ2VudGVyUG9ydGFsJTI2cmVkaXJlY3RfdXJpJTNEaHR0cHMlMjUzQSUyNTJGJTI1MkZ3d3cuaWFhaS5jb20lMjUyRnNpZ25pbi1vaWRjJTI2cmVzcG9uc2VfdHlwZSUzRGNvZGUlMjZzY29wZSUzRG9wZW5pZCUyNTIwcHJvZmlsZSUyNTIwZW1haWwlMjUyMHBob25lJTI1MjBvZmZsaW5lX2FjY2VzcyUyNTIwQnV5ZXJQcm9maWxlQ2xhaW1zJTI2Y29kZV9jaGFsbGVuZ2UlM0RUY2x2ZXVSVENZclk5eVl1Q3hDUHJnUVZTVFU5MnNTazUzdWxDOENBWnk0JTI2Y29kZV9jaGFsbGVuZ2VfbWV0aG9kJTNEUzI1NiUyNnJlc3BvbnNlX21vZGUlM0Rmb3JtX3Bvc3QlMjZub25jZSUzRDYzODkwNzkzNTI0Mjg3OTc1Ny5NR00xTTJVNU5XTXRPVE0yT1MwME5ETm1MVGs0T1dZdFpqVmpZemMwTnpSbFlqRmpOR1JoWTJNMVpqQXRNR1ZoWkMwMFpUazVMVGd3TkRRdFpqYzFORGczWmpVd016WTElMjZzdGF0ZSUzRENmREo4RUs4WGJibXBsRk5vandlMG5VVUE2bWNfSV8xQTJJMXJwRDhyLVhMbGNpZTBqeUE4MVdRSzdIY25JQUlhRWpPWUVfdWN5cmc1ME5MUVdRSkE1LWtkZVBHTjFMbDUySzFyS0dqSjdJMVFHUDVCTHZuTzVIQ3Z3OUZyOG5tajQ0SjktSVVBNVFMeEtmN2dQSGZIVmw1bzl4RW1mWEdEekpLbTAzT2pULTFNMWRoSDNOdUZvUl9XR0VVYjlyOExOaGxQMzllUHhnYzJ2X2lHZGs2VlRXUlRNMDlZSU5iRTFuSVRfLW5QZ25JWXYwTVBSZWs5THV0QWJxcFVqRXV0dzZrRzFvclVYRy1qQW5yaGFLNUJZbmo3T01DbFZ2Z09pZTVmOXNRMnNIdDZEUmczVDRaRHlFaUVkangtYzMzLUx1aUFvTHRiUloxVVBrOEJ3ei1xbzYwQ3NoMnc5OGVqQllYOGdrY1YzY1ZBcWtMdmJRZU9rNTNNdTRNVXpRbFltRWh0SkEzRUhhR3BjRmhqblU3WGpBVl8yQW96UzkwaU5QQnlxbUVKUmNINFpxdUhkQzBYVUhvcVJMQVZEWm1xYUxTNC1YRzdnOEkyaFp4V1RTeE82S00zeFJQTlJQTlpMbHdRR0VkX01Qek9tU3kiLCJvcHRpb25zIjp7InNraXBwZWRfdHlwZXMiOltdLCJza2lwcGVkX2lkcyI6W10sImV4Y2x1ZGVkX2F0dHJpYnV0ZXMiOltdfX0=; .AspNet.CookiesC1=CfDJ8EK8XbbmplFNojwe0nUUA6kU4TH_qbb5GZyxtJW6OuJ0aj0Lr9h6HfPAjFBwmI0RKPz-PVOJ54Gq-xm2NFqphgJG8Oslqrogdw0_eNpVClcWqMF9NAW33lcYs8cOWdBjATqQE4rYF432qhc4URYwB-qpYn1Mb0sxUxrZhPH1iljG8-q1z8txRAEToejnqYbm03TA6W3pw3IudbDeakh1yCuqUr7Ht_rvxFi6bYihl-djcXS_UOo721zlCT8xM3gnE0nRjmpGcFST1qai8hI0x-XtUCHGZ5tQOcAG7xNk8sDiEsUW0137nqU6FfkID1ztgGqLFfYtqBpkV42W6yvqxarEY2m4UgBz1B-NuFCbB6PvHEkK40Ed1fGB7pEe41at5KRR_PDkvVYD39c-bgPvFsIItEKO8rqjcpPlz_GD2dHJbvKtUPKu28rH9Ii2ibiGV2-WhT0nhpKhKqI4NJglUiSpliPUKujzI4BbeVX_Y7YBKi43xRqWu3NSJoXJxshEVEJTRaS6kX6SLxrRzzJT3qaLx1MMuBruVoQ_D4xnmS6DbO73qlouh7F1OCBFgvmHe0KJxDiB_G5EuzS72cr-1Z-lhH4DOpNRPWXjXWVknVOJTl41h5C7-4EU66XTyYun2s04vJbqp2uwyhApEsaL2lUzaGZPOuVxh7fY893IqIiP_jTq3sB3w3GdI_bFTtLmfzNwaGlGaAQRZ_GZbc-v8EFxHQOXScp34M2JIihmxwxAoi0S69liXpu6gzkN3r5b5iMdSmxg8P4G_yRVVdm46ALBSTNiMznkIe7AnmBUGDAKV8xrvfrwEWRcWXKkUmarD5UOh73xNtU_FkmiRg5q4ztYRKlHna7fqYh_OdU8rjF8x3DZ9X9olc9VK-eivCRckAYkyvQtKT6RUBp0G3WtYyoP80dfuroTg68w24nTix5p7Faians63SIbHndjleoG4hDAPBVGQXfy4wyORTRWLje64xp-iJVZLyoL8sYgZHolVKg0F8SwZrPr9BwSDMJNYtpVKS8m-MjfyKkYhMR2R3kKIZkbGqc9CoxYfjsKcdagBmBzAQZ0_PvtGULB6s6OUZSKgy4MeFMZze-JSkizB5gRGUFrlARt4h-l658FUz6Zv-8KtBSK8ZzHzwhKhePNYnhX9BjjXsNdk03i20euCn0VP3_oG1xS5UheCtqow-KEzjrOAZVmQWXRhBBWWaycNiaF6KIxrIOclNyIBf3ih8y_RInGzJv8IMx1SrfnYlgsuKri6AtAn67yd22HN7ozj1Ae4YH_vi-s7r1M3YpXjU6GIBRaypiO_6D51y79ob14D4b1OG6QbzhPhTmZI56mSi6limci6d9_ZB9g1NXs5KS9VhCqtv8_KFkVu2dezqJv9lG2trzVX-OR--2z6CRSA78-a_CE8kGmxert5IF-iWJ_yATctEmLfHhX9jrlVCERQ2hlyyp6kZdCXOa9XpiQS8O_zn8Lhls2LeokAueRM3FhQx0LFNlZA5GSespJPJtaF7i2MzarfprLCfnKRUUQScheDx4OENJvtJdpaLQAz_XkFN0Tzl2O_1yneR7aVrGJ0ZPPD2FLlx-UGlgIDaBNbHHXep8fBNyMcA1LkgKSsimUjNQDR5waRA7KmWBF1T9fZGXWuxEKVIAAyOk97BMIK9tnlClW6cEPaXYQsT0FY8Ati4ZiGJ8_9jrDkqzZZOufBzSY96VlQGL0Fd5ZEsvAHaaPbqHMpmMDvxFKH_oBPZxE-IGNLzZBhOQJvTJQ9W61eHEvAfsbA0W-p-HWNSO_b8bet8qryYQD8vl5h9bzz7SUqlIeJRP9x3l3c5XDYTxYgOG-FF08mI-7DEbPk0STM9WQFMK5ud9HfUEiB6GIjTewvu2fcKiufJjCVZZnC-tfCwuM1WLT76wTZKx0toXpXA38MR749myf5EotDvuzchSPJFpdrjVUFqiAWEGtACe2BsatMUc_nbvXy7PRrhm8FJObPv1U_8Ue6wdEqG-OjHQxYFuddWYwG3GVGl-E7A7NT6drrp4T5_vTr3yKX6i9Fx3GXBXAB2iK8jsshUu-2q3WpEwWrrdm23JhMw_-X3X1V80-UlLjYzAxgmcmDl_YG4Kt8QFiFYe-DzoUq6ruumAm7qOXEuQD8-ivpGHTOG80g-8HkS97WnnccSe0kJwbqeELdy7k_TDnErcppqFA8BBybayQJd-CyjSB8E_4scn700F0NPT_9ZGSj1xgcFriVXkBdxzH7s_VKcFtyxhO1_Lq_iwoevDZsdrH0JwrXFJWcc3QqG_5ZRVowE1blm7AMFB32LtjPW1r7MRTXTakacyd0LMLdLdQ9IwXzX7aggZbCTOFgBerhutK8eqClANHvDnapOBVTfeJox08_AXQw_6XcJvTnUSidhYsWqdkQSPaMul0uNNgKsSlnPKvEh_ZAC0kUa51CugnudLwSTXUE1Vm4L0xCXKWcjVEeIq3JwB3znNFrYOiLkGOLjjNvFmqxbjY0hKJFsHY44IYjYbb_wigdpa4rpdYHQTp86do3sg_gKDuR2XgjCYUFVXTTm-1QTHGnSHg4mwBidgznUapxO4TSq_YNI3JCSfdYgg6Ysw_fvVGrj4v4d_IbfqZFA2viizTO6NwkiQi2Bo1-HuUcD2jbexsH_5tY4jEQhXB2o3EPhJeOklCdyV7-WOvH5Eiy4Qz_yyW4rTkWkZeuZBroZd92ZBDuovQv_hmXmHO8HAXizKErNx4Pb81ukIhLrZtWjy7yp2Etv9Q_WbUFWF2PKUY0JD3ZakPQxHcQaAfQw5f1vSW06mfUR8BA6dJZabEuiS5UlVuVCnrmQHR5rc3DgwrMxl9qNZQa5rV0w3_dU1TFoyKqw2LHJKFtMsY-ZNQvh7jh82DdAVMP1QxY9CVGdM0YSwnEz25qPYxK4rrPeA4cHMI0AAHC0RZ0OaHvYB721f4QwzcyP0w75v4A6P345wVecUpm_h2l55jKYD5iC8HOB2p6vyMbpcrn-QgppuMgfK7a7UoCX5E_RQjJfc9zks5ucmOJArIVAXiOkCRHCIQ6pOwDwp5x5YD8CqVdrNU0lr1qqCEze7ES6df7gyeY9WUjgc5jqUd5TYUG_znFkM_E8PlQpeEq_YUtyA-lF96FjcyWX8PJxZ3H2H_YlXNia0ifC4ZK7dH9Dh0cWWSYltD8rjkv3qA1V3m1HOJc-T3gNhT27OAZLWv0YK8Elt-ewq7dX_bxCdimLxeSNe-zn03RIsaolS0810MFarxXc4-LZUX_phFCUSPs1OCGNtdnVVwJ_4aV3ViPGrNaOHg9UHTZsYyc2Q3ifC6iKRmCdrRuxhAb-gx-2M5u1wWlhtuZSbWzleP0tWOFkdGgWHxPBG03rAshRsazeEwjTHNhaLOHPlnLRC5GUOh8d8woloZ1sVQwvGoLLM-8Rs19fwzqnIvZq23Xrk4SXfZWms6dfIzpWZm6ouhuJdz5kuOjhgVKXMgFgLXiJCSxuprSLuktaU7b4_rNx-VHmebh9RITM4GvwmDEnyG1NkquHMtTvzRTuLEseGH3AFoEWS6QAk3kCTeIDJsDhhYw7-lDKtP6A7JwBmlyh12uYCGfwY32LmZRR5y_z1o-0Qr9kv3xjDD0fvRGaxw8dBlXgRErXLAne1OCFakAEuDGWZ5h-rvU3nlpvMv4XxSMuFWoc1tlOEa94cDLtxMFIvm89A7dxL18sFx0u160bh1kWsPEuIAFTLszfnnp4zwAAgc1F2a97VKqXSVosaPFAa_viYTeSa7_2XiXbGGUOpgxgp6JthMRgWMPpAhT7aBmY4Ll3fIFayIUukSdvnuI2vtLzX8VzpHfT1k8_CSryYCjnba23OEyWsIHhRgX_KtNZU0pVjc6zLXx6gd6rIBbGekYayiYiIiTD_6astL93eFrPbxbNpN87c256hYY3StZEG6pIrbtCN08YzE3pu3b654m_EG9mt2L7TAk2XLJ8mJKk6tgYuG3V; .AspNet.CookiesC2=1fxzcg1Epm-SuN9vNuxy-X8NSmmsyFk6zl_P_SoFIgtJ3-kmUJAoQ8ZEX612gatnrSEPzMe3zwdfoZVtPqqR8bm01pEdCGzpNULgOripxMSh1BxW9N_x_B2jqzx1dnk5k4rLoDa5WjtVqhMH4HJJi8qne-vO09Rsq-VpkSOc92NfAG37eR2QZ1qieai4cWNTGMdCOxp_LyZ4dL6-fWdW4NlEThN7cUTQl9uFRxXLPzOtUOo0pJsgkY3Amc84f3FGNpiXrgc9MKd1TIah8HijBHKN-VqCN_ukyhcnjilnSrNDTPM4PA1MbDB9vyVbzU3NDHJiYxgU59erlQ0GAixetVDGyGl8s5bJ_rOASSIw5OGtLdLjbmXWWLBu66JsARA68ZGDEt56lrM9ZDKRAf_85GaNPJrkuZecVePs9l2tCrJrxpakGTvB2aqSl9tiYe2vAuD0RbKUuYjdZPin0Srwx8TeDaZK_pwfdYph-1y198ISMYPqBJDPGBV_cZ9gw32sBs9XAaz7RBCpulxT50NU7Trnyl6PYzjDW19U6pes1bmlIq3pi6uJdVKomCzi-Vd0lHLJs-LZQNTVUUqPMtI5ELSGxdtjLbiUWyUKkxeNclJwi8JFYB6dAGojMVRjs0KynVsjAfukCuSZHjJWuaWLEW8qFBY_dcdJrYy9BTvo_6m0AFrHGTh2Ood6yQLs4-1mMedZl-hk1876PHzbZpzbsZ1guJ3q_WAegs_Kgu9xmvXmuEQu2Tuct6JH2UgiHVWcZCS9_paeVNHyJJZMkbHgERFwklcAo-ezbCCgzldZbZqZ6N7D54o-kpwlAA569G-zsk_RDdKecH7n21ejGZf_Wqamfr5XgOi9Cf-ECo3qWqqBCgE_GM3Yws-n9Tx0-PtM9XwffT2LeqCygLmjdinDyvV8ERTYZa3B_yFCJS7nNgeb-iFVl4IyfyRmJ3Zo5gqYM0Ef4dUcYV07fiLqBmdp_4M6c6fdTFtYhWyYiqKLPZ-KJ_hpFuaYi2nOvDE6KX6Cz__dSmJSSn4EKSbjhTJPq6uGPlAJo9SAmMSRd2ac_B85-EM1E5sX1dA6JRFJkQp3-fiSkqxEM2Jt1oThGImMthfnBKP3WIUd7RDq_NL0q2SBD0cHzdfi4ce4RcuIbarDkUExqMgMPwp4kR9IeO5Wyad0hszrKptkvCkHx_ut6Q6tIFz6sAEXBA51N5uzwuk_N0N158XXvreAyPqS7h4VWAdadDsrZqWFuWMlmuWxVtQ9pD49TVJyuDitgWwE43tidvNa_nKjUTnCE_mWCKOiPvl21JLfVNWM4Wh-UzlpCC5SPJRvKVrO8_OySDmmOUZ_663_0pLjYx8d551xEu90jiiXzNGbC6tpqWaFSIPGtyYeSnUHfs9nonwsa9qKwyppiomVA0AYHAnKYoRFOVpnEPefRoSiqgJpmsDPGRQ0HxacqBwE2MAq5LWGFV4zClmD1HPK2oXpK8GLqYK8wZ0H7Crfhp4IuZGCQXy0gBTL8uAPJz3VdP9tgYUuUSbcGxrLzvW2bedJWCR538lUcXhfPs8vLf_bneA0S6jjDzj1Hep00mmj8blgodAKUTTLe4C-JIaUc0UEzMonCyjP7cPLJMJvHAZDELFcL_E6OWk9nUOwfvic9VbHiOp9jWk0eSLZ9Ujbn_UqIi0eN7FOeEWhash60UO-Utuj46bs4wGhSOkInO0cu08Qy3AjerrgBr9TLtSMNtyl7FX-LBgwouUkbySTIIyh5aIe1N_RP-KpFpW0kYWk-ROe3cPG2bjH9e_Jab0AafD-CrTYvyH2S-rGKgz_mNCrQe-wlkTUW9v-LdgVOk8u479x4XYUGUK6Y00207pnPn9vBBkR9jJK7sEBZ48oa8T4OGNgfpENtnJcHvMKULmbSyE-5YyqRaG9Zz-4Xh5Iuvb9ncQikqOhQ1U1VywQiAjSCnHyrlRTzolFENF-Wr9ENFlyrPVVdmHR7aDRJuvh3fVOXOcho6qA8ygLIaBeR8EbEzVWggH3JX5d2sqCE-O0DtuVtjkJP7m-YCp-b_GbFn94INHawezF4VMXbV4AYwEad2RJImH5COBrs5rKBkqPCAxF6qhsw_qGwtoK33Z-R8teQMjf9y-UOQIU8E0MSCseXjyjRxYtN1my7dwj_jlNxtcXgXVvLhdjgNd2uFgZ8c280Yz_qQ-B72oJR-12rW1TzJ9nDGg_6GZoSDTNiEpWj7Onp-aqYw8aKELZ-p4zQuRwJOetveQ6kduL1JE3YSvJ9KKvKIvPVLMxnFdebLKXN-fEn8sf_RIPiltE-75Zi248LfXTqTjYI0-e_GHdpbkA0iXuJoq_sMzLqFY7_JTjm2u_dxz9Ar5hGmPmiVLOhe1LHUOgvQ0fs06WWJ_SRuUp7d95Xg9kzfel9XDwXot9fuRwVq4horS8oxQigBctXDzqtNLLrTxpGwuccfjDcmqvoxXMFVkDl3eo420IfEmOg2eJhCPX0huADTtSbQXEf0zVjQmaSuZgnR9sHhICvbvHFrd2DyQYGytYl2rnIzJGa26QxotAU9yfPOdpmX-Mu4Gn7ZfOkQ0a64cp04Sou8RDGvssaiJBTFrWTJ9ptFQHs7vrO1S8inG7oKw7Qa-Yr8n2V35BMq_ginX5y1jvxsyePbvHjCPVEIjTD6rNNWTA; last_viewed_page=%2Fsearch; URI94ce3803-0a7a-42f5-830a-ac8ff84379e1=6Qc8RVPvV2uXf6aZsipOMMUZJVoY2bZHcF6%252bGVE8Z7c%253d; .AspNetCore.Mvc.CookieTempDataProvider=CfDJ8EK8XbbmplFNojwe0nUUA6nek561wXISvwa4fwnWsgGxBScSvu6YG65vFBUTPWj9sAuGq1ZTA5VygQi2Cunr-shsHBsRVVqwgl1KjEiInAo7BvEm8si75Irkiso5g8n3RY69y98QmSH_iLNWLao__-BU5Xs4erKOm0NbQ2S8jHuR5odrxbzbZagMQqQUq24aRD-nHoLTcsiaNE_t_NS87GdW9zm-nV9Dp82eGSnJV7otKvAsAG-Gqwn75uFARdWLyfAnFb2Dq76BG38k6Tr2bor_Nh98N9t68jdGjYBNFtcJ0E3_eDFZtIo6UhYmft7KKsb5uhNXlF_R47CPCUd_HjLeZe3KPU_cL_R6_keiV3kYMHJ-dF9U-I-1AYyNE7YIEX-rdcdsJNcsY81cERBiW7bC2oxoaeGuMX4Fonva8THrfDUNvFiF2D84oTvgmIA6YEeAE0ju6YTtpSqIH_4ijzmtUyPcTWSh42AANJCLcreEsvafWuQD5lGVGpdrP8GeFhf9Q8Pt0XvUoVwwKekd5f50ah3oO3vzzcI2BmWq0v1qca0t64KY70S04g_Twp9htw9kE28cQHuJYNiy7tluGv2iEU7oQL5qKq8WQl_FlLRk9U518JvBCyKCvnD22nKCEuZ6wRY_P9iMdIwi1p49_jAjvxLeStzqX5-_itWrufXqnCcVgH2wOA4tKkqnLW7GR5gaYc_NZq94MWDvZRDfNWcYzEa1DU3BHU42O7FMWBWb9YtVZlwoDWHEuQUKlCJDFQzpdxuY3flHcE7gs6rPG8PzHP9cTiKHFN_udjD87bzLUjoQb930vqP-Gzx6XaU608EIK_IaEqu9CC97M8KBl00MuexTvSm2nTr5O1uG_WsFj-RzkmVpEl-5bwvG8pNuWK4t1EdCc2g-_KeveKlv8wuGg3_-OrfhL283QayjVKiAquiYIjHqL8FKxAh4aEz954V5L6FkjZ8CQGqJhtBA3Bt79lV0L0jOM3F4S_hMWT9QDMFQvZJwJ6LKY8cpct6j3gLO_ofDu5wKPUgMZOopX9nrKaPnh9YCGz05aAYEmiokrAqITK7jSrlsLWJBQA0RNF9FJwO2TKa1O2UdJW3NdVuqvvK1wWnvucC5MU1BIAUd8Tpp_ALlTAQFLq4OC3LbjxRukeQf_i5Sex_52ALlDmR5qvNvHZC1t4A22p2izGes9oMNl4t9PLxrk2dJDofSQNjN-4pvloof-5hGlgWIe5aWO__I4JbvslM51vruqez54-LS_tGApIMtbCQbgeFqCJ9ZSQr2ph2otv5Szj62AvMOTFNX8kfnlsoDhJ9Z5juSadBJ0vaIbV6x3ymEysogDao66u22e1Qgfiu4p-PmQBLKFhBfYTi36BogtIYpCooQCQM5Qyaxsc1C6FVuUDv5hDwFb260RSW2kXA54dRQmdtrXlARpdAGppS-LxmoDADfQIjr-KB30buQbS21KaYzJssP5pfyGiNr3WzJT2yM2IJECnvDY57RDcu1o1pm3CV3IVPlC66nl4xpfCfL96C57aG-ruBA_t4qCAuGCSp9LqioJRvZs8ceWBVQh6YIuthRwOC_FCRo5N5lUNnNiFvTlsdTCn46b34hf6PfE30O1sOi97u8krWC1kr-BL77U_cO8X_qZjlcRJ3vQRzJbv5SP--w7tsoQGEdw6YFjqDm1lSOwirkYfdxmU-bFRhInVHCS-0txdi2a4FOBVWv9YDpcKj5JckTqWDd9UrYKVTINlUxW84X7AXxxEUVHcqF87mqXa_sdoAjZKmskH2HSr41QpH93hp8F6USQqNnQjO1p4sAY26XXU4r8cD2FbUIdZfuYOpmD3ZXdQ-eSZoQG9reAp4hySbGyDGpkV2eq5c1RplFA7zg2gTPU9XLt5FyL-Oeq3WK1rN5UHiiCtE6j6NXvGtxsOtDYxFOIoFWmqSnkxHU-lhbsoCnW8SAPQhPUFZErArdBaNH4HjdQK9DCn8ZBGZlWi-Utx5ZRvSNPEO2fi0; notice_behavior=implied,us; notice_gdpr_prefs=0,1,2:; notice_preferences=2:; cmapi_gtm_bl=; cmapi_cookie_privacy=permit 1,2,3; cto_bundle=ERPNRF95dzM3azRZYmM4V0JYWXhMbkZ0amhEVUh4dkNaTXRWRXN6Zmw4bnAlMkI0VDVkZHglMkZ2WSUyQjlsTnpDTHI2UERBaEVUbDRmT3hkTG1RWUZjWHlpaU9TZlZOQ2FYTW5WJTJGSVQlMkZHUFJuVkF0WnpQUWFoUURVM0lyeEtIelhrS0FYRENHUVE1ZVhXSHRTcyUyQllaNmhSYjZJUTBmJTJCWTNoY3hCNEZkb2Y4bjRqb1k2NkIyWWZWNE9CVld4SEx3dk95bGNHSXdQaXhYZktWclRHWjA5SkdHUm1oN01TcVElM0QlM0Q; _ga_8J4GTR5B9Q=GS2.1.s1755190928$o564$g1$t1755198136$j60$l0$h1251011965; nlbi_2807936_2147483392=u1SpaWVY5EfA2h/JxRLPjgAAAABbYq6Lu6gksdz/Pn7+KFl8; reese84=3:a7onwSqCPBivSMo8veTJRw==:jR2sUmTmgxrQNrAAMjGYBtpAyYptY2AN4ya0boyqBlbNWV1xbsltJO4WqA/WtjV04LmHtx1wwqO6XOu9wszG8w3GrsvsfIHytZ6pBO6WzcUWBn0w5iDIzrNGumGL5EKekPPfuaVjSY4qx3MxtVC1qqcZMHAgIF8F3KCMyDQ2pY5KXM7EE22RHZYZudfDnQa9iyPz4ULvHy8ASqnvBv8GDgfHeXGwRwC5zfx3gxJHa3ZZx5QNA7eSIG1LMgmljUfkIYhyeMG6Lq+xqjE5RMUmp755WndNsQhbQcd3eweTJtiDc4tnikprjCqzJJ7o8ccLXp/JkDRPsxmN1RqvCMPM0KdFrq4INRBU3kEoebhJxBPOdsY6v+wSfU7cGIasrlqTq3RnIMj2cGMs0XLA2suCqyW9/JF+GFuzAEQQv1PEpbmXZ87/XKnJbgmzahLrIQf11QI+nBa02V80ZoGWxw7dTKqcm95sl8nDTQahImI/m4A=:JGym3OYLZE2WGdz+lxCRKoxpvIRm6i1swO+74c372iQ=; _gcl_au=1.1.377911623.1752429554.1651500599.1755196718.1755198136; _uetsid=a3de122076ba11f0992e17436ecedcec; _uetvid=edd3202037c311efb34273d06d9f7573; FPGSID=1.1755196722.1755198140.G-8J4GTR5B9Q.DuMZ7WVBXUSbZiLQvokUFg; kampyleUserSession=1755198136966; kampyleUserSessionsCount=1329; kampyleUserPercentile=83.68820976849265; kampyleSessionPageCounter=1',
#     "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/139.0.0.0 Safari/537.36"
# }


# # URL to your sitemap (replace with actual sitemap URL if needed)
# sitemap_url = 'https://www.iaai.com/Xj9rDOVMEi0hc38S/sitemap3.xml'

# # Fetch the sitemap
# response = requests.get(sitemap_url, headers=headx)
# response.raise_for_status()

# # Parse the XML
# root = ET.fromstring(response.content)

# # Handle namespaces
# namespace = {'ns': 'http://www.sitemaps.org/schemas/sitemap/0.9'}

# # Extract all <loc> URLs
# urls = [loc.text for loc in root.findall('.//ns:loc', namespace)]

# # Save the URLs to a text file
# with open("loc_urls3.txt", "w", encoding="utf-8") as f:
#     for url in urls:
#         f.write(url + "\n")

# print(f"Saved {len(urls)} URLs to loc_urls.txt")




# def find_duplicates(file1, file2, output_file="duplicates.txt"):
#     def read_urls(filename):
#         with open(filename, "r", encoding="utf-8") as f:
#             # normalize by stripping and lowercasing
#             return set(line.strip().lower() for line in f if line.strip())

#     urls1 = read_urls(file1)
#     urls2 = read_urls(file2)

#     # Intersection = duplicates
#     duplicates = urls1.intersection(urls2)

#     print(f"Total URLs in {file1}: {len(urls1)}")
#     print(f"Total URLs in {file2}: {len(urls2)}")
#     print(f"🔁 Duplicates found: {len(duplicates)}")

#     # Save duplicates to file
#     with open(output_file, "w", encoding="utf-8") as out:
#         for url in sorted(duplicates):
#             out.write(url + "\n")

#     return duplicates


# # Example usage
# if __name__ == "__main__":
#     dups = find_duplicates("file1.txt", "file2.txt")
#     print("✅ Duplicates saved to duplicates.txt")
