import os, django
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "carshisto.settings")
django.setup()

import requests
from bs4 import BeautifulSoup
import time
from ss import runIaaiCookieUpdater

OUTPUT_FILE = "iaailots.txt"
open(OUTPUT_FILE, "w").close()  # clear old file

def get_headers(epoch_time: float) -> dict:
    """Build request headers with cookies + UA."""
    return {
        "Cookie": runIaaiCookieUpdater(),
        "path": f"/Search?c={epoch_time}",
        "accept": "*/*",
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/126.0.0.0 Safari/537.36"
        ),
    }

def fetch_page(page: int) -> str | None:
    """Fetch a search page and return the value of GBPSeachVehicleSalvageIds if found."""
    epoch_time = time.time()
    url = f"https://www.iaai.com/Search?c={str(epoch_time)}"

    payload = {
        "Searches": [
            {"Facets": [{"Group": "Availability", "Value": "Items With a Sale Date"}]},
            {"Facets": [{"Group": "Market", "Value": "IAA United States"}]},
            {"Facets": [{"Group": "AuctionType", "Value": "Live Auctions"}]},
            {"Facets": [{"Group": "AuctionType", "Value": "Timed Auctions"}]},
            {"Facets": [{"Group": "AuctionType", "Value": "Buy Now"}]},
        ],
        "ZipCode": "",
        "miles": 0,
        "PageSize": 100,
        "CurrentPage": page,
        "Sort": [
            {
                "IsGeoSort": False,
                "SortField": "TenantSortOrder",
                "IsDescending": False,
            }
        ],
        "ShowRecommendations": False,
        "SaleStatusFilters": [{"SaleStatus": 1, "IsSelected": True}],
        "BidStatusFilters": [{"BidStatus": 6, "IsSelected": True}],
    }

    try:
        resp = requests.post(url, headers=get_headers(epoch_time), json=payload, timeout=60)
        print(f"[INFO] Page {page}: {resp.status_code} {resp.reason}")

        if resp.status_code != 200:
            return None

        soup = BeautifulSoup(resp.content, "html.parser")
        obj = soup.find(id="GBPSeachVehicleSalvageIds")

        if obj and obj.get("value"):
            return obj["value"]

    except requests.exceptions.Timeout:
        print(f"[WARN] Page {page}: Request timed out")
    except requests.exceptions.RequestException as e:
        print(f"[ERROR] Page {page}: {e}")
    except Exception as e:
        print(f"[ERROR] Page {page}: Unexpected error {e}")

    return None

def main():
    for page in range(1, 400):
        print(f"[DEBUG] Fetching page {page}...")
        ids = fetch_page(page)

        if not ids:
            print("[INFO] No more lots or request failed, stopping.")
            break

        with open(OUTPUT_FILE, "a") as f:
            f.write(ids + ",\n")

        print(f"[INFO] Page {page}: {len(ids.split(','))} IDs written")

    print("[DONE] All lots saved to iaailots.txt")

if __name__ == "__main__":
    main()
# iaaiExtractor()
# ---------------
# import requests
# url = "http://127.0.0.1:8000/admin/cars/car/add/"
# lotNumber = [42250234,42247967,42247964,42247834,42245576,42245440,42241803,42241233,42238188,42236135,42234968,42234359,42232577,42232349,42230465,42230032,42229010,42228826,42228053,42227939,42227934,42227929,42227924,42227919,42227902,42227899,42227886,42227866,42227865,42227864,42227406,42225230,42224251,42223783,42223122,42222969,42222122,42222023,42221603,42221287,42221263,42221195,42220972,42220739]

# totLost = len(lotNumber)

# for lot in lotNumber:
#     totLost = totLost - 1
#     head = {
#     "Cookie": "csrftoken=0o3i33jRK60ToAlu7SUuJ9e5FmT8FvFi; sessionid=ydzo9qop5716pbg13bcgyko06i33qgc2",
#     "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
#     }
#     data = {"csrfmiddlewaretoken": "G2Xg5W4vyTvoHd9BYTlD9MgKC7O6aP5LwgQoYPdc8Pl7VDkVVB5XILkF7jx4FaAT",
#             "vin": "",
#             "lot_number": f"https://www.iaai.com/VehicleDetail/{lot}~US",
#             "_save": "Save"}
#     try:
#         r = requests.post(url, headers=head, data=data)
#         print(lot)
#         print(r.status_code)
#         print(r.reason)
#     except:
#         print("Error")
#         pass

# --------------------------


# import requests
# import lxml
# import xlsxwriter
# import json
# import time
# from bs4 import BeautifulSoup
# import time
# from iaai import getCopartCookies, getIaaiCookies

# def runIaaiCookieUpdater():
#     with open("./iaai.txt") as cokz:
#         cokezz = cokz.read()
#     return cokezz

# def getIaaiInfo(lot):
#     # print("SS file .py 18")
#     iaaiHeader = {
#     "Cookie": f"{runIaaiCookieUpdater()}",
#     "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/1170.0.0 Safari/537.36"
#     }
#     print(lot)
#     r = requests.get(f'https://www.iaai.com/VehicleDetail/{lot}~US',headers=iaaiHeader, timeout=10)
#     soup = BeautifulSoup(r.text, 'html.parser')
#     try:
#         script_tag = soup.find('script', {'type': 'application/json'}, id="ProductDetailsVM")  
#         specific_content = script_tag.text
#         json_data = json.loads(specific_content)
#     except:
#         print("ss.py Error 30")
#         json_data = "Script error"
#         return json_data
#     if soup.find("title", {"id": "TitleSection"}).text == "DetailsNotFoundView":
#         json_data = "Sold"
#         return json_data
#     elif str(json_data['inventoryView']['attributes']['VIN']).endswith("******"):
#         print("******* in VIN Getting new cookie")
#         getIaaiCookies()
#         time.sleep(3)
#         iaaiHeader = {
#         "Cookie": f"{runIaaiCookieUpdater()}",
#         "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/1170.0.0 Safari/537.36"
#         }
#         r = requests.get(f'https://www.iaai.com/VehicleDetail/{lot}~US',headers=iaaiHeader)
#         soup = BeautifulSoup(r.text, 'html.parser')
#         script_tag = soup.find('script', {'type': 'application/json'},  id="ProductDetailsVM")  
#         specific_content = script_tag.text
#         json_data = json.loads(specific_content)
#         return json_data
#     else:
#         return json_data

# lis = [42250234,42247967,42247964,42247834,42245576,42245440,42241803,42241233,42238188,42236135,42234968,42234359,42232577,42232349,42230465,42230032,42229010,42228826,42228053]

# totList = len(lis)

# jsonres = []

# for x in lis:
#     try:
#         totList = totList - 1
#         res = getIaaiInfo(x)
#         jsonres.append(res)
#         y = json.dumps(jsonres)
#         out_file = open("123PM.json", "a")
#         print(f"Lots left {totList}")
#         json.dump(jsonres, out_file, indent = 6)
#         out_file.close()
#     except:
#         print(f"Error {x} --- {totList}")
#         continue

# ----------------------

# Copart Images grabber

# import os, django
# os.environ.setdefault("DJANGO_SETTINGS_MODULE", "carshisto.settings")
# django.setup()
# from cars.models import Car

# import requests
# from bs4 import BeautifulSoup
# import time

# updateCopart = Car.objects.filter(auction='Copart',lotSold=False)

# tot = len(updateCopart)

# for lot in updateCopart:
#     tot = tot - 1
#     print(f'{tot} Left current Lot {lot}')
    
#     lot.save()
