"""Anonymous page-view beacon from the frontend (website and Mini App)."""
import re
from urllib.parse import urlsplit

from django.conf import settings
from django.core.cache import cache
from rest_framework.decorators import api_view, authentication_classes, permission_classes, throttle_classes
from rest_framework.exceptions import AuthenticationFailed
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from accounts.authentication import BearerTokenAuthentication
from tgauth.throttles import RealIPScopedThrottle

from .models import PageView, Visitor

VID_RE = re.compile(r"^[A-Za-z0-9-]{8,40}$")
BOT_UA = re.compile(r"bot|crawl|spider|slurp|preview|headless", re.I)


def _device(ua):
    ua = ua.lower()
    if "ipad" in ua or "tablet" in ua:
        return Visitor.TABLET
    if "mobi" in ua or "android" in ua or "iphone" in ua:
        return Visitor.MOBILE
    return Visitor.DESKTOP


def _external_host(url):
    host = (urlsplit(url).hostname or "").lower().removeprefix("www.")
    own = (urlsplit(settings.SITE_URL).hostname or "").lower().removeprefix("www.")
    return "" if not host or host == own else host[:200]


class OptionalBearer(BearerTokenAuthentication):
    """A stale token must not lose the page view: treat it as anonymous."""

    def authenticate(self, request):
        try:
            return super().authenticate(request)
        except AuthenticationFailed:
            return None


class TrackThrottle(RealIPScopedThrottle):
    scope = "track"


@api_view(["POST"])
@authentication_classes([OptionalBearer])
@permission_classes([AllowAny])
@throttle_classes([TrackThrottle])
def track_visit(request):
    data = request.data if isinstance(request.data, dict) else {}
    vid = str(data.get("vid") or "")
    ua = request.META.get("HTTP_USER_AGENT", "")
    if not VID_RE.match(vid) or BOT_UA.search(ua):
        return Response(status=204)
    path = str(data.get("path") or "/").split("?")[0].split("#")[0][:200] or "/"

    visitor, created = Visitor.objects.get_or_create(visitor_id=vid, defaults={
        "landing_path": path,
        "referrer": _external_host(str(data.get("ref") or "")),
        "utm_source": str(data.get("utm") or "")[:64],
        "device": _device(ua),
        "in_telegram": bool(data.get("tg")),
    })
    user = request.user if request.user.is_authenticated else None
    if user and visitor.user_id != user.pk:
        visitor.user = user
        visitor.save()
    elif not created:
        visitor.save(update_fields=["last_seen"])

    # React may fire twice for one navigation: count a path once per visitor per 30 s.
    key = f"pv:{vid}:{path}"
    if cache.add(key, 1, 30):
        PageView.objects.create(visitor=visitor, path=path)
    return Response(status=204)
