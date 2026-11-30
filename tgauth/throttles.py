from rest_framework.throttling import ScopedRateThrottle


class RealIPScopedThrottle(ScopedRateThrottle):
    """Throttle by the visitor's IP. nginx puts it in X-Real-IP (already resolved from Cloudflare)."""

    def get_ident(self, request):
        return request.META.get("HTTP_X_REAL_IP") or super().get_ident(request)
