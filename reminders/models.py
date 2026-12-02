from datetime import datetime, timedelta, tzinfo
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.conf import settings
from django.db import models

DEFAULT_INTERVAL = 3
DEFAULT_START = 9
DEFAULT_END = 21
INTERVALS = (2, 3, 4, 6)
GRACE = timedelta(hours=1)  # a slot missed by more than this (server down) is skipped, not sent late


class ReminderSettings(models.Model):
    """
    Per-user habit reminders sent by the bot. Reminders go out at fixed local times:
    start_hour, start_hour + interval, ... up to end_hour (e.g. 9, 12, 15, 18, 21),
    and only when the user still has unfinished habits today.
    """

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="reminders")
    enabled = models.BooleanField(default=True)        # Telegram bot reminders
    push_enabled = models.BooleanField(default=True)   # browser notifications (needs a PushSubscription)
    interval_hours = models.PositiveSmallIntegerField(default=DEFAULT_INTERVAL)
    start_hour = models.PositiveSmallIntegerField(default=DEFAULT_START)  # local time, inclusive
    end_hour = models.PositiveSmallIntegerField(default=DEFAULT_END)      # local time, inclusive

    # Learned from the user's requests (X-Timezone / Accept-Language headers).
    timezone = models.CharField(max_length=64, blank=True)
    language = models.CharField(max_length=8, default="en")

    last_slot = models.DateTimeField(null=True, blank=True)  # the slot we last handled (sent or skipped)
    last_sent_at = models.DateTimeField(null=True, blank=True)
    sent_count = models.PositiveIntegerField(default=0)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name_plural = "reminder settings"

    def __str__(self):
        return f"reminders of {self.user}"

    @property
    def tz(self) -> tzinfo | None:
        if not self.timezone:
            return None
        try:
            return ZoneInfo(self.timezone)
        except (ZoneInfoNotFoundError, ValueError):
            return None

    def slot_hours(self) -> list[int]:
        step = self.interval_hours if self.interval_hours in INTERVALS else DEFAULT_INTERVAL
        return list(range(self.start_hour, self.end_hour + 1, step))

    def current_slot(self, now: datetime) -> datetime | None:
        """The slot (aware local datetime) that should be handled at `now`, if any."""
        tz = self.tz
        if tz is None:
            return None
        local = now.astimezone(tz)
        for hour in reversed(self.slot_hours()):
            slot = local.replace(hour=hour, minute=0, second=0, microsecond=0)
            if slot <= local:
                return slot if local - slot < GRACE else None
        return None

    def is_last_slot(self, slot: datetime) -> bool:
        return slot.hour == self.slot_hours()[-1]


class PushSubscription(models.Model):
    """A browser/device that allowed notifications (Web Push API subscription)."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="push_subscriptions")
    endpoint = models.URLField(max_length=1000, unique=True)
    p256dh = models.CharField(max_length=200)
    auth = models.CharField(max_length=100)
    user_agent = models.CharField(max_length=300, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    last_success_at = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return f"push of {self.user} ({self.user_agent[:40]})"
