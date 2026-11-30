from datetime import date, tzinfo
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.utils import timezone


def user_tz(request) -> tzinfo:
    """
    The user's timezone.

    The frontend sends its IANA timezone in the X-Timezone header (e.g. "Asia/Dushanbe"),
    so "today" matches the user's clock, not the server's. Falls back to settings.TIME_ZONE.
    """
    tz_name = request.headers.get("X-Timezone", "").strip()
    if tz_name:
        try:
            return ZoneInfo(tz_name)
        except (ZoneInfoNotFoundError, ValueError):
            pass
    return timezone.get_default_timezone()


def user_today(request) -> date:
    return timezone.localdate(timezone=user_tz(request))


def local_date(dt, tz: tzinfo) -> date:
    return timezone.localtime(dt, tz).date()
