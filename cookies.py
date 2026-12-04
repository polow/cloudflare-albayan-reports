import json
from pathlib import Path

import requests

STATE_FILE = (
    Path(__file__).resolve().parent
    / "storage"
    / "copart_state.json"
)


class CopartSession:

    def __init__(self):
        self.session = requests.Session()

    def get_session(self):

        with open(STATE_FILE, "r") as f:
            state = json.load(f)

        for cookie in state["cookies"]:

            self.session.cookies.set(
                cookie["name"],
                cookie["value"],
                domain=cookie.get("domain"),
                path=cookie.get("path", "/"),
            )

        return self.session

# import json
# from pathlib import Path

# import requests

# STATE_FILE = (
#     Path(__file__).resolve().parent
#     / "storage"
#     / "copart_state.json"
# )


# class CopartSession:

#     def __init__(self):
#         self.session = requests.Session()

#     def get_session(self):

#         with open(STATE_FILE, "r") as f:
#             state = json.load(f)

#         for cookie in state["cookies"]:

#             self.session.cookies.set(
#                 cookie["name"],
#                 cookie["value"],
#                 domain=cookie.get("domain"),
#                 path=cookie.get("path", "/"),
#             )

#         return self.session