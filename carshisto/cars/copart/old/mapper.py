from datetime import datetime, timezone


class CopartMapper:

    @staticmethod
    def _get_lot(data):
        return data["data"]["lotDetails"]

    @staticmethod
    def update_car(car, data):
        lot = CopartMapper._get_lot(data)
        dynamic = lot.get("dynamicLotDetails", {})

        # ======================
        # Basic
        # ======================

        car.vin = lot.get("fv")
        lot_number = lot.get("ln")

        if lot_number:
            car.lot_number = f"https://www.copart.com/lot/{lot_number}"
        car.auction = "Copart"

        # ======================
        # Vehicle
        # ======================

        car.mkn = lot.get("mkn")
        car.lmg = lot.get("lmg")
        car.lcy = lot.get("lcy")

        car.egn = lot.get("egn")
        car.clr = lot.get("clr")
        car.tmtp = lot.get("tmtp")
        car.ft = lot.get("ft")
        car.hk = lot.get("hk")
        car.cy = lot.get("cy")
        car.drv = lot.get("drv")
        car.bstl = lot.get("bstl")
        car.vehTypDesc = lot.get("vehTypDesc")
        car.vehicleTypeCode = lot.get("vehicleTypeCode")

        # ======================
        # Seller
        # ======================

        car.seller = lot.get("scn")
        car.scn = lot.get("scn")

        # ======================
        # Auction
        # ======================

        car.buyTodayBid = dynamic.get("buyTodayBid")
        car.buyerNumber = dynamic.get("buyerNumber")
        car.currentBid = dynamic.get("currentBid")
        car.sellerReserveMet = dynamic.get("sellerReserveMet")
        car.lotSold = dynamic.get("lotSold")
        car.saleStatus = dynamic.get("saleStatus")

        # legacy values also returned
        car.hb = lot.get("hb")
        car.bnp = lot.get("bnp")
        car.ss = lot.get("ss")
        car.bndc = lot.get("bndc")
        car.aan = lot.get("aan")
        car.at = lot.get("at")

        # ======================
        # Pricing
        # ======================

        car.lotPlugAcv = lot.get("lotPlugAcv")
        car.la = lot.get("la")
        car.rc = lot.get("rc")
        car.orr = lot.get("orr")

        # ======================
        # Odometer
        # ======================

        car.odometerUOM = lot.get("odometerUOM")
        car.obc = lot.get("obc")
        car.ord = lot.get("ord")

        # ======================
        # Description
        # ======================

        car.ld = lot.get("ld")
        car.slug = lot.get("ldu")

        # ======================
        # Title
        # ======================

        car.td = lot.get("td")
        car.tgc = lot.get("tgc")
        car.tgd = lot.get("tgd")

        # ======================
        # Damage
        # ======================

        car.dd = lot.get("dd")
        car.sdd = lot.get("sdd")

        # ======================
        # Yard
        # ======================

        car.yn = lot.get("yn")
        car.locCity = lot.get("locCity")
        car.locState = lot.get("locState")

        # ======================
        # Misc
        # ======================

        car.ts = lot.get("ts")
        car.stt = lot.get("stt")
        car.ess = lot.get("ess")
        car.lcd = lot.get("lcd")

        # ======================
        # Dates
        # ======================

        if lot.get("ad"):
            car.auction_date = lot["ad"]
            car.ad = datetime.fromtimestamp(
                lot["ad"] / 1000,
                tz=timezone.utc,
            )

        if lot.get("lad"):
            car.lad = datetime.fromtimestamp(
                lot["lad"] / 1000,
                tz=timezone.utc,
            )

        return car