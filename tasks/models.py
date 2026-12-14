from django.conf import settings
from django.db import models


class Task(models.Model):
    """A one-off to-do for a given day (habits are the repeating things)."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="tasks")
    title = models.CharField(max_length=200)
    date = models.DateField()
    time = models.TimeField(null=True, blank=True)
    done = models.BooleanField(default=False)
    done_at = models.DateTimeField(null=True, blank=True)
    pinned = models.BooleanField(default=False)
    manual_order = models.BooleanField(default=False)
    position = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        # tasks with a time first, in time order; then the rest in the order they were added
        ordering = [models.F("time").asc(nulls_last=True), "position", "id"]
        indexes = [models.Index(fields=["user", "date"])]

    def __str__(self):
        return f"{self.date} {self.title}"
