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


class Visitor(models.Model):
    """A browser that opened the website or the Mini App (random id kept in localStorage, no IP stored)."""

    MOBILE, TABLET, DESKTOP = "mobile", "tablet", "desktop"

    visitor_id = models.CharField(max_length=40, unique=True)
    first_seen = models.DateTimeField(auto_now_add=True, db_index=True)
    last_seen = models.DateTimeField(auto_now=True)
    landing_path = models.CharField(max_length=200, blank=True)
    referrer = models.CharField(max_length=200, blank=True)   # external site host, "" = direct
    utm_source = models.CharField(max_length=64, blank=True)
    device = models.CharField(max_length=10, blank=True)
    in_telegram = models.BooleanField(default=False)          # first opened as the Mini App
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                             on_delete=models.SET_NULL, related_name="site_visitors")

    class Meta:
        ordering = ["-first_seen"]

    def __str__(self):
        return self.visitor_id


class PageView(models.Model):
    visitor = models.ForeignKey(Visitor, on_delete=models.CASCADE, related_name="views")
    path = models.CharField(max_length=200)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]
