from rest_framework.authentication import TokenAuthentication

from analytics.tracking import record_activity
from reminders.capture import remember_client


class BearerTokenAuthentication(TokenAuthentication):
    """Accepts 'Authorization: Bearer <token>' (DRF's default keyword is 'Token')."""

    keyword = "Bearer"

    def authenticate_credentials(self, key):
        user, token = super().authenticate_credentials(key)
        record_activity(user)  # daily-active tracking
        return user, token

    def authenticate(self, request):
        result = super().authenticate(request)
        if result:
            remember_client(result[0], request)  # time zone + language for bot reminders
        return result
