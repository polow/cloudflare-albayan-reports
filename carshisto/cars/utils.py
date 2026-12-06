from django.conf import settings
import os, requests, lxml, json, time
from iaai import getCopartCookies
from bs4 import BeautifulSoup




REQUEST_TIMEOUT = 60
IMAGE_TIMEOUT = 15



COOKIE_FILE = os.path.join(
    settings.BASE_DIR,
    "cars",
    "copart",
    "storage",
    "copart_cookie.txt",
)


def runCopartCookieUpdater():
    with open(COOKIE_FILE) as cokz:
        cokezz = cokz.read()
    return cokezz

def runIaaiCookieUpdater():
    print("getting cookies from txt file iaai")
    with open("./iaaicookie.txt") as cokz:
        cokezz = cokz.read()
    return cokezz

iaaiHeader = {
    "Cookie": "visid_incap_2807936=VRU8kISlSZCq7zKAeJtmPeD2LWYAAAAAQUIPAAAAAAAlcnJELAx9rKhR3ZO0ehRG; _sfid_4446={%22anonymousId%22:%22ee5671f3295871ec%22%2C%22consents%22:[]}; TimeZoneMapID=120; mdLogger=false; kampyle_userid=e8ac-1aab-90f9-31d3-f665-8218-ce46-87d3; LAST_INVITATION_VIEW=1714288489858; DECLINED_DATE=1714290830905; visid_incap_2831003=CqMuYQ4mRjy5vLQgT/jGz90CLmYAAAAAQUIPAAAAAABbdwvd/oj83b1tYaOq6xAG; OptanonAlertBoxClosed=2024-04-28T08:04:29.725Z; actualOptanonConsent=,C0001,C0002,C0003,C0004,; _fbp=fb.1.1714291471067.1565504791; FPID=FPID2.2.u7KLfyDxyekRGqn6OeyrHSlgLLK0kXfn9OTiYZ%2FoOi4%3D.1714291470; MVCountry=US; MVPageSize5ec401a3-7227-40e0-bba4-f5f62233d305=25; MVSort5ec401a3-7227-40e0-bba4-f5f62233d305=AuctionDateTime%2BFalse; MyStocksOnly5ec401a3-7227-40e0-bba4-f5f62233d305=False; ShowSmartBidOnly5ec401a3-7227-40e0-bba4-f5f62233d305=False; MVWhoCanBid5ec401a3-7227-40e0-bba4-f5f62233d305=; MVAuctionDate5ec401a3-7227-40e0-bba4-f5f62233d305=4; MVBidActivity5ec401a3-7227-40e0-bba4-f5f62233d305=7; BVBisStatus5ec401a3-7227-40e0-bba4-f5f62233d305=3; MVBranches5ec401a3-7227-40e0-bba4-f5f62233d305=; MVMarket5ec401a3-7227-40e0-bba4-f5f62233d305=United%20States; _pbjs_userid_consent_data=3524755945110770; _pubcid=8a1c8780-cdd7-49bb-a350-f0292224e8ed; _gd_visitor=e7477637-9061-4ce6-8656-ec11a8a051b8; __qca=P0-343918809-1714399314729; _cc_id=a91d68a0118978213433975283a328a1; panoramaId_expiry=1715004115470; panoramaId=e6e49e2a43baf94b8fe41025237a185ca02c36dbda0f677f60db3aa83cb07d4e; panoramaIdType=panoDevice; pbjs-unifiedid=%7B%22TDID%22%3A%22a716ece3-2673-4d7f-bed1-975f1845ed18%22%2C%22TDID_LOOKUP%22%3A%22TRUE%22%2C%22TDID_CREATED_AT%22%3A%222024-03-29T14%3A01%3A59%22%7D; visid_incap_2828227=3qto8zGPTtWreSwbThv1AmrxMGYAAAAAQUIPAAAAAADIGpiH1XzOGB3KfN+E0usA; _evga_4ff5={%22uuid%22:%22ee5671f3295871ec%22%2C%22puid%22:%22egnxr5px0MY96Jlnm8lh_gDnmNvaUqY9I-GIH5kgtTcysVylQswahdkZxqlxaHF6BHobp9G9ZRrospNxbxO85cdmNflMn4dub4qEYUxvI0LBvxM8VkrskPWEz22iQG9Jxk8r91uTfWbhKXPeaW-c0Q%22%2C%22affinityId%22:%2203j%22}; _gid=GA1.2.202801874.1714594346; SearchZipCode=; LanguageCode=; URLInjection=; __gads=ID=2218f9460e8d4628:T=1714399316:RT=1714767618:S=ALNI_MbXu08HbeDsISdMFNt80KSRoOcAMA; __gpi=UID=00000d6948d442db:T=1714399316:RT=1714767618:S=ALNI_Ma_V5hTqbuPMk8cHJMxyEeF2d07Cg; __eoi=ID=4c5ee519fb39310b:T=1714399316:RT=1714767618:S=AA-Afjb8kztuuSNKXsDlWwTs5Cc0; cto_bidid=G8YGr18yZ2dIOUR2dEZVMGVyUG4yTGJla1RuT2xMTlV2Y242Mk40ZGJ5JTJGdnVkMXFDWkQlMkZmWGdHWnc3RDR2TjRNVHkxQ3dNcGslMkYxbmw1WDh6TkdqR3RxNjBVRGEyTFlSVjQzZ1hMZlpKNCUyQnVtUnRJJTNE; FPLC=E9UHB2Qo9WhHMvRm%2FOR6y4anUAt%2BXFjrgJ4GzQBtVEXstCq1lJPlQLYGTwFSLNxzz6RBwtmjab18D1MkNIz3w7W5CMkJxz3k974Jib4ZtFon5LmhmJy01OEQMBg7yA%3D%3D; URI=1ffXAUuXdQ20z2skWlG3sMrMeEi%252fwG4sCxX8guCVOtA%253d; X-Forwarded-For_IpAddress=165.16.99.141%2C%20149.126.78.14%3A20188; BrokerPopupIPAddress=2769314701-165.16.99.141-2769314701; BrokerPopupCountryCode=LY; IAAITrackingCookie=9308f4bb-d363-4132-a452-314210e50a4c; nlbi_2807936=oZPDWoesZxvvqLfqxRLPjgAAAAB/lW7fxUVN6yOwQsUbp3KV; incap_ses_727_2807936=I6V2a/sJ9XU47atJr9IWCsQwN2YAAAAAl4NbiyPQX22TFTg17cdrjg==; _clck=nmegpy%7C2%7Cfli%7C0%7C1579; nlbi_2831003=VPc1KuFL3jvikwCQ4T3pMgAAAAAcM6CvlauxPB6TbLb37ZvC; facebook_email=shatalkhair@gmail.com; .AspNet.Cookies=chunks-2; _gtmeec=eyJlbSI6IjdkYjIzNGZiNTcyOTg1NWJmZTg4MTNlNGYwZmZhMWNkMDczZTA0NjgxYWVkY2JlMjEyZWVkMmY3NzA3YzQ3NDkifQ%3D%3D; incap_ses_727_2831003=xxwkZl4j4UnuWdFJr9IWCj9EN2YAAAAAkNh1EIx8WSHcLjMY9RnP+w==; last_viewed_page=%2Fsearch; ZipCode5ec401a3-7227-40e0-bba4-f5f62233d305=; kampylePageLoadedTimestamp=1714899107222; kampyleUserSession=1714901677350; kampyleUserSessionsCount=37; PrevKeywords=azera%2Camg%2C39215488%2C39215858%2C39588120; kampyleUserPercentile=68.95360446457406; facetPanelStatus=open; reese84=3:YFh3GNkDsjiez5muRXVSTQ==:a7n718/kPxyEf0ttgR/7zNa1az3WxIXVc3qZ9C+9Fb7CbVgbNUDWf4d5JoiTbxvDhaCyW+bmwzniYE98uz4B9ZjNJofTy8vTmk3wVGluwD8zczoznptV6K5nglCN8B1Baw2D0weSqDtSusNBCdFof5Sq2o1Ge5k3GxySqy47viJjGVSk24eSmdM7k0+UFh/GQQn9Pc/yJiISynqp7H49gGLu2w9Rbnas8QYZqWMmzLMXo5V3X/cMdBckrFAC8WHY/o+2O3luOeE9vrgw0Dfw+qU976ctfyIPon59y4gK4Bwfn3bfpgF224+pEr3swEQNKN8l0pIVhS95mUY3TKPEthyyOVata2TgnmeojeSCydFOv/KBsW28ClhOibpmom9X8NRwK8sflHS88V9kPuz8TTQxBq8pBJBZ2wddUyoZAv+aqK+3IjI8FbzupIGkok2tI1BAUhwtj3tVwFs7cXG0hw==:nFWlpxvl6aC/FV3RY7+c1gLWG1/uuzdQy++iuiJMB1c=; .AspNet.CookiesC1=CfDJ8P2unZK0ubFGiaBw1Ydp8LKXo82uQ8asqXb3J0ylKcDEe7T1fKQcDY7Q_9YnkO-UPUi_UuiHUCV6jlduq-gv9Ls7Ed3nPCSPb5_eorMX6txVkBhtxu6DG72Na9gbjrdyXgHPozUvY5mDg2DnuimfJl_poAuebqR0FDKfDqbLMvsli-flg-bWfVTdh5S51pwNGbhRCXgBryNkWS5066CBYyRWjBk47Tv2caAtOv_XSOujomYZJOvvNPrsBXzGThWO4phuKzoGm91ZEEDUULWqv5ua6x5-TGAMZcjsLLH-hMbf8VzrfsCLS-vdfVLrMuulmtMc0xnZuyaK2rWPsCWCa_2NvaZel4DUMoKCsNxQQ3c78C6jFFzH-hqIM62ur44VE0uX2PXoZtArzyDjhPn68u_SPPIoOMLo3qZfg1223G3RfrXE2xdX1uLY78y9n_KjuvJ4Y3JKN27hqe5PCWGo1k36z5iG_TApIr_aElU31wRjMRX_ETMFDnXur28THJlJCWGFM9E7NNTfuVM6QF1NzIblCojnTDMmVrfommPOAFQZYn48A8Su3VgnwBHtCEPw5xYpgXUdSUU4Z3Q8dHCBvG9zwImAuQ8kc7RHxcrpafum3IVyF6VTB-Rsx4j-ib0JOTzkbokKEYqK8OwdL0qdI1Bktx0BwU60lf0n2YqFbGF28hUzttKmUtCOhNiMH8WjSCtbiqtKVrEg4W7Z7uPZOr3-T-9p2ciikwmDrkp1jiZLUuLVHLsuFof-B5m7jOIbx7LH35Veg4chznZV9zrUBtgwXjQG3tvNeOcbq31x-QOUqIhmLkDNXbuuU6jPMmZ3y6YhUj_2OTjg5xfBaD61l_JY26VfJygtRsf9uIjR6uZwnieep4EmGyXT23jdqskn0vAf8Pf1CmyYaeyWOe8IzLB3hhQtmWJoYNQCxc1zNUG2XxPhPLRJAUFlnSNlgEUXAgy_n78hotQCl7RgoEl9L3MzAR1-D3MwFSa4msWaG7nu3CispZBtMvtGsxx9NUeP7KuNqIWgE6uSLWr2WcD1gNSfPpgLK0Iw9phh0aNQQ8GbxlqsLbeBL3fv8wvOadGJqAUr13w6QZpjoyP06gbC5eeQpfY3lMmxSUKDGC5HTeuswXihD24atRnLuJZdF9uLbBztFt8ouVkiHANsi1CznVo2rd3mrRZvF2rUQk5oWVRm1Sh6hSRYWlIu2HHBX8a02Lg15oXRXcyvZ-Pfn09DfqbKvknuyVrgG4cKxqB-V6lrbqentVd3pjxU8kC-0dRJovI86rpJmSLa7tjrdMlNXnLMwwXvXzat8P-AzTeG8BvGmV__ZkqKRobRAI9TiQOhSBoUXxseCV_uhKdNYALiC6CkZYIwXKSEWaUK5UKU3hLGNYlaIvLOVOqDqgqnu53rXyjTOie1XhmNMSx1qeXCE-WKZw5n_m750opynD_6Y_cZs-zfg-Xab1mHGvazdCpb_bD_ZNwC5afRrknEBn3nGFi4b3u5pcJH0sLrbEc0YuLMSkZUnGUsaSk-zkQfqQHLoQbEjK-Ge7_7lQmQJD8BrlrMv_P9-wmm5sXT7jmY85qpEiuYZq_sAhRelAr9aZJh2uP1sTR4YgPx15NFOR_xw6oIUlIkKChEUC_Smw-J4ByMonkWA0Q4T_6jYFci20HJj0wBEu6ZpFlmxpJdSpDpoYjAjcuJUkbDT0hRfHoOES3wvDZ7MMGgK7U_H2ZIkUisKdhfS_HJ2dibKZw5IqlQi80pycPjnepFkWyO4yaYapdsf2FMclnK8SecptRZpQNSNeZOv8h-34hjngmBg7lNqcMH19oOuzFMm26GUs5Fdzhaffmolr8DvuHSB4a7Yi1hjngRDETlXBxFoUjpOLZlua-YSsjJ4Ol3xHAbMFg0ztevXSTMtQiB95FFTyr2NLbJXzmV3EkyxukrpiSGH_AIoTG8mcoES-Jx2g5hGwLzL5l32nkXbUFaYVyOw2ksiWiYeJvyfa_gPG4FVCUCx4jAIzBwbTQegvp2KhRFaO2WUv8jS4jxRH4pLI1T57KAZWSkuGW3qiIb6BvoUkty7jPXsW7JVB6TgTwz5iBXp0U94ngJciU6nrdaC469XrFeJDYrR-vgzi6_phc4RCw6hwc1wia5upnfiYkOsSVkcEvR4zH6gjHTMoTlpT3GtjLUcuzLCbDu_DK8b83o0Z_LbU0CN9C3PvecpfysbNIBWfALzI0g48hty7jnTxOQWr0Otx3wGjzmr-Im05lA-yIW16eya665uWpmHUfVlys7dpCaUhzRVYE6v3J8WRjOquke_y2pCLvq7ZryZpwkSCQyuK-huWhmvUZ_LZR2bho68eG5Ky7EehjHQLB_E3OHaDZbPHs9GQiJ5EnElJ2jAFlJIO4O56xaXANcqpPtOSr08e3euR84DQ55E15wcbWyPxksPX5rFJDbsBZEPObhcZfjTbJsBgYaMZYMlb7wDKLvBC56Tn91OtA6AdS-EcxEiy0GXge-Hl014oc4tkdSw_4Dio7MV9-U4oU77fMPLTlKyXop06XNIHNDT8V7lmVPOBHr82sHyUiHUnkd2gol-9hRBQmg983VmKrIjW5GFtI5ixGtBZxy6BOsigj1TViQuwgDzIUd6MOXKBp3W3mzRmirs7M_Sy2ESCEx9aPBJb2Ns5VL78uUxIfU6uKsteyQok4vPU_jRrg41i36GSBhkSgrSyPHvwAojdDlAyiGg7wpQIBK3ZlmfRe6ioOYB1sl6ohf1xNb1MYzzDWCeYM2djQwKIz3dkaDn7eIj9O9wpMcegnt-1OiIWvFNUpeDW2u5wrk0KW0Rklf2yRj9_fV4ZPITpETWjz7sGgHsAxBDxHy0-4s0GkEty0XanhhzE8Fzxrjx_ONpGcyWI8tusXlt6VVxdPXVDdYO83I6_IxEM4FkVnujaGNoq283Ptj1ivNr_dDBz6vu2Xqt_qBr7Xeu4lu7znkwTnxz1AAo2dvhVy28qONooIvuazbMRA2dW6eLYeP5xO7BXcXoMRZok3YzPj1A8LvwmbYZpNoc-mQFzsV9N54nDdaFvCzn1cGwUPgoKl9B44pvdwyudzlL074ClU-R5ikWWFqXroXsA8Y_w7eoLhVjxuXZhWLOYu4NdamRhheskNbL9opt6xkUcqUy1oM1k6zim1sTDsntYwR1-Br42sWVDGZ7ybT7QDhO_HrxCbNxVempE8y44EdeWDMTiPB6do57AZ2t-lq0ok4kSlsw-gE_OGfQneR-KPuXNDaHKBaoJ4xeJEDbWrKJfky1kU6mhRIvlGDQTtMLPUS97ASMJxShgy6h4NcwX2Lthb2ZceVjx29YBQYwNzMUMhlBFJnQy4dPhOjPq51j0cC_Ad4KnXiv1mY5LIrqxtn_Ek4QEl8lKdllR-kht8dJqNXbNcWYCy2Gr9pVrnYTYAFNTG7RJJGp-E74oXQJuRw42IQTNKXwX8PO7hspnbsEK_z5DLn_AJkEqg_1a8nIa5Eopf2GhO22nUGrG7M8v-MkSRdL3LfsLSn1zqp0hRDd1BSI08VgeStpeVLirAbVb5aTy3CVppCKYZbJF0DUSUSeWgxj8dsfJwv2nfdilThcGSi1GeLK2ppQ_RBnRJJREUATgGvEo_7Z4mZLOSFrwgTGKxyUsZ6HLhJhNwFaim7m20szRIDGrBbzK8s_HsdxP-EaPVyt7PEr8uHo7MzlvEendAO8wv1MT-kAhgEt8a_UurYinqp-hCZOcUHjRtCd5a9grt9puEX3G6n1umhz3EXc0Uckffcek2HsQVKQIqrUsAM8pqQFNDyOao7gikpAi-7D7sodCmspK6EHfC0n8V0siPHGBk6A19DUL_buFtDXR8gnn5qn3i6nLNAeopid_pVtBpq8Cnmd4P7NDPhx24y1IGvne5ymyYNdr3a_z-dRSscOfjmdhxPG6CMM1NJafZu8_U3N6RgcAZIwaroGvP2d1iVSMIrtS2gtaM2kvylkK8Nwp-1qk; .AspNet.CookiesC2=27a5_z8bEbWQMBRHY2fSwM9b72fYQl7LeJEBv-_Z3NCoQDDThLLwzG1cCcrddSf2IsFIZA3f3V8FEUoEux61J6gEsBZ6U5SvG9vgY36-nGMTWXVqf-x07_KCACt6FxPMvp1bMaZVLz1V_zz4t8R8n5j18OEsc_PV2Xte27fDWAFQFEGDLJkwyGhVmOY8BJx-zinwNnNyVTlYUe9UDfHsmuFWJBH7SD7m_b4uHEGRxkn7wR74dIYM56qnHW439ltLYYTmo-2TCubq7axEGe5MyOGe9ICULPP74dTEsMqq72z8-qPqKSLxbfz3IbPGGgMt_YiUcW9l8uzo3RQj6s_1_hoSXD09xIncEqfqa1cP6d9U1nTU-2szd3YCrR8k5ULYx8FeqRyHbfeGAy3Lo2LCx7fLTA-RV7QZpZ2A-VqN2NQoGV-ZDYcxq3-omV2ULCj-IrEjbE1NyQ_PhFq2qbWhgbv1W1yYFeXOyxc6wqqojrK1iHXmBZGXQIx6NFhtKmMgZLa7q-2Wddefr1dEykpJzdtIyGQJXZ2C7P0OsxYqHj8uDWNoSWZBtr8Wl0Ue2UrcIhPlPpDHv-PnxA39Q3m93VxSGI-jTvViSnNBCEHVptVgXn_8Ae1QmKSh76HUxMGMeadDbbqMEnebzs-D_AOJ1HgQohmkFQqiGSHcLcffBVwU0CBsOZtDyEGXzmmsDBnhkDvDB8q8W0JI5FpRTKtI28sljQWgZejbajyIgw2LDuS7yuAqyOwpM8x2cw1ZCwbMI2AFE0JeG_MkyBeho1iWnaieNXu2jTIrqxlBUhmoNL9Z0_QEN8wQ0fJD_JJIFdTi1Rd5SDZdruvUANOXFX4h8rVPJYLH73681mRar29rCp0Qj8B5WAg4ZuT_Z9lG5dkICEJ9uGT919euWhUDV4wi3PHH6CZ_SWx3HNq-H2f3NPq-evcz-2Aqc24pmZmRFCRD_z26pwDWN6yPPs72ysg64DH-nBDCRuvjgxLZCXJIYuBDzjc22_BBXWR0qTg6OuGqIO2txCUYItZQ2ACE5PWmZSht8wInqQfDzHkgUjninGWizzBkG816Uef4_jG9F-J__iQlMpgkk2PlfyxhOm19OWEVUVAGtgZ4nv1LlWwC2bGVdjY_PPgefd_aj38gNxrrLMXvLDRhhEYLkPHNy8pdW8sOHEwABz4u4idFAir84x9dl33wzzkw6sdDgoW5261oulv-wOPxOg8g7_wd2lxRTQbrkI_V6w3x7F6RpCupGcx88h-P8Y-oy5RErgNU_uCaZz7BqJZTyuV3PJroOJzqPBQXSnR3DaGjeTGuZzTNc40eDuRX8MNMF7EX7UOUU6Fr4PvCFcxNvEGFZXidcq5qI2zg1RIN3qGPiTV00RNU5_nm2aVtysd-AlMyDTr-n8xN2jW0VDduO0Tl9-Kk6XJZa327zj8BCI8H4aqLvuZLw7Ci_5Tqb7c4USOhS73Zo4JP-a9vM9h-uWt7RkHe98d9ocVMW-3z340bc5_d51oxpSAfTuKc8JcQ8pj8pBv6xwoK-ffjLOjMQAuQtQFAz2nYjmWWFEvNNhNop_fi_qJ_lP6Km4wVWyu6J7SQSwKLYHeClI4XJHgSTjtAkQH_l4W7tk0gKUkpJZ9nQjAkw4HFpgrU48PCo9yZveaSHYYyBpWSy4V_9ct7rt0rvjP9tlcz9IHxoJ5sK8ZUIh1tISQxiIRwArdBYvtleiRtXIFAlC3t9jrcg7T800zGlEwSTf7VyPoCF34lfVrMNeXOQCDqlpLfIIp0U7csUz-PJ5j6yqcbed3OJ3nMBNYJ6hwjGAy3e7rcXeEBh7EfgXgZPivczgqcYfhR2vf9jTNN0ms7K2LxEcs5Ez9jlmwWocESwcNXIlwnAzaogKec94ZdFi33QQNChAU080rxTl-o7j-DEpXbAzwvd4K14GyA3wWMCwx3FDb7F59gVeX1iUF0zHiyr2cNsMCtplvw1UseBxfSQJRqQDijVn_86IEZ2NZgWuJqxqZPGYLfEnBjmiSUJOUAZ5ZCejxCDr-Ch7o7YFo8PQHFesOFnyzYNREJa-mJxoetLIarQYoOfPWdGkv08Ad5A47y1dBwJJAmXMpBrk2QFnuWLJq8gipiF4zBs6heo-BBgEF-b5Dm4kEmXkS09K1AKyp_T43gR_xn7_ZpqdBUia2NYVanELlLJVFTBZJfr6j2exZeWRza_Pjk3kaGDL6wAJ6t099gGui90kz1DAi3Pcldj2D1sfqyEQf12hYz_hZpSsPTN1F1HK6sQvkwxPy9ToVGu4gsHWvngN_Xw7g8glyNb1IQ0VmKQ1XfRRb5LwmjAZDi6uQkapckR617h2eDTLkNCXnYOg1oF-e2ksD3hb0j-rjNY243gAeEJBa9jyBrDhtwPkY_LRRkqGv6F6QyfxTL_9qC2IZW5xkBZ96xG7T9oDorwxPCIPppp7Iu2bYWuoujpVwyHInJGKXfdjO2lhianPl7p98Qbv86DTcERU9Qb2Vfsxc8L7HeDK4ozQlXtXVSB7bhE6NK4BxuWwX57wJmElVPxH79ZCE6PDxDqSoHVoJo3XatgYSgy-vG9W6D2KvD6Knd6NdzcxW55f_tJO-HKAxif57wDOHKF_3ezyWS-k2mM; URI5ec401a3-7227-40e0-bba4-f5f62233d305=ZcHF9pwWNcqSVofRvHXOjvS8chwj323dWt6ZykXd3Ng%253d; .AspNetCore.Mvc.CookieTempDataProvider=CfDJ8P2unZK0ubFGiaBw1Ydp8LLPfn402CCVoea3EVERvTxm_UO71wM_-sP_WC-FKssG_zWBzuHlxEKNCOarZuT_u5f39qek8BQjgYDxIXlIHf31h29B91gkX_pnS_tRNkGsbj2OyJw68tRYE4IXnKqa6cOTEc9zOj8nwwyuaWtp76YUZoyup8HcityLMIZ5Yf8fZAapZfrZUa0_La3ESEIqyC8aViDHhezqut4YqpNegbyS2mcDMDvZoUqtvf6M7rqJ__YHDSw7GUZsPCI-OwN8X0wKNbaR1zm5bSS2KROcAYOM1CZKzISAX6mxLGysjCssdPBNmKXW5ddE_1hYXjl5oL-AfdlnQneMICt3gEtp16GdPtg1eRRJtnkr-SCRcyrmMj9ueiMD_E0Z25cBl5lJtk4bSWPJbkXLgTF-YFdExeBnh22RCtedYbRcD2Nw33xtDUmDDq56EM6dET9ZNwBHpiXKCfqOc5HCSx1VZ2KBdZ-eDxAo2B-3TQX8kdacW4ogOlhpbiUjlBoxA3Y_i5cWjPRfeXi-1UKdyTVetmpCZzNHtujA3278foiPN0atbhUY8sD4wg7THaCAoNyjTbYXm_AAYVs1k_kd14DqkAheQTOTxn7XQF4RLaJ-ne6-dXPWqnRYnpdQE-HaNoyiZfxtEoBgbJjvZ78S6ORs0aVMhy1YS4iuzh2640gTAtmZrKlHc0Z2_l4sxUJoj68y2w9R0zBziX6mfKtMRXopMSoAxLEQ0x2dE_xO3jyzbU6KgiJMp0TbtpEC_xJ0GwCX0cp5dU5Zm3JjQXETuV1qMOeU_stOJnIP-HyFDXaLDAEL-0ZNFFIFkKFWuXhADBhVDkNDaDSTe1w_W_aQeWMaG0RGZet-ygD22YSGwT5CAjM3pyx7_8lX_ktJIPZGHWiz1KYIRRRh9FVO8PZ34rvvNSNQNkGTTzB09do_8nxwLZz2ebdVCiGzNZViSNnpftIze0A432oqXzr9jyLytcRFZ2XAt3lREv0oaGby1t7wPXcxBe2EuqVXJFVO3eOtd4C27sWtg7FqaLQJXXZU3FvbQqMDkejl_oaHL8HOGsooFgqN886hgzQUxWY-5HcEDlAdcsBSL_6k524DHxxPhbi5QTybNNyHzoDT3FrFk92pbe2yp4iwqrWL7dzCVBGrOFb0aa-OM4njyVas2fbob-XDuG9gMnvj6k8VE1YBzZ0LmX8g6mS-1ajJ7Q2ZIA2lR-w6VsogEH4suv83lNAbMnIFVoeqG9qjZ0Ut41I0Jb0_MTIz38uKtS_wJjfyrd25ybooBNvXEkuJbj42fG2gF546E9LwoK08ebFKP-kpJCErsLo2h5c1P-Q4mGu2gG6NozjOtuBnAazziqa19AT8t97cmjy4wi0UyGHJdE1RAdMYFe_q6_op3rjRjKMR51UVdteVrJbdf1oMYklr-_fC1hMqLbcl4Y3pj7EkU3dNokHgy-Tjg4YtgJlv9KPO9RliRl8j9ihv_k1GXr6mSMusdIABbOSD-tE9SYwPXvzTo0JMyRy1zgkG9DMhKbmzM-ISery52mRzyp9NSp2MAsLCzMgmsGkG8OKcNnjztwlXsRc4xuaOxtvQ0AFYEjWvY-l8LpLcY7zPBokaw6n6qHct6r39XG1Y_Me-Q1oKJUwGP793cwIHbXCdD1uF57P_lxW9jHqRqr6XeVFP0EAlAmjVSFje-9yz-5roWaGuRqy1MOo2hnUWHQ3wC2rJd6LiZDYbEmPatX-xZsfhXd1CuEYqS3cY8Tog4V3s9YjJbq3sezr1pL7Uff75J8AEMUFo6nf4-bgLYw8jxH1jQFoRRsVzsUGi9KAnakejoxRJjQs1cVPdYDJwBhi23DuT3dUh68lu00j963SyCGERYk-woE2684uy1k_9KrWc3NnS8M9KhmF-uAD27wTKNw; FPGSID=1.1714901675.1714902699.G-8J4GTR5B9Q.JnwjH3v6jyzk-Hui4EUHFw; _ga=GA1.2.1459754435.1714291470; _dc_gtm_UA-6058889-4=1; cto_bundle=OQHqs19BNEglMkZQOG9EciUyQmhxYVZkRFBKU1VuTmxOWG1XelFXNTd1NGdGZ3daWWhIUUJ6aCUyRmc1Mlh1bHBmQ0clMkY1MG5ueFpkYlhkTGI1U0xOWTBtM1M4SThYM21FJTJGOXZ3dzNqTG14OEgwNzlDVkR5VHlicXliSmppSlZlZkcxVjBkZFN3SjdiczI2WlNNU3VqJTJGYmNqczNaenY5ZDMlMkJhNFVBSG9qQ3FoNk1jUThpRVlIWHBwQVVSMiUyQjFHbVRDJTJGMlVud1pvTDM0NDNMVlhyMFlVdWtTdlB4c3JnaTd3JTNEJTNE; _clsk=ede0kg%7C1714902701738%7C6%7C1%7Cu.clarity.ms%2Fcollect; _uetsid=2096b0f007f711ef82dde98a0858dae3; _uetvid=f123be20053511efaaa1f7eb58582072; _gcl_au=1.1.1311858840.1714291470.575323808.1714901676.1714902702; OptanonConsent=isGpcEnabled=0&datestamp=Sun+May+05+2024+11%3A51%3A42+GMT%2B0200+(Eastern+European+Standard+Time)&version=202307.1.0&browserGpcFlag=0&isIABGlobal=false&hosts=&consentId=76c40c54-e50e-4a45-a41d-b30baa1525a2&interactionCount=2&landingPath=NotLandingPage&groups=C0001%3A1%2CC0002%3A1%2CC0003%3A1%2CC0004%3A1&AwaitingReconsent=false&geolocation=LY%3BTB; nlbi_2807936_2147483392=JBlLV5VC0EsdXa35xRLPjgAAAADFmpYs/hwLiICq01uL6/3f; kampyleSessionPageCounter=5; _ga_8J4GTR5B9Q=GS1.1.1714901675.19.1.1714902710.0.0.2001418004",
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/117.0.0.0 Safari/537.36",
    }

apiHeader = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/1170.0.0 Safari/537.36"}


sedan = ["SEDAN", "SEDAN/SALOON", "CONVERTIBLE/CABRIOLET", "COUPE", "WAGON", "HATCHBACK/LIFTBACK/NOTCHBACK", "SEDAN 4 DR.", "HATCHBACK/CROSSOVER","Motorcycle - Touring / Sport Touring"]
suv = ["SUV", "MINIVAN", "SPORT UTILITY VEHICLE (SUV)/MULTI-PURPOSE VEHICLE (MPV)", "CARGO VAN", "SUV/CROSSOVER", "Convertible/SUV","VAN", "CROSSOVER UTILITY VEHICLE (CUV)"]
pickup = ["INCOMPLETE - CHASSIS CAB (SINGLE CAB)", "SPORT UTILITY TRUCK (SUT)", "TRUCK"]


def normalize_body_style(value):
    """Map source/NHTSA body descriptions to the site's shipping categories."""
    text = " ".join(str(value or "").strip().upper().replace("_", " ").split())

    if not text or text in {
        "NONE", "NULL", "UNKNOWN", "NOT APPLICABLE", "N/A", "OTHER"
    }:
        return ""

    # Explicit Copart abbreviations and equivalent van descriptions.
    # These are exact aliases, not fuzzy classification rules.
    aliases = {
        "4DR SPOR": "SUV",
        "CREW PIC": "PICKUP",
        "CREW PICK": "PICKUP",
        "HATCHBAC": "SEDAN",
        "VAN CARGO": "SUV",
        "VAN PASSENGER": "SUV",
        "MINI-VAN": "SUV",
        "MINI VAN": "SUV",
        "SPORTS VAN": "SUV",
    }

    if text in aliases:
        return aliases[text]

    # Motorcycles must not be treated as sedans.
    if "MOTORCYCLE" in text or text == "MOPED":
        return "MOTORCYCLE"

    # Preserve the site's existing hatchback/crossover shipping grouping.
    if text == "HATCHBACK/CROSSOVER":
        return "SEDAN"

    # Cab descriptions indicate a pickup, even when the source field
    # does not explicitly contain the word PICKUP or TRUCK.
    if text.endswith(" CAB") or text in {
        "SUPERCREW", "SUPERCAB", "MEGA CAB"
    }:
        return "PICKUP"

    if (
        "SPORT UTILITY TRUCK" in text
        or "PICKUP" in text
        or "PICK-UP" in text
        or "CHASSIS CAB" in text
        or text == "TRUCK"
        or text == "TRUCK/SUV"
    ):
        return "PICKUP"

    if (
        "SUV" in text
        or "SPORT UTILITY" in text
        or "CROSSOVER" in text
        or "MULTI-PURPOSE VEHICLE" in text
        or "MINIVAN" in text
        or "CARGO VAN" in text
        or text == "VAN"
    ):
        return "SUV"

    if any(term in text for term in (
        "SEDAN",
        "SALOON",
        "COUPE",
        "CONVERTIBLE",
        "WAGON",
        "HATCHBACK",
        "LIFTBACK",
        "NOTCHBACK",
    )):
        return "SEDAN"

    if text == "PASSENGER CAR":
        return "SEDAN"

    return ""


def _valid_full_vin(vin):
    vin = str(vin or "").strip().upper()
    allowed = set("ABCDEFGHJKLMNPRSTUVWXYZ0123456789")
    return len(vin) == 17 and all(char in allowed for char in vin)


def getbodyApi(vin, body=None, verify_pickup=True, allow_nhtsa=False):
    """
    Normalize an auction body-style value.

    Copart's generic PICKUP value is checked against NHTSA because it can be
    incorrect. IAAI can set verify_pickup=False when native fields are present.

    NHTSA failures never create a PICKUP classification.
    """
    raw_body = str(body or "").strip()
    source_style = normalize_body_style(raw_body)

    raw_key = " ".join(raw_body.upper().split())
    ambiguous_pickup = (
        verify_pickup
        and source_style == "PICKUP"
        and raw_key in {"PICKUP", "PICKUP TRUCK", "PICK-UP", "PICK-UP TRUCK"}
    )

    # Trust an already recognized category unless it is the generic Copart
    # PICKUP value that needs verification.
    if source_style and not ambiguous_pickup:
        return source_style

    # Never make external NHTSA requests during ordinary auction imports.
    # Ambiguous generic PICKUP values remain unknown until explicitly decoded.
    if not allow_nhtsa:
        return "" if ambiguous_pickup else (source_style or raw_body)

    vin = str(vin or "").strip().upper()
    if not _valid_full_vin(vin):
        return "" if ambiguous_pickup else (source_style or raw_body)

    response = None

    try:
        url = (
            "https://vpic.nhtsa.dot.gov/api/vehicles/"
            f"DecodeVinExtended/{vin}"
        )
        response = requests.get(
            url,
            params={"format": "json"},
            headers=apiHeader,
            timeout=REQUEST_TIMEOUT,
        )
        response.raise_for_status()

        payload = response.json()
        results = payload.get("Results", []) if isinstance(payload, dict) else []

        # Use named NHTSA variables, never fixed array indexes.
        variables = {}
        for item in results:
            if not isinstance(item, dict):
                continue

            name = str(item.get("Variable") or "").strip().casefold()
            value = str(item.get("Value") or "").strip()

            if name and value:
                variables[name] = value

        body_class = variables.get("body class", "")
        vehicle_type = variables.get("vehicle type", "")
        cab_type = variables.get("cab type", "")

        decoded_style = normalize_body_style(body_class)
        if decoded_style:
            return decoded_style

        # Vehicle Type is a useful fallback when Body Class is unavailable.
        vehicle_type_upper = vehicle_type.upper()

        if "PASSENGER CAR" in vehicle_type_upper:
            return "SEDAN"

        if "MOTORCYCLE" in vehicle_type_upper:
            return "MOTORCYCLE"

        # A reported cab type is evidence of a truck/pickup configuration.
        if cab_type and cab_type.upper() not in {
            "NOT APPLICABLE", "N/A", "NONE", "UNKNOWN"
        }:
            return "PICKUP"

        # If NHTSA supplied an unrecognized Body Class, don't retain a
        # conflicting generic Copart PICKUP classification.
        if body_class:
            return ""

        # No usable decoded classification: preserve source data if present.
        return "" if ambiguous_pickup else (source_style or raw_body)

    except (requests.RequestException, ValueError, TypeError, AttributeError):
        return "" if ambiguous_pickup else (source_style or raw_body)

    finally:
        if response is not None:
            response.close()

def getCoparImages(lot):
    print("getting lot image")
    copartHeader = {
    "Cookie": f"{runCopartCookieUpdater()}",
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/1170.0.0 Safari/537.36"
    }
    lot_num = {"lotNumber":f"{lot[27:35]}"}
    url = f"https://www.copart.com/public/data/lotdetails/solr/lot-images/"
    r = requests.post(url, headers=copartHeader, json=lot_num, timeout=REQUEST_TIMEOUT)
    if r.status_code == 200 and r.content is not None:
        
        print("getting lot image done")
        data = r.json()
        r.close()
    else:
        data = ''
        r.close()
    return data

def getCopartInfoNew(lot):
    copartHeader = {
    "Cookie": f"{runCopartCookieUpdater()}",
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/1170.0.0 Safari/537.36"
    }
    # url = f"https://www.copart.com/public/data/lotdetails/solr/lotImages/{lot[27:35]}/USA"
    url = f"https://www.copart.com/public/data/lotdetails/solr/{lot[27:35]}"
    s = requests.Session()
    r = s.get(url, headers=copartHeader, timeout=30)
    print(r.status_code)
    print("Utils 73 " + str(r.headers.get('Content-Type').startswith('application/json')))
    if not r.headers.get('Content-Type').startswith('application/json'):
          # lazy: scraper deps loaded only when actually scraping
        getCopartCookies()
        try:
            copartHeader = {
            "Cookie": f"{runCopartCookieUpdater()}",
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/1170.0.0 Safari/537.36"
            }
            r = s.get(url, headers=copartHeader)
            data = r.json()
            if str(data["data"]["lotDetails"]["fv"]).endswith("******"):
                print("84 getting new cookies for Copart ....")
                copartHeader = {
                "Cookie": f"{runCopartCookieUpdater()}",
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/1170.0.0 Safari/537.36"
                }

                r = s.get(url, headers=copartHeader)
                data = r.json()

                vin = str(
                    data.get("data", {})
                        .get("lotDetails", {})
                        .get("fv", "")
                )

                if vin.endswith("******"):

                    getCopartCookies()

                    copartHeader["Cookie"] = runCopartCookieUpdater()

                    r = s.get(
                        url,
                        headers=copartHeader,
                        timeout=30
                    )

                    data = r.json()

                    vin2 = str(
                        data.get("data", {})
                            .get("lotDetails", {})
                            .get("fv", "")
                    )

                    if vin2.endswith("******"):
                        print("VIN still masked after refresh")

                    data = r.json()

                return data

            else:
                print(data)
            r.close()
            return data

        except:
            print("Failed 89")
            copartHeader = {
            "Cookie": f"{runCopartCookieUpdater()}",
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/1170.0.0 Safari/537.36"
            }
            r = s.get(url, headers=copartHeader)
            data = r.json()
            # print(data)
            r.close()
            return data
    else: 
        # r = s.get(url, headers=copartHeader)
        print("Utils 78 Get Copart info request succeded...")
        data = r.json()
        if str(data["data"]["lotDetails"]["fv"]).endswith("******"):
            print("84 getting new cookies for Copart ....")
            getCopartCookies()
            copartHeader = {
            "Cookie": f"{runCopartCookieUpdater()}",
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/1170.0.0 Safari/537.36"
            }

            r = s.get(url, headers=copartHeader)
            data = r.json()
            return data
        else:
            r.close()
        return data
    
def updateAuctionInfo(lot, auc):
    print(f"Utils 134 {auc}")
    if "copart" in lot:
        print("Utils 136 lot copart updating info")
        url = f"https://www.copart.com/public/data/lotdetails/solr/{lot[27:35]}"
        copartHeader = {
        "Cookie": f"{runCopartCookieUpdater()}",
        "path": f"/public/data/lotdetails/solr/{lot[27:35]}",
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/149.0.0.0 Safari/537.36",
        }
        r = requests.get(url, headers=copartHeader, timeout=REQUEST_TIMEOUT)
        print(r.content[0:100])
        if r.headers.get('Content-Type').startswith('application'):
            print("Utils 153 successful json request response")
            data = r.json()
            r.close()
            return data
        else:
            print(f"updateAuctionInfo Error {r.status_code} {r.reason}")
            print("Copart returned HTML instead of JSON")
            print(r.text[:500])
            from iaai import getCopartCookies  # lazy: scraper deps loaded only when actually scraping
            # getCopartCookies()
            print("Getting Copart new cookies ...")
            copartHeader = {
            "Cookie": f"{runCopartCookieUpdater()}",
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/1170.0.0 Safari/537.36",
            "referer":f"https://www.copart.com/lot/{lot[27:35]}",
            "path": f"/public/data/lotdetails/solr/{lot[27:35]}",
            "x-requested-with":"XMLHttpRequest"
            }
            r = requests.get(url, headers=copartHeader, timeout=REQUEST_TIMEOUT)
            data = r.json()
            r.close()
            return data
    elif auc == "Iaai":
        print("Iaai utils")
        iaaiHeader = {
        "Cookie": f"{runIaaiCookieUpdater()}",
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/1170.0.0 Safari/537.36"
        }
        s = requests.Session()
        r = s.get(f'https://www.iaai.com/VehicleDetail/{lot[35:43]}~US',headers=iaaiHeader)
        soup = BeautifulSoup(r.text, 'html.parser')
        if not soup.find("title", {"id": "TitleSection"}).text == "DetailsNotFoundView":
            print("utils Error 162")
            try:
                iaaiHeader = {
                "Cookie": f"{runIaaiCookieUpdater()}",
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/1170.0.0 Safari/537.36"
                }
                print("utils 168")
                s = requests.Session()
                r = s.get(f'https://www.iaai.com/VehicleDetail/{lot[35:43]}~US',headers=iaaiHeader)
                soup = BeautifulSoup(r.text, 'html.parser')
                script_tag = soup.find('script', {'type': 'application/json'},  id="ProductDetailsVM")  
                specific_content = script_tag.text
                json_data = json.loads(specific_content)
                print(f"94 iaai updating car info")
                r.close()
                return json_data
            except Exception:
                print(
                    "IAAI request failed using the desktop-managed cookie; "
                    "VPS cookie refresh is disabled."
                )
                raise
        else:
            iaaiHeader = {
            "Cookie": runIaaiCookieUpdater(),
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/1170.0.0 Safari/537.36"
            }
            s = requests.Session()
            r = s.get(f'https://www.iaai.com/VehicleDetail/{lot[35:43]}~US',headers=iaaiHeader)
            print(r.status_code)
            print(r.reason)
            soup = BeautifulSoup(r.text, 'html.parser')
            script_tag = soup.find('script', {'type': 'application/json'},  id="ProductDetailsVM") 
            if not script_tag:
                print("Utils 204 error")
                r.close()
                pass
            else:
                specific_content = script_tag.text
                json_data = json.loads(specific_content)
                print(f"94 iaai updating car info")
                r.close()
                return json_data
def imageDownload(url):
    response = requests.get(url, timeout=REQUEST_TIMEOUT)
    if response.ok:
        response.close()
        return response.content
    else:
        response.close()
        print(f"{response.status_code} request Error")

def getIaaiInfo(lot):
    lot_id = str(lot).strip().rstrip("/").split("/")[-1].split("~")[0]
    if not lot_id.isdigit():
        raise ValueError(f"Invalid IAAI lot identifier: {lot_id!r}")

    url = f"https://www.iaai.com/VehicleDetail/{lot_id}~US"
    last_error = None

    for attempt in range(2):
        r = None
        try:
            headers = {
                "Cookie": str(runIaaiCookieUpdater()),
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/131.0.0.0 Safari/537.36"
                ),
            }
            r = requests.get(url, headers=headers, timeout=REQUEST_TIMEOUT)
            r.raise_for_status()
            soup = BeautifulSoup(r.text, "html.parser")

            title = soup.find("title", id="TitleSection")
            if title and title.get_text(strip=True) == "DetailsNotFoundView":
                raise ValueError(f"IAAI vehicle details not found for lot {lot_id}")

            script_tag = soup.find(
                "script", {"type": "application/json"},
                id="ProductDetailsVM"
            )
            if script_tag is None or not script_tag.get_text(strip=True):
                raise ValueError(
                    f"IAAI page has no vehicle JSON for lot {lot_id} "
                    f"(HTTP {r.status_code})"
                )

            data = json.loads(script_tag.get_text())
            if not isinstance(data, dict):
                raise ValueError(f"IAAI returned invalid JSON data for lot {lot_id}")

            inventory = data.get("inventoryView")
            attrs = inventory.get("attributes") if isinstance(inventory, dict) else None
            if not isinstance(attrs, dict):
                raise ValueError(f"IAAI response has no inventory attributes for lot {lot_id}")

            vin = str(attrs.get("VIN") or "").strip()
            stock = str(attrs.get("StockNumber") or "").strip()

            if vin and "*" not in vin and stock:
                return data

            last_error = ValueError(
                f"IAAI returned incomplete VIN/StockNumber for lot {lot_id} "
                f"(VIN present={bool(vin)}, masked={'*' in vin}, "
                f"stock present={bool(stock)})"
            )
            if attempt == 0:
                time.sleep(3)
                continue

            # Return the original data; Car.save() validation will reject it.
            return data

        except (requests.RequestException, json.JSONDecodeError, ValueError) as exc:
            last_error = exc
            if attempt == 0:
                time.sleep(3)
                continue
            raise ValueError(
                f"Could not obtain valid IAAI details for lot {lot_id}: {last_error}"
            ) from exc
        finally:
            if r is not None:
                r.close()

    raise ValueError(f"Could not obtain IAAI details for lot {lot_id}: {last_error}")

def checkCarAuction(lot):
    if lot[12:16] == "iaai":       
        siteAuction = "Iaai"
    else:
        siteAuction = "Copart"
    return siteAuction


def bodyDetect(body, vin):
    getbodyApi(vin)
    return body

