from datetime import datetime, timezone


class CopartMapper:

    @staticmethod
    def _get_lot(data):
        return data["data"]["lotDetails"]

    @staticmethod
    def update_car(car, data, images):
        lot = CopartMapper._get_lot(data)
        dynamic = lot.get("dynamicLotDetails", {})

        # ======================
        # Basic
        # ======================

        new_vin = (lot.get("fv") or "").strip()

        # Keep an existing full VIN if Copart temporarily returns a masked VIN.
        if new_vin.endswith("******"):
            if not car.vin or car.vin.endswith("******"):
                car.vin = new_vin
        else:
            # Full VIN returned by Copart.
            car.vin = new_vin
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
        # Normalize Copart's native body-style values without making
        # external NHTSA requests inside the auction updater.
        from cars.utils import normalize_body_style

        raw_bstl = lot.get("bstl")
        incoming_bstl = normalize_body_style(raw_bstl)
        existing_bstl = normalize_body_style(getattr(car, "bstl", ""))

        raw_bstl_key = " ".join(
            str(raw_bstl or "").strip().upper().split()
        )
        generic_pickup = raw_bstl_key in {
            "PICKUP", "PICK-UP", "PICKUP TRUCK", "PICK-UP TRUCK"
        }

        if generic_pickup and existing_bstl in {
            "SEDAN", "SUV", "MOTORCYCLE"
        }:
            # Do not let a generic Copart PICKUP overwrite a previously
            # corrected classification.
            car.bstl = existing_bstl
        elif incoming_bstl:
            car.bstl = incoming_bstl
        elif existing_bstl:
            # Preserve an existing usable classification if Copart sends
            # an empty or unrecognized body-style value.
            car.bstl = existing_bstl
        elif raw_bstl:
            # Keep the original raw value for later review if it is unknown.
            car.bstl = raw_bstl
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

        # Copart "ahb" = last completed sale price.
        # Only overwrite on a valid positive value so
        # a relisted car keeps its previous price.
        try:
            ahb = float(lot.get("ahb"))
        except (TypeError, ValueError):
            ahb = None
        if ahb is not None and ahb > 0:
            car.last_sale_price = ahb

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
        car.slfg = bool(lot.get("slfg"))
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

        CopartMapper.update_images(car, images)

        return car



    @staticmethod
    def update_images(car, images):
        """Fill missing image fields without erasing existing URLs."""

        if not isinstance(images, dict):
            return car

        image_list = (
            (images.get("data") or {})
            .get("imagesList", {})
            .get("IMAGE", [])
        )

        if isinstance(image_list, dict):
            image_list = [image_list]

        if not isinstance(image_list, list) or not image_list:
            return car

        for image in image_list:
            if not isinstance(image, dict):
                continue

            try:
                seq = int(image.get("imageSeqNumber") or 0)
            except (TypeError, ValueError):
                continue

            if not 1 <= seq <= 16:
                continue

            full = image.get("fullUrl")
            high = image.get("highResUrl") or full

            low_field = f"imageL{seq}"
            high_field = f"imageH{seq}"

            if full and not getattr(car, low_field, None):
                setattr(car, low_field, full)

            if high and not getattr(car, high_field, None):
                setattr(car, high_field, high)

        return car

