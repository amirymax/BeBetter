"""Cheap event recording. Never raises: analytics must not break a request."""
import logging

from django.core.cache import cache
from django.utils import timezone

log = logging.getLogger(__name__)


def record_activity(user, tz=None):
    """Marks `user` active on their local `today` (tz from X-Timezone; server zone if unknown).
    At most one DB write per user per day per process cache."""
    today = timezone.localdate(timezone=tz) if tz else timezone.localdate()
    key = f"act:{user.pk}:{today.isoformat()}"
    if cache.get(key):
        return
    try:
        from .models import UserActivity

        UserActivity.objects.get_or_create(user=user, date=today)
        cache.set(key, 1, 60 * 60 * 26)
    except Exception:
        log.exception("record_activity failed")


def record_login(user, method):
    try:
        from .models import LoginEvent

        LoginEvent.objects.create(user=user, method=method)
        record_activity(user)
    except Exception:
        log.exception("record_login failed")
