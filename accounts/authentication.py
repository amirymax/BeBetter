from rest_framework.authentication import TokenAuthentication

from analytics.tracking import record_activity


class BearerTokenAuthentication(TokenAuthentication):
    """Accepts 'Authorization: Bearer <token>' (DRF's default keyword is 'Token')."""

    keyword = "Bearer"

    def authenticate_credentials(self, key):
        user, token = super().authenticate_credentials(key)
        record_activity(user)  # daily-active tracking
        return user, token
