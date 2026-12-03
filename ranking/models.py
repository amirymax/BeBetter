from django.conf import settings
from django.db import models


class RankingProfile(models.Model):
    """Opt-in to the public ranking. Shows the first name, username and points, never habits."""

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="ranking")
    visible = models.BooleanField(default=False)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.user} ({'visible' if self.visible else 'hidden'})"
