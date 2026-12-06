"""
Paid services: public Carfax / vehicle-history report orders.

No login required. A buyer orders from the public car detail page, pays
out-of-band, and submits a payment reference. Each order has a secret
``token`` — the URL ``/carfax/order/<token>/`` is the buyer's access to
check status and (once delivered) download the PDF.

Fulfillment is manual: staff buy the PDF from a third-party source, verify
the payment landed (Tronscan / bank), upload the PDF and mark it delivered.
The buyer then downloads it from their token link (and, if SMTP is
configured, also receives it by email).

Status flow:
    awaiting_payment -> payment_submitted -> paid -> delivered
                                          \\-> cancelled
                                           \\-> refunded

Pricing is per payment method:
    SWIFT  -> 70 LYD  (Libyan customers)
    USDT   -> 10 USD  (foreign customers)
"""
import secrets
from decimal import Decimal

from django.conf import settings
from django.core.files.storage import FileSystemStorage
from django.db import models
from django.utils import timezone


def _private_storage() -> FileSystemStorage:
    """Storage for files that must NOT be publicly served by nginx.

    Returned as a callable so migrations don't bake an absolute, machine-
    specific path into the field definition.
    """
    return FileSystemStorage(location=settings.PRIVATE_MEDIA_ROOT)


def _new_token() -> str:
    return secrets.token_urlsafe(24)


def _pdf_path(instance: "CarfaxOrder", filename: str) -> str:
    ts = int(timezone.now().timestamp())
    safe = filename.replace("/", "_").replace("\\", "_")
    return f"carfax/{instance.pk}/report_{ts}_{safe}"


def _proof_path(instance: "CarfaxOrder", filename: str) -> str:
    ts = int(timezone.now().timestamp())
    safe = filename.replace("/", "_").replace("\\", "_")
    return f"carfax/{instance.pk}/proof_{ts}_{safe}"


class CarfaxConfig(models.Model):
    """Singleton holding pricing + payment instructions.

    Staff edit this via /admin/ so prices, bank details, and the USDT wallet
    can change without a deploy. No secrets in code.
    """
    DEFAULT_SWIFT_LYD = Decimal("70.00")
    DEFAULT_USDT_USD = Decimal("10.00")

    is_enabled = models.BooleanField(
        default=True,
        help_text="Master switch for the 'Get Carfax report' button.",
    )
    # Per-method pricing.
    swift_price_lyd = models.DecimalField(
        max_digits=10, decimal_places=2, default=DEFAULT_SWIFT_LYD,
        help_text="Price for bank transfer (SWIFT), in LYD.",
    )
    usdt_price_usd = models.DecimalField(
        max_digits=10, decimal_places=2, default=DEFAULT_USDT_USD,
        help_text="Price for USDT (TRC-20), in USD.",
    )
    delivery_sla_hours = models.PositiveIntegerField(
        default=24,
        help_text="Quoted delivery time shown to customers (hours).",
    )

    # Bank transfer (SWIFT) — shown to Libyan customers.
    swift_details_en = models.TextField(
        blank=True,
        help_text="Bank transfer (SWIFT) instructions shown to customers, English.",
    )
    swift_details_ar = models.TextField(
        blank=True,
        help_text="Bank transfer (SWIFT) instructions shown to customers, Arabic.",
    )

    # USDT TRC-20 — shown to foreign customers.
    usdt_trc20_address = models.CharField(
        max_length=128, blank=True,
        help_text="USDT (TRC-20) receiving wallet address.",
    )
    usdt_note_en = models.TextField(blank=True)
    usdt_note_ar = models.TextField(blank=True)

    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name="+",
    )

    class Meta:
        verbose_name = "Carfax service configuration"
        verbose_name_plural = "Carfax service configuration"

    def __str__(self) -> str:
        return (f"CarfaxConfig(swift={self.swift_price_lyd} LYD, "
                f"usdt={self.usdt_price_usd} USD, enabled={self.is_enabled})")

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        return None

    @classmethod
    def get_solo(cls) -> "CarfaxConfig":
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj

    def price_for(self, method: str) -> tuple[Decimal, str]:
        """Return (amount, currency) for a payment method."""
        if method == CarfaxOrder.PAY_USDT:
            return self.usdt_price_usd, "USD"
        return self.swift_price_lyd, "LYD"


class CarfaxOrder(models.Model):
    STATUS_AWAITING_PAYMENT = "awaiting_payment"
    STATUS_PAYMENT_SUBMITTED = "payment_submitted"
    STATUS_PAID = "paid"
    STATUS_DELIVERED = "delivered"
    STATUS_CANCELLED = "cancelled"
    STATUS_REFUNDED = "refunded"
    STATUS_CHOICES = (
        (STATUS_AWAITING_PAYMENT, "Awaiting payment"),
        (STATUS_PAYMENT_SUBMITTED, "Payment submitted"),
        (STATUS_PAID, "Paid / processing"),
        (STATUS_DELIVERED, "Delivered"),
        (STATUS_CANCELLED, "Cancelled"),
        (STATUS_REFUNDED, "Refunded"),
    )

    PAY_SWIFT = "swift"
    PAY_USDT = "usdt"
    PAY_CHOICES = (
        (PAY_SWIFT, "Bank transfer (SWIFT)"),
        (PAY_USDT, "USDT (TRC-20)"),
    )

    # Secret, unguessable key — the buyer's access to this order (no login).
    token = models.CharField(max_length=64, unique=True, default=_new_token, editable=False)

    car = models.ForeignKey(
        "cars.Car", on_delete=models.SET_NULL,
        null=True, blank=True, related_name="carfax_orders",
    )
    # VIN + a human label are snapshotted so the order stays meaningful even
    # if the Car row is later deleted.
    vin = models.CharField(max_length=24)
    car_label = models.CharField(max_length=160, blank=True)

    # Buyer contact (no account). Email is where the report is sent.
    buyer_name = models.CharField(max_length=120, blank=True)
    buyer_email = models.EmailField()
    buyer_phone = models.CharField(max_length=40, blank=True)
    # Optional link to a logged-in user, if they happened to be signed in.
    client = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name="carfax_orders",
    )

    payment_method = models.CharField(max_length=8, choices=PAY_CHOICES)
    payment_reference = models.CharField(
        max_length=200, blank=True,
        help_text="USDT transaction hash (TXID) or bank wire reference.",
    )
    payment_proof = models.FileField(
        upload_to=_proof_path, storage=_private_storage,
        null=True, blank=True,
    )

    # Price snapshot at order time (config prices may change later).
    price_amount = models.DecimalField(max_digits=10, decimal_places=2)
    price_currency = models.CharField(max_length=3, default="USD")

    status = models.CharField(
        max_length=20, choices=STATUS_CHOICES, default=STATUS_AWAITING_PAYMENT,
    )

    pdf_file = models.FileField(
        upload_to=_pdf_path, storage=_private_storage,
        null=True, blank=True,
    )
    pdf_filename = models.CharField(max_length=200, blank=True)
    delivery_email_sent = models.BooleanField(default=False)

    requested_at = models.DateTimeField(auto_now_add=True)
    payment_submitted_at = models.DateTimeField(null=True, blank=True)
    paid_at = models.DateTimeField(null=True, blank=True)
    delivered_at = models.DateTimeField(null=True, blank=True)

    payment_confirmed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name="+",
    )
    delivered_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name="+",
    )
    staff_note = models.TextField(blank=True)

    class Meta:
        ordering = ["-requested_at"]
        indexes = [
            models.Index(fields=["status"]),
            models.Index(fields=["vin"]),
            models.Index(fields=["buyer_email"]),
        ]

    def __str__(self) -> str:
        return f"{self.reference_code} ({self.status})"

    @property
    def reference_code(self) -> str:
        """Customer-facing order reference (used in wire memos / support)."""
        return f"CARFAX-{self.pk:05d}" if self.pk else "CARFAX-?????"

    @property
    def price_display(self) -> str:
        if self.price_currency == "LYD":
            return f"{self.price_amount:,.2f} LYD"
        return f"${self.price_amount:,.2f}"

    @property
    def is_downloadable(self) -> bool:
        return self.status == self.STATUS_DELIVERED and bool(self.pdf_file)

    @property
    def is_open(self) -> bool:
        """True while the order is still progressing (not terminal)."""
        return self.status in (
            self.STATUS_AWAITING_PAYMENT,
            self.STATUS_PAYMENT_SUBMITTED,
            self.STATUS_PAID,
        )

    @property
    def can_submit_payment(self) -> bool:
        """Buyer may (re)submit a payment reference until staff confirm it."""
        return self.status in (
            self.STATUS_AWAITING_PAYMENT,
            self.STATUS_PAYMENT_SUBMITTED,
        )
