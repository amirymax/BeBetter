from django.conf import settings
from django.db import models


class Habit(models.Model):
    SCHEDULE_DAILY = "daily"
    SCHEDULE_WEEKDAYS = "weekdays"
    SCHEDULE_CHOICES = [
        (SCHEDULE_DAILY, "Every day"),
        (SCHEDULE_WEEKDAYS, "Specific weekdays"),
    ]

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="habits")
    name = models.CharField(max_length=100)
    emoji = models.CharField(max_length=16, default="✅")
    color = models.CharField(max_length=7, default="#8BC34A")  # hex, e.g. #8BC34A
    schedule_type = models.CharField(max_length=10, choices=SCHEDULE_CHOICES, default=SCHEDULE_DAILY)
    weekdays = models.JSONField(default=list, blank=True)  # 0=Mon .. 6=Sun, used when schedule_type="weekdays"
    archived = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "id"]

    def __str__(self):
        return f"{self.name} ({self.user})"

    def is_due(self, day):
        """Is this habit scheduled on the given date?"""
        if self.schedule_type == self.SCHEDULE_DAILY:
            return True
        return day.weekday() in self.weekdays


class HabitLog(models.Model):
    """One row = the habit was done on that date. No row = not done."""

    habit = models.ForeignKey(Habit, on_delete=models.CASCADE, related_name="logs")
    date = models.DateField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-date"]
        constraints = [
            models.UniqueConstraint(fields=["habit", "date"], name="unique_habit_log_per_day"),
        ]

    def __str__(self):
        return f"{self.habit.name} @ {self.date}"
