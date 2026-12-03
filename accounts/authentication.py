from rest_framework.authentication import TokenAuthentication

from analytics.tracking import record_activity
from habits.timezones import user_tz
from reminders.capture import remember_client


class BearerTokenAuthentication(TokenAuthentication):
    """Accepts 'Authorization: Bearer <token>' (DRF's default keyword is 'Token')."""

    keyword = "Bearer"

    def authenticate(self, request):
        result = super().authenticate(request)
        if result:
            record_activity(result[0], user_tz(request))  # daily-active tracking, on the user's own date
            remember_client(result[0], request)  # time zone + language for bot reminders
        return result
