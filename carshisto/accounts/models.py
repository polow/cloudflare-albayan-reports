"""
Client portal data models.

Phase 7A defines the full schema so later phases (7B-7G) only add views/UI,
not migrations. All FK relationships use SET_NULL for "audit trail" fields
(posted_by, assigned_by, etc.) and CASCADE for "ownership" fields.
"""
from django.conf import settings
from django.db import models
from django.utils import timezone
import secrets


def _new_token() -> str:
    """44-char URL-safe random token."""
    return secrets.token_urlsafe(32)


def shipment_image_path(instance, filename: str) -> str:
    """Per-car upload path with timestamp prefix to avoid collisions."""
    ts = int((instance.taken_at or timezone.now()).timestamp())
    safe = filename.replace("/", "_").replace("\\", "_")
    return f"clients/cars/{instance.car_id}/{ts}_{safe}"


# --------------------------------------------------------------------------
# 1. ClientProfile -- 1:1 augment of Django User for clients (is_staff=False)
# --------------------------------------------------------------------------
class ClientProfile(models.Model):
    LANG_CHOICES = (("en", "English"), ("ar", "عربي"))

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="client_profile",
    )
    phone = models.CharField(max_length=32, blank=True)
    address = models.TextField(blank=True)
    pref_lang = models.CharField(max_length=2, default="ar", choices=LANG_CHOICES)
    notes_for_staff = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "client profile"
        verbose_name_plural = "client profiles"

    def __str__(self) -> str:
        return f"profile<{self.user_id}:{self.user.username}>"


# --------------------------------------------------------------------------
# 2. ClientCar -- through-table linking clients to Cars (does not mutate Car)
# --------------------------------------------------------------------------
class ClientCar(models.Model):
    ROLE_CHOICES = (("owner", "Owner"), ("observer", "Observer"))

    client = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="client_cars",
    )
    car = models.ForeignKey(
        "cars.Car",
        on_delete=models.CASCADE,
        related_name="client_links",
    )
    role = models.CharField(max_length=16, default="owner", choices=ROLE_CHOICES)
    note = models.TextField(blank=True)
    assigned_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True, blank=True,
        related_name="+",
    )
    assigned_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = [("client", "car")]
        indexes = [
            models.Index(fields=["client"]),
            models.Index(fields=["car"]),
        ]
        verbose_name = "client-car link"

    def __str__(self) -> str:
        return f"clientcar<{self.client_id} {self.car_id}>"


# --------------------------------------------------------------------------
# 3. LedgerEntry -- account-level deposits + per-car charges
# --------------------------------------------------------------------------
class LedgerEntry(models.Model):
    ENTRY_TYPES = (
        ("deposit", "Deposit"),
        ("charge", "Charge"),
        ("refund", "Refund"),
        ("adjustment", "Adjustment"),
    )

    client = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="ledger_entries",
    )
    car = models.ForeignKey(
        "cars.Car",
        on_delete=models.SET_NULL,
        null=True, blank=True,
        related_name="ledger_entries",
    )
    entry_type = models.CharField(max_length=16, choices=ENTRY_TYPES)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    currency = models.CharField(max_length=3, default="USD")
    original_amount = models.DecimalField(
        max_digits=12, decimal_places=2, null=True, blank=True,
    )
    original_currency = models.CharField(max_length=3, blank=True)
    reference = models.CharField(max_length=64, blank=True)
    note = models.TextField(blank=True)
    occurred_at = models.DateTimeField(default=timezone.now)
    posted_at = models.DateTimeField(auto_now_add=True)
    posted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name="+",
    )
    is_void = models.BooleanField(default=False)
    voided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True, blank=True,
        related_name="+",
    )
    voided_at = models.DateTimeField(null=True, blank=True)
    voided_reason = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["-occurred_at"]
        indexes = [
            models.Index(fields=["client", "-occurred_at"]),
            models.Index(fields=["car"]),
            models.Index(fields=["is_void"]),
        ]

    def __str__(self) -> str:
        return f"ledger<{self.client_id} {self.entry_type} {self.amount}>"


# --------------------------------------------------------------------------
# 4. CargoEvent -- shipping timeline per Car (status + location + note)
# --------------------------------------------------------------------------
class CargoEvent(models.Model):
    STATUS_CHOICES = (
        ("purchased", "Purchased at auction"),
        ("at_auction_yard", "At auction yard"),
        ("in_transit_to_port", "In transit to port"),
        ("at_origin_port", "At origin port"),
        ("loaded", "Loaded onto vessel"),
        ("at_sea", "At sea"),
        ("at_destination_port", "At destination port"),
        ("customs", "Customs clearance"),
        ("ready_for_pickup", "Ready for pickup"),
        ("delivered", "Delivered to client"),
    )

    car = models.ForeignKey(
        "cars.Car",
        on_delete=models.CASCADE,
        related_name="cargo_events",
    )
    status = models.CharField(max_length=32, choices=STATUS_CHOICES)
    location = models.CharField(max_length=200, blank=True)
    occurred_at = models.DateTimeField(default=timezone.now)
    note = models.TextField(blank=True)
    posted_at = models.DateTimeField(auto_now_add=True)
    posted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name="+",
    )
    is_void = models.BooleanField(default=False)

    class Meta:
        ordering = ["-occurred_at"]
        indexes = [
            models.Index(fields=["car", "-occurred_at"]),
            models.Index(fields=["status"]),
        ]

    def __str__(self) -> str:
        return f"cargo<{self.car_id} {self.status}>"


# --------------------------------------------------------------------------
# 5. ShipmentImage -- arrival photos per Car
# --------------------------------------------------------------------------
class ShipmentImage(models.Model):
    car = models.ForeignKey(
        "cars.Car",
        on_delete=models.CASCADE,
        related_name="shipment_images",
    )
    image = models.ImageField(upload_to=shipment_image_path, max_length=400)
    thumbnail = models.ImageField(
        upload_to=shipment_image_path, max_length=400, blank=True,
    )
    caption = models.CharField(max_length=200, blank=True)
    taken_at = models.DateTimeField(default=timezone.now)
    uploaded_at = models.DateTimeField(auto_now_add=True)
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name="+",
    )
    is_visible_to_client = models.BooleanField(default=True)
    sort_order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["sort_order", "-taken_at"]
        indexes = [models.Index(fields=["car", "sort_order"])]

    def __str__(self) -> str:
        return f"img<{self.car_id} {self.pk}>"


# --------------------------------------------------------------------------
# 6. PasswordResetToken -- staff-issuable + email
# --------------------------------------------------------------------------
class PasswordResetToken(models.Model):
    DELIVERY_CHOICES = (("email", "email"), ("staff", "staff-relay"))

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="reset_tokens",
    )
    token = models.CharField(
        max_length=64, unique=True, db_index=True, default=_new_token,
    )
    expires_at = models.DateTimeField()
    used_at = models.DateTimeField(null=True, blank=True)
    issued_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True, blank=True,
        related_name="+",
    )
    issued_at = models.DateTimeField(auto_now_add=True)
    delivery = models.CharField(
        max_length=16, choices=DELIVERY_CHOICES, default="email",
    )

    class Meta:
        ordering = ["-issued_at"]

    def is_valid(self) -> bool:
        return (self.used_at is None) and (timezone.now() < self.expires_at)


# --------------------------------------------------------------------------
# 7. LoginAttempt -- audit + rate limit
# --------------------------------------------------------------------------
class LoginAttempt(models.Model):
    username = models.CharField(max_length=150, db_index=True)
    ip = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=400, blank=True)
    success = models.BooleanField(default=False)
    attempted_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-attempted_at"]
        indexes = [
            models.Index(fields=["username", "-attempted_at"]),
            models.Index(fields=["ip", "-attempted_at"]),
        ]
