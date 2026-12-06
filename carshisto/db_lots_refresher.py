import os
import sys
import time
import threading
import logging
from concurrent.futures import ThreadPoolExecutor, as_completed

# --- Logging ---
logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
logger = logging.getLogger("iaai_refresher")

# --- Auto-start Xvfb if no DISPLAY is set ---
if "DISPLAY" not in os.environ:
    logger.info("No DISPLAY found, relaunching under xvfb-run...")
    cmd = ["xvfb-run", "-a", sys.executable] + sys.argv
    os.execvp("xvfb-run", cmd)

# --- Django setup ---
import django
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "carshisto.settings")
django.setup()
from cars.models import Car

# --- Import Playwright cookie refresher ---
try:
    from iaai import getIaaiCookies
except ImportError:
    logger.warning("getIaaiCookies not found — dummy function used.")
    getIaaiCookies = lambda: None

# ---- Thread-safe lock for cookie refresh ----
cookie_lock = threading.Lock()

# ---- Refresh a single car ----
def refresh_car(car):
    try:
        car.save()
        return f"Car {car.id} lot={car.lot_number} refreshed"
    except Exception as e:
        return f"Error refreshing car {car.id} lot={car.lot_number}: {e}"

# ---- Main loop ----
def iaai_refresher_loop(max_workers=10):
    """Loop: refresh cookies, wait, then refresh all IAAI cars using multithreading."""
    while True:
        with cookie_lock:
            try:
                logger.info("Refreshing IAAI cookies...")
                getIaaiCookies()
                logger.info("Cookies refreshed.")
            except Exception as e:
                logger.error(f"Error refreshing cookies: {e}")

        # wait 2 minutes before fetching cars
        time.sleep(120)

        try:
            logger.info("Fetching all IAAI cars...")
            cars = list(Car.objects.filter(auction="Iaai").order_by("id"))
            total = len(cars)
            logger.info(f"Found {total} cars to refresh.")

            if total == 0:
                continue

            # Use ThreadPoolExecutor to refresh cars concurrently
            with ThreadPoolExecutor(max_workers=max_workers) as executor:
                futures = {executor.submit(refresh_car, car): car for car in cars}
                for future in as_completed(futures):
                    result = future.result()
                    logger.info(result)

        except Exception as e:
            logger.error(f"Error refreshing cars: {e}")

# ---- Start refresher thread ----
refresher_thread = threading.Thread(target=iaai_refresher_loop, daemon=True, name="iaai_refresher")
refresher_thread.start()

# ---- Keep main thread alive ----
try:
    while True:
        time.sleep(60)
except KeyboardInterrupt:
    logger.info("Interrupted. Exiting.")

# import os
# import sys
# import time
# import random
# import json
# import requests
# import traceback
# import threading
# import logging
# from bs4 import BeautifulSoup
# from concurrent.futures import ThreadPoolExecutor, as_completed
# from django.utils import timezone
# from tqdm import tqdm

# # --- Set up logging to display in real-time ---
# logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
# console_handler = logging.StreamHandler()
# console_handler.setLevel(logging.INFO)  # Change to DEBUG for more verbosity
# formatter = logging.Formatter('%(asctime)s - %(levelname)s - %(message)s')
# console_handler.setFormatter(formatter)
# logging.getLogger().addHandler(console_handler)
# logger = logging.getLogger()

# # --- Auto-start Xvfb if no DISPLAY is set ---
# if "DISPLAY" not in os.environ:
#     logger.info("No DISPLAY found, relaunching under xvfb-run...")
#     cmd = ["xvfb-run", "-a", sys.executable] + sys.argv
#     os.execvp("xvfb-run", cmd)

# # --- Django setup ---
# import django
# os.environ.setdefault("DJANGO_SETTINGS_MODULE", "carshisto.settings")
# django.setup()
# from cars.models import Car

# # --- Import cookie/session utilities ---
# try:
#     from iaai import getIaaiCookies        # Playwright cookie refresher
#     from ss import runIaaiCookieUpdater    # Reads cookies from file
# except ImportError:
#     logger.warning("Cookie updater functions not found.")
#     getIaaiCookies = lambda: None
#     runIaaiCookieUpdater = lambda: ""

# # ---- Thread-safe lock for cookie refresh ----
# cookie_lock = threading.Lock()

# # ---- Cookie refresher thread (every 20 minutes) ----
# def cookie_refresher(interval_minutes=20):
#     """Refresh IAAI cookies every interval_minutes in the background."""
#     while True:
#         with cookie_lock:
#             logger.info("Periodic cookie refresh triggered...")
#             try:
#                 getIaaiCookies()
#                 logger.info("Cookies refreshed successfully.")
#             except Exception as e:
#                 logger.error(f"Failed to refresh cookies: {e}")
#         time.sleep(interval_minutes * 60)

# # ---- Iaai car refresher thread (refresh 10 cars per minute) ----
# def iaai_car_refresher(batch_size=10):
#     """Refresh 10 cars every minute."""
#     logger.info("IAAI car refresher thread started (refreshing 10 cars per minute).")
#     try:
#         while True:
#             try:
#                 logger.info("Querying IAAI cars...")

#                 # Get the first 10 cars to refresh (adjust your queryset as needed)
#                 queryset = Car.objects.filter(auction="Iaai").order_by("id")[:batch_size]
#                 total = queryset.count()
#                 if total > 0:
#                     logger.info(f"Found {total} cars to refresh in this batch.")

#                     cars = list(queryset)
#                     for car in tqdm(cars, desc="Refreshing IAAI cars", unit="car"):
#                         try:
#                             logger.info(f"Saving car ID {car.id}, lot {car.lot_number}")
#                             car.save()
#                         except Exception as car_err:
#                             logger.error(f"Error refreshing car {car.id} ({car.lot_number}): {car_err}")

#                 else:
#                     logger.info(f"No cars to refresh at this time.")

#                 # Sleep for a minute before refreshing the next batch of 10 cars
#                 time.sleep(60)
#             except Exception as e:
#                 logger.error(f"Error in car refresher: {e}\n{traceback.format_exc()}")
#     except Exception as e:
#         logger.error(f"Fatal error in iaai_car_refresher: {e}\n{traceback.format_exc()}")

# # ---- Start cookie refresher thread (every 20 minutes) ----
# cookie_refresh_thread = threading.Thread(
#     target=cookie_refresher,
#     args=(20,)  # refresh cookies every 20 minutes
# )
# cookie_refresh_thread.start()

# # ---- Start car refresher thread (refreshing 10 cars every minute) ----
# iaai_refresh_thread = threading.Thread(
#     target=iaai_car_refresher,
#     args=(50,)  # refresh 10 cars per minute
# )
# iaai_refresh_thread.start()

# # --- Keep the main thread alive to allow threads to run ---
# while True:
#     time.sleep(60)
