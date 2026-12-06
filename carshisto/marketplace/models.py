"""
Marketplace: client-listed retail vehicles for direct sale.

Workflow:
    draft -> pending_review -> live -> (reserved -> sold) | withdrawn | rejected

Clients create listings from /account/listings/ for cars they want to sell
directly to buyers (post-repair, clean-title). Staff approves listings at
/root/marketplace/ before they appear publicly at /marketplace/.
"""
from decimal import Decimal

from django.conf import settings
from django.db import models
from django.utils import timezone

from .helpers import listing_slug


def listing_image_path(instance, filename: str) -> str:
    """Per-listing upload path with timestamp prefix to avoid collisions."""
    ts = int(timezone.now().timestamp())
    safe = filename.replace("/", "_").replace("\\", "_")
    return f"marketplace/{instance.listing_id}/{ts}_{safe}"


class RetailListing(models.Model):
    STATUS_DRAFT = "draft"
    STATUS_PENDING = "pending_review"
    STATUS_LIVE = "live"
    STATUS_RESERVED = "reserved"
    STATUS_SOLD = "sold"
    STATUS_WITHDRAWN = "withdrawn"
    STATUS_REJECTED = "rejected"
    STATUS_CHOICES = (
        (STATUS_DRAFT, "Draft"),
        (STATUS_PENDING, "Pending review"),
        (STATUS_LIVE, "Live"),
        (STATUS_RESERVED, "Reserved"),
        (STATUS_SOLD, "Sold"),
        (STATUS_WITHDRAWN, "Withdrawn"),
        (STATUS_REJECTED, "Rejected"),
    )

    CONDITION_CHOICES = (
        ("excellent", "Excellent"),
        ("good", "Good"),
        ("fair", "Fair"),
    )

    TITLE_STATUS_CHOICES = (
        ("clean", "Clean"),
        ("rebuilt", "Rebuilt"),
        ("salvage", "Salvage"),
    )

    TRANSMISSION_CHOICES = (
        ("automatic", "Automatic"),
        ("manual", "Manual"),
        ("cvt", "CVT"),
        ("dct", "DCT"),
    )

    FUEL_CHOICES = (
        ("gasoline", "Gasoline"),
        ("diesel", "Diesel"),
        ("hybrid", "Hybrid"),
        ("electric", "Electric"),
        ("lpg", "LPG"),
    )

    DRIVETRAIN_CHOICES = (
        ("fwd", "FWD"),
        ("rwd", "RWD"),
        ("awd", "AWD"),
        ("4wd", "4WD"),
    )

    seller = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="marketplace_listings",
    )
    client_car = models.ForeignKey(
        "accounts.ClientCar",
        on_delete=models.SET_NULL,
        null=True, blank=True,
        related_name="marketplace_listings",
        help_text="Optional link to original auction car for provenance.",
    )

    # Vehicle identity
    vin = models.CharField(max_length=32, blank=True, db_index=True)
    make = models.CharField(max_length=80)
    model_group = models.CharField(max_length=120, blank=True)
    year = models.PositiveIntegerField()

    # Specs (all optional, free-text fallback). Mileage stored in miles.
    mileage_mi = models.PositiveIntegerField(null=True, blank=True)
    transmission = models.CharField(max_length=16, blank=True, choices=TRANSMISSION_CHOICES)
    fuel = models.CharField(max_length=16, blank=True, choices=FUEL_CHOICES)
    drivetrain = models.CharField(max_length=8, blank=True, choices=DRIVETRAIN_CHOICES)
    body_type = models.CharField(max_length=32, blank=True)
    color = models.CharField(max_length=32, blank=True)
    seats = models.PositiveSmallIntegerField(null=True, blank=True)
    condition = models.CharField(max_length=16, choices=CONDITION_CHOICES, default="good")
    title_status = models.CharField(max_length=16, choices=TITLE_STATUS_CHOICES, default="clean")

    # Pricing — USD primary, LYD secondary
    price_usd = models.DecimalField(max_digits=10, decimal_places=2)
    price_lyd = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)

    # Location
    location_city = models.CharField(max_length=80, default="Tripoli")
    location_country = models.CharField(max_length=80, default="Libya")

    # Contact — phone is required, WhatsApp is optional (falls back to phone)
    contact_phone = models.CharField(max_length=32)
    contact_whatsapp = models.CharField(max_length=32, blank=True)

    # Content. description_en/title_status/location_country kept for backward
    # compatibility but no longer shown in the seller form (v2).
    description_en = models.TextField(blank=True)
    description_ar = models.TextField(blank=True)
    slug = models.SlugField(max_length=240, blank=True, unique=True, db_index=True)

    # State
    status = models.CharField(
        max_length=16, choices=STATUS_CHOICES,
        default=STATUS_DRAFT, db_index=True,
    )
    rejection_reason = models.CharField(max_length=300, blank=True)

    # Audit
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    submitted_at = models.DateTimeField(null=True, blank=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True, blank=True,
        related_name="+",
    )
    published_at = models.DateTimeField(null=True, blank=True)
    sold_at = models.DateTimeField(null=True, blank=True)

    view_count = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["-published_at", "-created_at"]
        indexes = [
            models.Index(fields=["status", "-published_at"]),
            models.Index(fields=["seller", "-created_at"]),
            models.Index(fields=["make", "year"]),
        ]
        verbose_name = "retail listing"
        verbose_name_plural = "retail listings"

    def __str__(self) -> str:
        return f"listing<{self.pk} {self.year} {self.make} {self.model_group}>"

    @property
    def is_editable_by_seller(self) -> bool:
        """True if the seller may still change the listing.

        Locked only while staff are actively reviewing (PENDING) and once a
        sale is final (SOLD). LIVE/RESERVED/WITHDRAWN remain editable so the
        seller can correct typos, refresh photos, or relist — but those
        edits send the listing back to PENDING for re-approval (see
        ``needs_resubmit_on_edit``).
        """
        return self.status in (
            self.STATUS_DRAFT,
            self.STATUS_REJECTED,
            self.STATUS_LIVE,
            self.STATUS_RESERVED,
            self.STATUS_WITHDRAWN,
        )

    @property
    def seller_lock_reason_key(self) -> str:
        """i18n key explaining the lock to the seller, or '' when editable."""
        if self.status == self.STATUS_PENDING:
            return "mp_locked_pending"
        if self.status == self.STATUS_SOLD:
            return "mp_locked_sold"
        return ""

    @property
    def needs_resubmit_on_edit(self) -> bool:
        """True if a seller edit must drop the listing back to staff review."""
        return self.status in (self.STATUS_LIVE, self.STATUS_RESERVED)

    @property
    def is_publicly_visible(self) -> bool:
        return self.status in (self.STATUS_LIVE, self.STATUS_RESERVED)

    @property
    def public_url(self) -> str:
        return f"/marketplace/{self.slug or 'listing'}/"

    @property
    def display_title(self) -> str:
        parts = [str(self.year), self.make, self.model_group]
        return " ".join(p for p in parts if p).strip()

    def _generate_unique_slug(self) -> str:
        """Build year-make-model slug, append -2/-3/… only on collision."""
        base = listing_slug(self)
        candidate = base or "listing"
        qs = RetailListing.objects.all()
        if self.pk:
            qs = qs.exclude(pk=self.pk)
        if not qs.filter(slug=candidate).exists():
            return candidate
        n = 2
        while qs.filter(slug=f"{candidate}-{n}").exists():
            n += 1
            if n > 9999:  # paranoia
                raise RuntimeError("too many slug collisions")
        return f"{candidate}-{n}"

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = self._generate_unique_slug()
        super().save(*args, **kwargs)


class RetailListingImage(models.Model):
    listing = models.ForeignKey(
        RetailListing, on_delete=models.CASCADE, related_name="images",
    )
    image = models.ImageField(upload_to=listing_image_path, max_length=400)
    thumbnail = models.ImageField(
        upload_to=listing_image_path, max_length=400, blank=True,
    )
    caption = models.CharField(max_length=200, blank=True)
    sort_order = models.PositiveIntegerField(default=0)
    is_hero = models.BooleanField(default=False)
    uploaded_at = models.DateTimeField(auto_now_add=True)
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True, blank=True,
        related_name="+",
    )

    class Meta:
        ordering = ["-is_hero", "sort_order", "uploaded_at"]
        indexes = [models.Index(fields=["listing", "sort_order"])]
        verbose_name = "listing image"

    def __str__(self) -> str:
        return f"listing_img<{self.listing_id} {self.pk}>"


class RetailInquiry(models.Model):
    listing = models.ForeignKey(
        RetailListing, on_delete=models.CASCADE, related_name="inquiries",
    )
    name = models.CharField(max_length=120)
    phone = models.CharField(max_length=32)
    email = models.EmailField(blank=True)
    message = models.TextField()
    ip = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=400, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    buyer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True, blank=True,
        related_name="+",
    )
    routed_to_seller_at = models.DateTimeField(null=True, blank=True)
    seller_notified_at = models.DateTimeField(null=True, blank=True)
    handled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True, blank=True,
        related_name="+",
    )

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["listing", "-created_at"])]
        verbose_name = "marketplace inquiry"
        verbose_name_plural = "marketplace inquiries"

    def __str__(self) -> str:
        return f"inquiry<{self.listing_id} {self.pk}>"


class MarketplaceConfig(models.Model):
    """Singleton holding marketplace-wide tunables. Staff edits via /admin/."""
    DEFAULT_RATE = Decimal("8.30")

    usd_lyd_rate = models.DecimalField(
        max_digits=8, decimal_places=4, default=DEFAULT_RATE,
        help_text="Exchange rate used to pre-fill LYD from USD on the seller form.",
    )
    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True, blank=True,
        related_name="+",
    )

    class Meta:
        verbose_name = "marketplace configuration"
        verbose_name_plural = "marketplace configuration"

    def __str__(self) -> str:
        return f"MarketplaceConfig(rate={self.usd_lyd_rate})"

    def save(self, *args, **kwargs):
        # Enforce singleton: always pk=1
        self.pk = 1
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        # Singleton: deletion is a no-op
        return None

    @classmethod
    def get_solo(cls) -> "MarketplaceConfig":
        obj, _ = cls.objects.get_or_create(
            pk=1, defaults={"usd_lyd_rate": cls.DEFAULT_RATE},
        )
        return obj

    @classmethod
    def current_rate(cls) -> Decimal:
        try:
            return cls.get_solo().usd_lyd_rate
        except Exception:
            return cls.DEFAULT_RATE
