from django.conf import settings
from django.db import models


class UserActivity(models.Model):
    """One row per user per day they used the app (any authenticated API call)."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="activity")
    date = models.DateField(db_index=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "date"], name="unique_user_activity_day")]
        verbose_name_plural = "user activity"


class LoginEvent(models.Model):
    PASSWORD = "password"            # login form on the site
    MINIAPP = "miniapp"              # automatic login when the Mini App opens
    SIGNUP_SITE = "signup_site"      # account created on the site (Telegram deep link)
    SIGNUP_MINIAPP = "signup_miniapp"
    RESET = "reset"                  # logged in after a password reset
    METHODS = [(m, m) for m in (PASSWORD, MINIAPP, SIGNUP_SITE, SIGNUP_MINIAPP, RESET)]

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="logins")
    method = models.CharField(max_length=20, choices=METHODS)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]
