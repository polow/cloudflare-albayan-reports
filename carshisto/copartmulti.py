import os
import django
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

# Setup Django
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "carshisto.settings")
django.setup()

from cars.models import Car

# Worker function
def process_car(car):
    try:
        print(f"Processing lot {car.lot_number} ID [{car.id}]")
        car.save()
        return f"Done {car.lot_number}"
    except Exception as e:
        return f"Error {car.lot_number}: {e}"

def main():
    cars = list(Car.objects.filter(auction="Copart",lotSold=False))
    total = len(cars)

    print(f"Total cars: {total}")

    # Limit threads (avoid overwhelming DB)
    max_workers = 1

    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = {executor.submit(process_car, car): car for car in cars}

        for future in as_completed(futures):
            car = futures[future]
            try:
                result = future.result()
                total -= 1
                print(f"[{total} left] {result}")
            except Exception as e:
                print(f"Unhandled error for lot {car.lot_number}: {e}")

if __name__ == "__main__":
    start = time.time()
    main()
    print("Finished in", time.time() - start, "seconds")


# import pytz, calendar, time
# from dateutil.parser import parse

# def coLibyaTime(yer,mon,dy,hou,timZone):

#     datestr = f"{yer}-{mon}-{dy} {hou}:00:00 {timZone}"
    
#     if timZone == "PDT":
#         timZone = "-0700"
#     elif timZone == "CDT":
#         timZone = "+0900"
#     elif timZone == "EDT":
#         timZone = "-0500"
#     elif timZone == "MDT":
#         timZone = "-0600"


#     dt = parse(datestr)
#     localtime = dt.astimezone(pytz.timezone('Africa/Tripoli'))

#     finalTime = localtime.strftime ("%Y-%m-%d %H:%M:%S %z")
#     return finalTime

    
    
    
# mon = int(dat[4:6])
# dy = int(dat[6:8])
# yer = int(dat[0:4])

# hou = int(hou[0:2])
# minut = "00"

# auctionTime = datetime.datetime.now(2024,11,1,17,15,35,334697)

# print(auctionTime)






# x = datetime.datetime(2022, 1, 31, 23, 59, 59, 999999,tzinfo=None).strftime('%a %d %b %Y, %I:%M%p %Z')
# print(x)
# print(f"{int(yer)},{int(mon)},{int(dy)},{int(hou)},{int(minut)}")
# tripoli = pytz.timezone('Africa/Tripoli')

# pdt = pytz.timezone('Africa/Tripoli')

# coedtTime = datetime.datetime(yer,mon,dy,hou,0,0)
# coEpoch = str(calendar.timegm(coedtTime))
# coEpoch = calendar.timegm(coedtTime.timetuple())


# tri = pytz.timezone('Africa/Tripoli')
# utc = pytz.utc
# fmt = '%Y-%m-%d %H:%M:%S %Z%z'

# winter = datetime(2024, 10, 31, 17, 0, 0, tzinfo=utc)
# summer = datetime(2024, 10, 31, 17, 0, 0, tzinfo=utc)

# print(winter.strftime(fmt))
# print(summer.strftime(fmt))

# print(winter.astimezone(tri).strftime(fmt))
# print(summer.astimezone(tri).strftime(fmt))
