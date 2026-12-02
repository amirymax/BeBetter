"""Web Push (browser notifications) via pywebpush and VAPID keys from settings."""
import json
import logging

from django.conf import settings
from django.utils import timezone

log = logging.getLogger(__name__)


def push_available() -> bool:
    return bool(settings.VAPID_PUBLIC_KEY and settings.VAPID_PRIVATE_KEY)


def send_push(sub, title: str, body: str, url: str = "/", tag: str = "bebetter-reminder") -> bool:
    """Sends one notification. Deletes the subscription if the browser says it's gone. Never raises."""
    from pywebpush import WebPushException, webpush

    if not push_available():
        return False
    payload = json.dumps({"title": title, "body": body, "url": url, "tag": tag})
    try:
        webpush(
            subscription_info={"endpoint": sub.endpoint, "keys": {"p256dh": sub.p256dh, "auth": sub.auth}},
            data=payload,
            vapid_private_key=settings.VAPID_PRIVATE_KEY,
            vapid_claims={"sub": settings.SITE_URL},
            ttl=60 * 60,  # drop it if the device stays offline for an hour
            timeout=10,
        )
    except WebPushException as exc:
        status = getattr(exc.response, "status_code", None)
        if status in (404, 410):  # unsubscribed / expired
            sub.delete()
        else:
            log.warning("web push to %s failed: %s", sub.user_id, exc)
        return False
    except Exception:
        log.exception("web push failed")
        return False
    sub.last_success_at = timezone.now()
    sub.save(update_fields=["last_success_at"])
    return True
