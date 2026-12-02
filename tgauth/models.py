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


class BotSubscriber(models.Model):
    """
    Everyone who reached the bot (pressed Start / wrote to it, or opened the Mini App),
    whether or not they created an account. This is the mailing list.
    """

    SOURCE_BOT = "bot"
    SOURCE_MINIAPP = "miniapp"
    SOURCES = [(SOURCE_BOT, "Bot chat"), (SOURCE_MINIAPP, "Mini App")]

    telegram_id = models.BigIntegerField(unique=True)
    username = models.CharField(max_length=64, blank=True)
    first_name = models.CharField(max_length=128, blank=True)
    last_name = models.CharField(max_length=128, blank=True)
    language_code = models.CharField(max_length=16, blank=True)
    is_premium = models.BooleanField(default=False)

    source = models.CharField(max_length=10, choices=SOURCES)          # how they first came
    started = models.BooleanField(default=False)                       # wrote to the bot -> it may message them
    allows_write = models.BooleanField(default=False)                  # Mini App granted "allow messages"
    blocked = models.BooleanField(default=False)                       # they blocked the bot
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                             on_delete=models.SET_NULL, related_name="bot_subscriptions")

    first_seen = models.DateTimeField(auto_now_add=True, db_index=True)
    last_seen = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-first_seen"]

    def __str__(self):
        return f"@{self.username}" if self.username else str(self.telegram_id)

    @property
    def can_message(self):
        return (self.started or self.allows_write) and not self.blocked

    @classmethod
    def touch(cls, tg_user: dict, source: str, started: bool):
        """Create or refresh a subscriber from a Telegram `User` object. Never raises."""
        import logging

        try:
            tg_id = tg_user.get("id")
            if not isinstance(tg_id, int) or tg_user.get("is_bot"):
                return None
            fields = {
                "username": tg_user.get("username") or "",
                "first_name": (tg_user.get("first_name") or "")[:128],
                "last_name": (tg_user.get("last_name") or "")[:128],
                "language_code": tg_user.get("language_code") or "",
                "is_premium": bool(tg_user.get("is_premium")),
            }
            sub, created = cls.objects.get_or_create(telegram_id=tg_id, defaults={**fields, "source": source,
                                                                                   "started": started})
            changed = not created and any(getattr(sub, k) != v for k, v in fields.items())
            for k, v in fields.items():
                setattr(sub, k, v)
            if started and not sub.started:
                sub.started, changed = True, True
            if started and sub.blocked:
                sub.blocked, changed = False, True  # writing again means they unblocked
            if tg_user.get("allows_write_to_pm") and not sub.allows_write:
                sub.allows_write, changed = True, True
            if not sub.user_id:
                link = TelegramLink.objects.filter(telegram_id=tg_id).only("user_id").first()
                if link:
                    sub.user_id, changed = link.user_id, True
            if changed or not created:
                sub.save()  # also bumps last_seen
            return sub
        except Exception:
            logging.getLogger(__name__).exception("BotSubscriber.touch failed")
            return None


ADMIN_LOGIN_TTL = timedelta(minutes=5)


class AdminLoginToken(models.Model):
    """One-time link the bot gives staff (/admin): opening it logs them into the admin panel."""

    key = models.CharField(max_length=64, unique=True, default=new_key)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="admin_login_tokens")
    created_at = models.DateTimeField(auto_now_add=True)
    used_at = models.DateTimeField(null=True, blank=True)

    def is_valid(self, now=None):
        return self.used_at is None and (now or timezone.now()) <= self.created_at + ADMIN_LOGIN_TTL
