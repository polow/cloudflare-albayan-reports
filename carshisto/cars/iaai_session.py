import threading

# Ensures only one thread refreshes cookies
refresh_lock = threading.Lock()

# True = cookies are usable
# False = refresh in progress
refresh_event = threading.Event()
refresh_event.set()