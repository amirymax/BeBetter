import secrets
from datetime import timedelta

from django.conf import settings
from django.db import models
from django.utils import timezone

KEY_TTL = timedelta(minutes=10)          # time to press Start in the bot
RESET_WINDOW = timedelta(minutes=15)     # time to set a new password after verifying


def new_key():
    # Telegram deep-link payload: up to 64 chars of A-Z a-z 0-9 _ -
    return secrets.token_urlsafe(24)  # 32 chars


class TelegramLink(models.Model):
    """One BeBetter account <-> one Telegram account."""

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="telegram")
    telegram_id = models.BigIntegerField(unique=True)
    telegram_username = models.CharField(max_length=64, blank=True)
    linked_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.user} <-> tg:{self.telegram_id}"


class Verification(models.Model):
    SIGNUP = "signup"
    RESET = "reset"
    PURPOSES = [(SIGNUP, "Sign up"), (RESET, "Password reset")]

    PENDING = "pending"      # waiting for the user to press Start in the bot
    VERIFIED = "verified"    # bot confirmed the Telegram account
    REJECTED = "rejected"    # bot refused (see `reason`)
    USED = "used"            # finished: account created / password changed
    STATUSES = [(s, s) for s in (PENDING, VERIFIED, REJECTED, USED)]

    key = models.CharField(max_length=64, unique=True, default=new_key)
    purpose = models.CharField(max_length=10, choices=PURPOSES)
    status = models.CharField(max_length=10, choices=STATUSES, default=PENDING)
    reason = models.CharField(max_length=40, blank=True)

    # signup: the form data (password already hashed); reset: the account
    first_name = models.CharField(max_length=150, blank=True)
    username = models.CharField(max_length=150, blank=True)
    password_hash = models.CharField(max_length=256, blank=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.CASCADE)

    telegram_id = models.BigIntegerField(null=True, blank=True)
    telegram_username = models.CharField(max_length=64, blank=True)

    language = models.CharField(max_length=8, default="en")  # site language; the bot answers in it

    created_at = models.DateTimeField(auto_now_add=True)
    verified_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [models.Index(fields=["created_at"])]

    def __str__(self):
        return f"{self.purpose}:{self.status} {self.username}"

    @property
    def expires_at(self):
        if self.status == self.VERIFIED and self.purpose == self.RESET:
            return self.verified_at + RESET_WINDOW
        return self.created_at + KEY_TTL

    def is_expired(self, now=None):
        if self.status in (self.USED, self.REJECTED):
            return False
        if self.status == self.VERIFIED and self.purpose == self.SIGNUP:
            return False  # verified sign-up completes on the next poll
        return (now or timezone.now()) > self.expires_at
