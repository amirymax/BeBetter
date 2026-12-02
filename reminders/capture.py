"""Remembers each user's time zone and language from their requests, so reminders use their clock."""
import logging
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.core.cache import cache
from django.utils.translation import get_language_from_request

log = logging.getLogger(__name__)


def _valid_tz(name: str) -> str:
    name = (name or "").strip()[:64]
    if not name:
        return ""
    try:
        ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return ""
    return name


def remember_client(user, request):
    """Stores X-Timezone and the request language on the user's ReminderSettings. Never raises."""
    try:
        tz = _valid_tz(request.headers.get("X-Timezone", ""))
        lang = "ru" if (get_language_from_request(request) or "").startswith("ru") else "en"
        key = f"remclient:{user.pk}"
        if cache.get(key) == (tz, lang):
            return
        from .models import ReminderSettings

        rs, _ = ReminderSettings.objects.get_or_create(user=user, defaults={"timezone": tz, "language": lang})
        changed = []
        if tz and rs.timezone != tz:
            rs.timezone = tz
            changed.append("timezone")
        if rs.language != lang:
            rs.language = lang
            changed.append("language")
        if changed:
            rs.save(update_fields=[*changed, "updated_at"])
        cache.set(key, (tz, lang), 60 * 60)
    except Exception:
        log.exception("remember_client failed")
