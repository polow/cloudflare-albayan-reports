#!/usr/bin/env python3
"""
Async IAAI vehicle detail scraper using aiohttp (improved, resilient version).
Extracts JSON embedded in HTML and saves to a file (progressively).

Requirements:
    pip install aiohttp fake-useragent aiofiles
"""

import aiohttp
import asyncio
import aiofiles
import re
import json
import random
import os
from aiohttp import ClientTimeout

# ---- Configuration ----
INPUT_FILE = "iaai_urls2.txt"          # text file with URLs (one per line)
OUTPUT_FILE = "vehicle_data2.txt"      # output JSONL file (one JSON per line)
FAILED_FILE = "failed_urls.txt"        # file to log failed URLs
MAX_RETRIES = 5                        # retry attempts per URL
DELAY_RANGE = (5, 10)                  # delay between requests (seconds)
CONCURRENT_REQUESTS = 10               # concurrent connections
TIMEOUT = 220                          # seconds per request

# ---- Random User-Agent setup ----
USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 13_4) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/16.4 Safari/605.1.15",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
]

def get_random_headers():
    return {
        "User-Agent": random.choice(USER_AGENTS),
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
        "Cookie": "X-Forwarded-For_IpAddress=41.254.65.24; BrokerPopupIPAddress=704528664-41.254.65.24-704528664; BrokerPopupCountryCode=LY; IAAITrackingCookie=b68e32aa-5166-47f4-b22d-d8f13de66211; visid_incap_2807936=w27aSCimQLarmOP3MAC6OU1TEGkAAAAAQUIPAAAAAAAzYzrQuiJiaO6TjhVTSE9j; nlbi_2807936=WN04N/3w2gEo6oKRxRLPjgAAAADN7IWiBcQw9ynAA1G7Yyj3; incap_ses_1574_2807936=C8TaRJrW9igPQPzyEfnXFU1TEGkAAAAAimaHFPqbwmi2aoV9AOF7Cw==; optimizelyEndUserId=oeu1762677582580r0.9177066369624122; _sfid_4446={%22anonymousId%22:%22f66fc97275bb62c5%22%2C%22consents%22:[]}; TimeZoneMapID=120; kampyle_userid=70c9-16f6-c538-c045-b6bb-9bb2-bdda-7140; URLInjection=; TAsessionID=a0f67919-08a5-465d-8615-2f8c8e3dd6d7|NEW; LAST_INVITATION_VIEW=1762682267008; kampylePageLoadedTimestamp=1762682477626; visid_incap_2831003=k7NFICprTW2cf3Df8PRJx1hoEGkAAAAAQUIPAAAAAABgqTKI29/hs6cBodehNyuc; nlbi_2831003=J8/OG/KFJFrk1+zG4T3pMgAAAAAQdP6X8s5EWaDiDWugAMfE; incap_ses_1574_2831003=k8m8GNKhNjdBPg7zEfnXFVloEGkAAAAAQKq+4tQf/uTWZU8SAaVkjw==; facebook_email=shatalkhair@gmail.com; _switch_session_id=210fcfd8-1454-4b76-bcde-21bdd3a41efa; nlbi_2831003_2147483392=vkTkcdtuTglKhBAi4T3pMgAAAAB4PYm7StrC+18YWQU6M5+q; reese84=3:1o1wCH22We9WjJZNGw0kgg==:os/aIyoIbqZjNgeGg/KkzO7Xor08RLhJDlwGVK87R8GOJF1WWOg8XFvng3oVp4t2zmVNASoEzc5FgMkgP8Fvr6F5J2IAOy20GksGFaNXdGz9YqA6fAWgq5UUBibJAKozMkUkJ505em5XbiDZD0y/l26MEYgaOcM2CPE69ev76h/tVugYpL3zWZBMEq09x3/koDrlU2MFBdc3Nu6WAr5kCqn3e3tndGopy1Qq14DAxDAjDnxvNBzYI/h9j9W0QrNAXGIxc0JPAvx8ChMa9Rv4ZRwop++9ZgWQ2FuOXiZLrZPoV7uZeg7JNirqPTunPCi/f71H9JMw0t+0kaMaNq5pJbmKFgibEwotp3V7dcEPQRHH7TvuWunarfsx0S6fF2mXaZhjwk/4tpy5l9Ss8vMi8engnoTgZAEAQy0/WcdSQsXiu21dBobTAZKYQTMnRGcuLFubVoLWN9rwlqqM0bZdcA==:h+jPXBzsR9Bv6dPRMd6mn1poQ56npiTA2sy6/Dp5k7Q=; .AspNet.Cookies=chunks-2; .AspNet.CookiesC1=CfDJ8DRA0jV6pYhPksRz74aoaTj1lcBqULtFUHpZsTEylvn0Tv7X4fwZP0BHqRuUZe6rXBPVdJRKJVsLX06j9Dpf1Cb94XbnrHDlXA59rTrnC5N213TaB1VB2DMy0T0LTzv8rSCxPjbXWJboeL8F9AFb5U-W1YqVhB9hGorBTxrBH9s4ITHG3vVu-sY7NUOlLRlSl4E2jVz3tdvCvXtgQ6w9QtFUyKEWC2TBGzSYgjVAtF_MNgsY_DkIPhPmemyFHR5YsNlM_K0wC_7FHdH9vGhEvCtLflkD73DqjAWjmNof3w_2tLbT_PlVR0a4aYlC-w7THcAwM7w8PmrCA1grjw-liV6JMN7N3BGHRG3TRYqOviECko2afSeFBWc9qbchKDc6l5ArWBww9o9mzolibKagnIBmHTRbPs454MQJisqlCp5jbm_JGKtmtvxBPRrzTmF8CVqLbmFmTViHpYiKUSRvhQa9TA8hVGKGrfmVoxVXmdlA2Lt6uJt0gNkw4EgZ30ZcnZl1YTSYBtqNir5iYsOZFEqxr3PV1wsutDXFk_9OJKJKC7CBUyZa0t7N-EJtr3LHMlCBHtkepISqaCmpgNnm8M5KHvuNW9t3UToZjLhxjr0CfdduXYMMfX2KG0kVx0kpEkgoeBTfLF7bPj3wNkwD69DTnsKwp0vuyOLLyCYn6AzLIEVHoo6eQCkbE6BLXdvMk6bO40aWKeN5ydEsqGt72jDdMISA-LrYkwsBbFuz6cCF8JFbJgfze2yaE1BSfmPCopN9wkgYBziPItUntUNDkZy89eGdwuKJABcDBQiMPDsvaXsqF6U3whQcoNeomBsuE1TxoJZJ9KZao75QqJXJpjVAMUbm7yWJ6CwhGY81KbHtSRgQSXlNJY-EvpcIbKzcQA9q1W6J2UDM3VB6hoNNEPrNwV7bwC_3sBand-_zTn3JMRyZNmtHyonyAszdujlZRHABLpLMxGd0AXtR4XgNqPeTyxAE-y_U_6O8aOaIC32YCbA5hGDnVePhb6Db_Dw3YiQPkLjvGFUAaR5a_he3laFzx3FuKL2riv3nx5eq9Xm_SN8MYj6nFwAjf6gRIUmd17uIDAa-zjfck2s0D5KlyVOlcj8JyNlXolKHKQ9Mbuv3GYoztWzuDqNa1Z78Ic3u0YJ9kL4gtebxc-giRSIYApsoUi8Jf_6-P5vr0FVdGAPudSqtztUOucqEOn09GYDN7jFqXaD9hAHcAjziVakGXP8aJjuYgdGGlmD4byAFXK0pY6bCBPhl3Up-3qeswHxfhEbZRG-hRLPtB18K0YXvkjvYzdEZ6wz0qr4g6uOTHiXdiK57HRnOJIVCyETMqKn9A9ERBWT944S2XfSW-0KZl5nxgMwhHlgrL5sHTqZpvdo9XTjYCTF0fZdM1rFEF-o6RK9un96jcXs-p3ItHumYQ6R60yj6beDyNoCjnrgljfOpdRBH2SI3fP1aO6MczX-BYqBNhf2cXPFJh5D0QndJTWc_2xEOGmnKq5mH41v3iruCXD8Rre_Yc3n5CyrbndKIfLIITMBQTc0VdPcKFOC13OkQe4cVM-G5LmrRXUZGPu39JtjE9PJFIL7LckybmX8SlkZDfLe0jm_aij9kdJ1A9U70QCfpkdF_RB21i9Wb3z-5hmkZdG1Xh_vNJlchkuTsCE-37EdTUYb5KKmERrH3nl7nOlHlXn8IytFxXQMonf7kATgj4QCXNFcv4xc09GWURJpqFSfkVmbEoUoF_xbCZvl-srS88tIvJId1zvMChUiVx4JAxS7TlZIS6YmfQrA7swM0xmXVtcJdtMLu1EtamXAfM912UL3zj0rFXQYa6vipr08G28i-fKRnUxg2Bw1khxt8x2RXwDwxzYOOS9bleGqHf_wIumkBno6uqC7FyW1RbggWQjz32LsDvEO6S6cLX60szLNboHdNFx8z3pnKjmFfaf11LO-d_mhBQdTAlgS8lkxSOYojoyN0ZKviRt8m8rkcPSKX3N4uOepH-I5wKCeYUXYwsO2ZhwrTcC1QO3lBSXFq3jCwkzQgDNK6dkmLXZiXuQaRMX-0jC6_yT7-olNBZQeAeOTcsd07WecUEhRduIBgyRLZ0Jbfj6zuOkJxzOOgJOufBSaA03ycMQH0VI3qy6zgNP2_02qiqBct4s5iIdsAEBEbdGK2e-3zApQ5_IfyWM2bBKSbEa5-uoIV0zLFTaimF0lQC0hLQJanlvGnFVFuK8K3TDq7wH4_wZKJlq09ItoTdkEIa_X6DPL0nmeeDR6eXIMxOSSnELA41SfNiEZktq-e63UREv0v1MB7kw56FsWYwcWkds-MqXR6oOPJIqJNwIe6WIui9RfX5ri1-_HVw_zP5LKtL8-e7ceBON2IA74dY4BpRuyYc7cKFhG_rVRdmsjojP-yrWzDoBsuxvFtRSjIHz3v26IdrWyP6SkkfMWSlbZxJ4Gr8YXK930ffJ95gdFnfE2R_aEoKa2Shl5RnNZa9m1Pbm2-2LjKC4Ayi97kuyYJwrrOVAT2p4NIfTBbArW7bvreG8UMCGckahEiSk3yJLzxjSZe4n7R_aKY8j37uKYL4LVIwDqVJ6vIOzWhWmM5wzgN5CSu3x9wQnWeojvO_Zt00vtmHjWloFyEsgDnOWbFVbvh5eD6C0aHMl3PSS6YCS7ZaQ8HrQdFY0ckcUANxx0fduuyT3-TvWlGUAPsYw73Y-_0xxge3BFbSnOOliFNLcg3VJVEmzCgOV60n-b-Xr3aUne5TcEb6T_3PEIaWQnMs-lxDMWfKtHRYLmOJ9N4y-9NmJHXGeKfG_JPe6HvKkySZdslSsY1gMs8O_axtogyv3mKuDV1T5pNllvnEaEL-1t90ChesN9ORXcMkgV8WBol9WRBLaJaFLrWoew4-n6OoA9LUY4EguPTpp2fGQcC846co6h_OYdiLIV-3KJLA1OSX93zyTsqHoXAV6O9HmNvTZUh79bpVMW_hwmsKUVdTI-hHxqLKQXUIf-rKqgSSxqsnmP_0PBC4fqrsBNnW6KBlF43rCgkloI-Ivz9g9mwvUQXEUfx0eANyogVXZS09bZdF_O72E3st8z1Js-_eCUZ6Wd1R8jIr3BRGt1mhdhs3Oik1U_sX1kcovopX1-3RxRzC8uOVsiFsujlykhDd_ULmNmHYVUMSR3gjvVrGzLlolI_UiwcZAapbXLp6CaFyLnMKYXJV8QyFUSUSEpMs9n-nipHzzwUbqzk2hN-X3q9RuxZTCfwYGLYPC7LdNQGOIDXgL2GAzj83BllMHIdr4sL2jDIxMKAamY2DGJLNp_ZWeek3AJxGWosQ6C-6BcB6X-Y7vHa3LxLExgb_OaDvydM7qh5dDUph8FtaxEl4QTez5BqIf0wHorPnY2jIGroXCRQOeK3VgqLur3zdsyPp-97icfdk27tfU0nA-Estq0GfJP0ALSm4kovAaUJBMNWW--wLb6f_5vzNHGJSixaTTzXh-XtnMC16XZFJ1A7iFH9tQUP4nyPnRrzuouslc2h9RY6cejFADzv4lxxqLoNzgifm1cKgZUmubPoaC9x3t9UHyDm1PjLkExRjm_7opYD14MKjl9MymYOS6ZWnGAvgZ4Q4sMFufk0EqMGAvEA8RxlNeSOejMtEoAGNgytTpvS5CcHNJGgITLVv6B5vptClUyRPnl1F9_P-_EaNlAUWm2rAHWSQqDItkGfwImaEvXSAXI_-1GvEYQnXp6KZokivouhgtHkSY22w3WXB_33TrGQr7TrHUDdWwntR17FacQo1ILmJp--lWiALAVcOQ7doajA-8fmzUkzjeqgdGW9OFOSs5rnQSqnSsKupEsQ3yxE_bFy6PCrcePSXtfk7vosNtZL5uDUf0SehoF0I4jycw-Bzdn4N_PWYFMVzbUkPrCBx9kkBcOtjIDOzvcy3Pu2DN7L-cmTRS9qhM_cdbUB9ZwmfnNDOs67u7DfBAsbL6jlmbaXUVicMCDUZqtgJMpjKG9PeLdm_V; .AspNet.CookiesC2=6EMFrBpEFfIzRIeVCjQTIhdaGWopepVQv9dQUV4SOafyPQNuuqlTvoaJvG0Ii8koXKKrJtyCm_KmGztVnVxYtksQUmGRUiREwyhhCjvZcOznKf1ceWU_SImJbrJidTaFnrjS82TbK-Kb1RVFAKUFKrj-orA1y0mzf_QYnJ1wkiJARpdPODmyLa7GIecCt66P-135Ak2q2VJ2J6Lw1124iM2Ew6v_0cOUVMIEi54N328WeUwYtvF58hMvz20pVsafQz_NC5rdxdzDQ1stYu3LsJiLDhwPWMdqzp7Pfh5bZyl-P3ObquUeKt5Lt6inAPFgdOGGYwolr29S5MYL_frVXxU6QkIOWYEud0e10Y-fvl9cQBztK4NxAc8g39PUDhJrQhG_qd3wVvOjlc6KkSvS9n-Zakn_jAIf5qMLsaAj17Omkq7smTnbmX-aracNOo-9gipRLUlbFSOIY8docHpbVGn75TcbmTsT3cgkNPefr8kpdK8dWntaPHDUG24CH4scCGCmDNbvDf1bCpevg_VGW1eo_u8NjPRShf_T24NChMSWlbcH6d-mVKPo0RujLadhdanPEaaSxbNZ_j4jC1ZqUUHeAjSpgtQBVWvS8tZ6yJLeOxmtSmgez0GvGpuLeHuI9OOuu3tqYM-38tj_gWkk37xXKED-7SsHaGenlZYBP6qmV0d_FH4ccOm-i47c1BBIPsCM3JXzubw1nhtxq8iHENGPgsWIwR5NbXrJDQuHRdV68Ac_6vw9yNJjJ2HcEF5pBdS4wzHnsw1in3h-9pkO4Fi3c3CKB3cyCygZWHXNcCOOHu3ATmkHgFBp3_ksbEFyAfdW7q_FWMYBnvxjcUWyCZHpw79wkwV5plO6TUwaY7V2HY4xH5As8tFywu1HQLPt3YwvT_UVy5hfLPE725BIgFHUC5A0LnyxFsHbn-J2OijL8_Ij8LAzRzV8YfIGjCCMFzn7xbNz1yYipt9ZAOHE3RcHuZWcfUfCqmcn2N5paqIItGhyk7bpqh4TyP9qNHP_25OdIjV6j4pC3KHvssdfpZv9AAvNhljqWtusQK7mmMipAlZ2t2AybuCsfqeODJV4YaQJ_tnzsmwbrJd0PAtBJeh4MoKhWv0hxcHg8leeCb2-vXoveV9BXyv91cCrTr9uyCS-Tl5O0r8mIMfj32CXJcYjYI1HYaQ63GEyi8-6BBl_8nRyLuYAgqpBgepzamQFOrVwPKJFIoajDOXtmWYaqPSFK_b5FIMk8itt6RhmGAiHonRHfkIVfTuALMMHVF3rpbi2RvMDrbrBpzcsY5KOYtP9jO8aSbYzqXEJWECwunHcfAXpVwfGkkqCdZu7Rxw7rYZysNeu4UK_a7qusdz8JCVpyQTHLEpZfsdaO6k981nPq49Ev3Qm9FU5oc3Y1N1xJqOgpFy3FsPmnqJG2in8dxHNQIY2-1rLmGRoUnFLSyCUgtUVzU18RStaYkatiD_SymNaKtF5w53FIWfNz1qltxT5H8tLxlzLruRLHPHhEMqdBsLDUz8FvB2QnrxGn3Se4Zn6W0DkoFH5KXaxHqOFpFLc5LimpebYbWCXkORscjbYMKsOXiJyTcqfoEJ9AFqDg6GAyeybk_WFHf08YuBEAHx6Ij6fECUvRzuQKbOrnP8fOfgGP6B10jL1ajB73r1shNebo5BYnviJGqgN5RrovljK3SQxP4Ugmru-PM-ujxP9o8UC39PkMM7YRSdFUzSgqXqkwHMnhAjiZz4T7grGwIUmR-EuCPA9-r3psKBEIplgSYB1wdyZ09b4R9XIEko4D4YT6xcF_912AyiLKVf0SQZKhpu7jKALE1OfRBh_TBV4Wkio7sbznC9A4SAUsdN_46-lvQ5RhR2pKFZpHJSwj5-HfSQR8i6l3gZNo7bMUkDvlhs15mGwmBp6hCJWZj0daZyO7rquCrohBG05J32yINTQmNU-DtOtHlJfh4Ltuae7ylJC4tS-8Z0lsBvotDH0fDYi8s3ZhiCfzx_VYGBKhLJsCc01QBNC9c5bJ-vyFySB0HTip33-vVYOWIBChgUmG81gM-FkvAsrZc9jSoIOIHwHNRK6dlRTMYNvhiyabJ5x8BNTooUcm2_udPcMm8OstDlM_azwER21FMLoVyf8h2svz7w6VrXfGQGACJCbPtAFDF1NuGKQOkehSmed2UT_gM7wWgjejnYp0BltzKLcMCwOu0ISOLU4TqYD_REOgB7KlZxmdI_vydN9nHzHQiF39hETf7hkeA5W-N5wGWHIGaWcI_cY7X_jTehRlQ8FKkNweZYzlBjeWHnFJfn4n9j4aDD1FpphXlQBZ1aq-HQIukoOCX2947F3io1Ago1bUNfIeMkfVu8oq0oUNL-zaYS93Gzr7mep3-CJ0-N9m-xpSKdTfG94b68WkJD_MhB1QIvw_bSHcemVFOicRhdwo4y4PB0JTsJxcJ8GawVTl4Q_RWE-K7C-29Tn4KHSvzaT3F7DTrZnMms_LT4mSOAVGrIJOAaEbxL3iy3kgXwP6Cha3X8-w1u4r7gqInz-Jjl5V24wl3yD8fjo6D9Z3mp_DBlaF1IcuuMAYuPA6utiL7HnoqMFLP6ELHHP4Nx3BR9T2jSwQGt3nr00JlNvgoTlfhJVQ0qz-I7Ih3hK6Ln4ovKX2ilGuY; BuyerSegmentation=PUBLIC; .AspNetCore.Mvc.CookieTempDataProvider=CfDJ8DRA0jV6pYhPksRz74aoaTjoofLpZKUoOJDD26JiQSfKP95hR5_71UlFtO-qIKEEgxW3DJ_K3Lz-x_EfvKsLB8d95Mz0OYBZtFS-4OedLpTQ2K-I3napR4NgyYW33SPjmLNQctHfRYqsGMcSYjozR7Ie5KIu9aSBN2CD3ZijxSN2LoudhON6IPCM3Mv41ubtxWicJC9gAjYmWz42xeRg9TQMshMzxi93HTLkz4OacIVeUXPWFgQp6oiPWLVripV1rEFcH5IWK7c8RombteVc4KVbmKMjCS3w4gswUDhYNlmY; _evga_4ff5={%22uuid%22:%22f66fc97275bb62c5%22%2C%22puid%22:%226Lh0Gp18jopH_txd1pD0VeTk6_1CC4O8j8WmwFHf9l5tGaJUmYVNl2VvsWbGOvkFMX2UVTR9qUBfq7OKT9B2x0tH_p5UfbHYJB1yUTtkYgMN2pRiP1j_ZTMKzxw2P7cMVQTYXwa7sVWcguG1UAhuAQ%22%2C%22affinityId%22:%220hn%22}; kampyleUserSession=1762683027727; kampyleUserSessionsCount=17; kampyleUserPercentile=7.983517310011246; notice_behavior=implied,us; _uetsid=a54168a0bd4711f0967db587916200cc; _uetvid=a5418ad0bd4711f0a93f879649e4f245; nlbi_2807936_2147483392=2FBTXvFzWi65GLK/xRLPjgAAAAB2lEiCW/zNkBEhn8blWRgl; optimizelySession=1762683039094; cto_bundle=8x3HMF96TTY5SHBITHBxVmIlMkJsY2swNnJNOFVSJTJCcWVBcTNGUXglMkJFaGRjZ3F1cDZXSSUyQmNqWWdHaFdKNk5NSFR3OHdFR0l5R0JqRWlYT09OcUxoaVJjMVJiejhiTFk1dG1hRVFYWWZwbTdsbFVFbm1OMGcwUEh4ZWhNT1FpeEF4d2QlMkZKTm1sUDVkelZzRkFxN0NRN1oxT3JPcGZnJTNEJTNE; kampyleSessionPageCounter=2; _gcl_au=1.1.138038664.1762677587.1606006613.1762682978.1762683039",
        "Referer": "https://www.google.com/",
        "Connection": "keep-alive",
    }

def extract_json_from_html(html):
    """
    Extract JSON embedded in <script id="ProductDetailsVM">...</script>.
    Returns JSON text or None.
    """
    match = re.search(
        r'<script[^>]*id=["\']ProductDetailsVM["\'][^>]*>\s*(\{.*?\})\s*</script>',
        html,
        re.DOTALL,
    )
    if match:
        json_text = match.group(1).strip()
        return json_text
    return None


# async def fetch_url(session, url, index, total):
#     """Fetch a single URL and return extracted JSON or None."""
#     for attempt in range(1, MAX_RETRIES + 1):
#         try:
#             headers = get_random_headers()
#             async with session.get(url, headers=headers) as response:
#                 html = await response.text()
#                 json_text = extract_json_from_html(html)

#                 if json_text:
#                     # Progress message
#                     print(f"✅ [{index}/{total}] Success on attempt {attempt}: {url}")
#                     await asyncio.sleep(random.uniform(*DELAY_RANGE))

#                     # Write immediately to file
#                     async with aiofiles.open(OUTPUT_FILE, "a", encoding="utf-8") as out:
#                         await out.write(json_text + "\n")
#                     return True

#                 else:
#                     print(f"⚠️ [{index}/{total}] JSON not found in: {url}")
#                     break  # no need to retry if HTML is valid but JSON missing

#         except (aiohttp.ClientError, asyncio.TimeoutError) as e:
#             print(f"[{index}/{total}] Attempt {attempt}: {type(e).__name__} - {e}")

#         await asyncio.sleep(random.uniform(*DELAY_RANGE))

#     # If all attempts failed — log URL
#     async with aiofiles.open(FAILED_FILE, "a", encoding="utf-8") as f:
#         await f.write(url + "\n")
#     print(f"❌ [{index}/{total}] Failed after {MAX_RETRIES} retries: {url}")
#     return False

async def fetch_url(session, url, index, total):
    """Fetch a single URL and return extracted JSON or None."""
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            headers = get_random_headers()
            async with session.get(url, headers=headers) as response:
                html = await response.text()

                # 🚫 Check for sold/removed vehicle
                if 'Vehicle details are not found for this stock.' in html:
                    print(f"🚫 [{index}/{total}] Vehicle sold or removed: {url}")
                    async with aiofiles.open("sold_or_removed.txt", "a", encoding="utf-8") as f:
                        await f.write(url + "\n")
                    return False

                # ✅ Try to extract JSON
                json_text = extract_json_from_html(html)
                if json_text:
                    print(f"✅ [{index}/{total}] Success on attempt {attempt}: {url}")
                    async with aiofiles.open(OUTPUT_FILE, "a", encoding="utf-8") as out:
                        await out.write(json_text + "\n")
                    await asyncio.sleep(random.uniform(*DELAY_RANGE))
                    return True

                else:
                    print(f"⚠️ [{index}/{total}] JSON not found in: {url}")
                    break  # no retry needed if page loaded but JSON missing

        except (aiohttp.ClientError, asyncio.TimeoutError) as e:
            print(f"[{index}/{total}] Attempt {attempt}: {type(e).__name__} - {e}")

        # Exponential backoff
        backoff = random.uniform(*DELAY_RANGE) * attempt
        await asyncio.sleep(backoff)

    # ❌ All attempts failed — log URL
    async with aiofiles.open(FAILED_FILE, "a", encoding="utf-8") as f:
        await f.write(url + "\n")
    print(f"❌ [{index}/{total}] Failed after {MAX_RETRIES} retries: {url}")
    return False


async def main():
    if not os.path.exists(INPUT_FILE):
        print(f"❌ Input file not found: {INPUT_FILE}")
        return

    with open(INPUT_FILE, "r", encoding="utf-8") as f:
        urls = [u.strip() for u in f if u.strip()]

    # Deduplicate
    urls = list(dict.fromkeys(urls))
    total = len(urls)
    print(f"📋 Total unique URLs to process: {total}")

    connector = aiohttp.TCPConnector(limit=CONCURRENT_REQUESTS)
    # timeout = ClientTimeout(total=TIMEOUT, sock_connect=10, sock_read=20)
    # timeout = ClientTimeout(total=90, sock_connect=20, sock_read=60)
    timeout = ClientTimeout(total=220, sock_connect=60, sock_read=120)

    processed = 0
    async with aiohttp.ClientSession(connector=connector, timeout=timeout) as session:
        tasks = [
            fetch_url(session, url, i + 1, total)
            for i, url in enumerate(urls)
        ]
        results = await asyncio.gather(*tasks, return_exceptions=True)

    # Count how many succeeded
    success_count = sum(1 for r in results if r is True)
    failed_count = total - success_count
    print(f"\n✅ Done! Processed {total} URLs.")
    print(f"   ✅ Successful: {success_count}")
    print(f"   ❌ Failed: {failed_count} (logged in {FAILED_FILE})")
    print(f"   📄 Output saved in: {OUTPUT_FILE}")


if __name__ == "__main__":
    asyncio.run(main())


# #!/usr/bin/env python3
# """
# Async IAAI vehicle detail scraper using aiohttp.
# Extracts JSON objects embedded in HTML and saves to a text file.

# Requirements:
#     pip install aiohttp
# """
# import requests
# import time
# import random
# from fake_useragent import UserAgent
# import aiohttp
# import asyncio
# import re
# import json
# import random
# import os
# from aiohttp import ClientTimeout

# # ---- Configuration ----
# INPUT_FILE = "iaai_urls2.txt"          # text file with URLs (one per line)
# OUTPUT_FILE = "vehicle_data2.txt"      # output text file
# MAX_RETRIES = 1                        # number of retry attempts
# DELAY_RANGE = (3, 5)                   # delay between requests (seconds)
# CONCURRENT_REQUESTS = 1               # limit concurrent connections

# # ---- Random User-Agent setup ----
# USER_AGENTS = [
#     "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
#     "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
#     "Mozilla/5.0 (Macintosh; Intel Mac OS X 13_4) AppleWebKit/605.1.15 "
#     "(KHTML, like Gecko) Version/16.4 Safari/605.1.15",
#     "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
#     "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
# ]

# def get_random_headers():
#     """Generate random realistic headers."""
#     return {
#         "User-Agent": random.choice(USER_AGENTS),
#         "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
#         "Accept-Language": "en-US,en;q=0.9",
#         "Referer": "https://www.google.com/",
#         "Connection": "keep-alive",
#     }

# # def extract_json_from_html(html):
# #     """Extract JSON text starting with {"$id": and ending with the matching curly braces."""
# #     match = re.search(r'(\{\s*"\$id"\s*:\s*"1".*?\}\s*\}\s*\}\s*\})', html, re.DOTALL)
# #     if match:
# #         json_text = match.group(1)
# #         return json_text.replace("\n", "").replace("\r", "").strip()
# #     return None

# # def extract_json_from_html(html):
# #     """Extract JSON embedded in window.__INITIAL_STATE__"""
# #     match = re.search(r'window\.__INITIAL_STATE__\s*=\s*({.*?});</script>', html, re.DOTALL)
# #     if match:
# #         json_text = match.group(1)
# #         return json_text.strip()
# #     return None

# def extract_json_from_html(html):
#     """
#     Extract JSON embedded in a <script> tag with id="ProductDetailsVM"
#     """
#     match = re.search(
#         r'<script[^>]*id="ProductDetailsVM"[^>]*>\s*(\{.*?\})\s*</script>',
#         html,
#         re.DOTALL
#     )
#     if match:
#         json_text = match.group(1)
#         return json_text.strip()
#     return None


# async def fetch_url(session, url):
#     for attempt in range(1, MAX_RETRIES + 1):
#         try:
#             headers = get_random_headers()
#             async with session.get(url, headers=headers) as response:
#                 response.raise_for_status()  # Raise exception for 4xx/5xx
#                 html = await response.text()
#                 json_text = extract_json_from_html(html)
#                 if json_text:
#                     print(f"✅ Fetched JSON from {url}")
#                     return json_text
#                 else:
#                     print(f"⚠️ JSON not found in: {url}")
#                     return None
#         except aiohttp.ClientResponseError as e:
#             print(f"[Attempt {attempt}] HTTP Error {e.status} for {url}")
#         except aiohttp.ClientConnectorError as e:
#             print(f"[Attempt {attempt}] Connection Error for {url}: {e}")
#         except asyncio.TimeoutError:
#             print(f"[Attempt {attempt}] Timeout for {url}")
#         except Exception as e:
#             print(f"[Attempt {attempt}] Unexpected error for {url}: {type(e).__name__} - {e}")
#         await asyncio.sleep(random.uniform(*DELAY_RANGE))
#     return None

# async def main():
#     if not os.path.exists(INPUT_FILE):
#         print(f"Input file {INPUT_FILE} not found!")
#         return

#     with open(INPUT_FILE, "r", encoding="utf-8") as f:
#         urls = [line.strip() for line in f if line.strip()]

#     connector = aiohttp.TCPConnector(limit=CONCURRENT_REQUESTS)
#     timeout = aiohttp.ClientTimeout(total=30)
#     async with aiohttp.ClientSession(connector=connector, timeout=timeout) as session:
#         tasks = [
#             fetch_url(session, url)
#             for url in urls
#         ]
#         results = await asyncio.gather(*tasks)

#     with open(OUTPUT_FILE, "w", encoding="utf-8") as out:
#         for json_text in results:
#             if json_text:
#                 out.write(json_text + "\n\n")

#     print(f"✅ Finished scraping {len([r for r in results if r])} pages. Saved JSON data to {OUTPUT_FILE}")

# if __name__ == "__main__":
#     asyncio.run(main())


# import aiohttp
# import asyncio
# import json
# import re
# from fake_useragent import UserAgent
# import os

# # File containing URLs (one per line)
# URL_FILE = "iaai_urls.txt"
# OUTPUT_DIR = "output_jsons"

# # Ensure output directory exists
# os.makedirs(OUTPUT_DIR, exist_ok=True)

# # Initialize UserAgent
# ua = UserAgent()

# # Read URLs from file
# with open(URL_FILE, "r") as f:
#     urls = [line.strip() for line in f if line.strip()]

# async def fetch(session, url):
#     headers = {"User-Agent": ua.random}
#     try:
#         async with session.get(url, headers=headers, timeout=10) as response:
#             html = await response.text()
            
#             # Extract JSON from <script>
#             json_match = re.search(r'window\.__INITIAL_STATE__\s*=\s*({.*?});</script>', html, re.DOTALL)
#             if json_match:
#                 data = json.loads(json_match.group(1))
#                 filename = os.path.join(OUTPUT_DIR, f"{url.split('/')[-1]}.txt")
#                 with open(filename, "w", encoding="utf-8") as f:
#                     json.dump(data, f, ensure_ascii=False, indent=4)
#                 print(f"Saved: {filename}")
#             else:
#                 print(f"No JSON found in {url}")
#     except Exception as e:
#         print(f"Error fetching {url}: {e}")

# async def main():
#     connector = aiohttp.TCPConnector(limit_per_host=10)
#     async with aiohttp.ClientSession(connector=connector) as session:
#         tasks = [fetch(session, url) for url in urls]
#         await asyncio.gather(*tasks)

# if __name__ == "__main__":
#     asyncio.run(main())


# #!/usr/bin/env python3
# """
# Scrape IAAI vehicle detail pages, extract embedded JSON objects,
# and save them into a text file (one per vehicle).

# Requirements:
#     pip install requests fake-useragent
# """

# import requests
# import re
# import time
# import random
# from fake_useragent import UserAgent

# # ---- Configuration ----
# INPUT_FILE = "iaai_urls.txt"           # text file with URLs (one per line)
# OUTPUT_FILE = "vehicle_data.txt"  # output text file
# MAX_RETRIES = 3                   # number of retry attempts
# DELAY_RANGE = (0, 0)              # delay between requests (seconds)

# # ---- Random User-Agent setup ----
# ua = UserAgent()

# def get_random_headers():
#     """Generate random realistic headers"""
#     return {
#         "User-Agent": ua.random,
#         "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
#         "Accept-Language": "en-US,en;q=0.9",
#         "Referer": "https://www.google.com/",
#         "Connection": "keep-alive",
#     }

# def extract_json_from_html(html):
#     """Extract JSON text starting with {"$id": and ending with the matching curly braces."""
#     # Find the main JSON section in the HTML (greedy match with balance assumption)
#     match = re.search(r'(\{\s*"\$id"\s*:\s*"1".*?\}\s*\}\s*\}\s*\})', html, re.DOTALL)
#     if match:
#         json_text = match.group(1)
#         # Clean up escape sequences and whitespaces
#         json_text = json_text.replace("\n", "").replace("\r", "").strip()
#         return json_text
#     return None

# def fetch_url(url):
#     """Fetch a single vehicle page and extract JSON data."""
#     for attempt in range(1, MAX_RETRIES + 1):
#         try:
#             headers = get_random_headers()
#             response = requests.get(url, headers=headers, timeout=20)
#             if response.status_code == 200:
#                 json_text = extract_json_from_html(response.text)
#                 if json_text:
#                     return json_text
#                 else:
#                     print(f"⚠️ JSON not found in: {url}")
#                     return None
#             else:
#                 print(f"⚠️ {url} returned status {response.status_code}")
#         except Exception as e:
#             print(f"[Attempt {attempt}] Error fetching {url}: {e}")
#             time.sleep(2)
#     return None

# def main():
#     with open(INPUT_FILE, "r", encoding="utf-8") as f:
#         urls = [line.strip() for line in f if line.strip()]

#     results = []
#     for i, url in enumerate(urls, start=1):
#         print(f"({i}/{len(urls)}) Fetching: {url}")
#         data = fetch_url(url)
#         if data:
#             results.append(data)
#             with open(OUTPUT_FILE, "a", encoding="utf-8") as out:
#                 out.write(data + "\n\n")  # separate entries with a blank line
#         time.sleep(random.uniform(*DELAY_RANGE))

#     print(f"✅ Finished scraping {len(results)} pages. Saved JSON data to {OUTPUT_FILE}")

# if __name__ == "__main__":
#     main()
