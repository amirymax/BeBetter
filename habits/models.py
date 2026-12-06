from django.conf import settings
from django.db import models


GAME_CHOICES = [("memory", "Memory match"), ("numbers", "Number rush"), ("colors", "Color words"), ("sudoku", "Sudoku"), ("jigsaw", "Jigsaw")]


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
    goal_days = models.PositiveSmallIntegerField(null=True, blank=True)  # target streak (scheduled days in a row)
    # Mini game that ticks this habit automatically when the user finishes a round (games app)
    game = models.CharField(max_length=20, choices=GAME_CHOICES, null=True, blank=True)
    # Order on the Today list (set by the user by dragging); new habits go to the end
    position = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["position", "created_at", "id"]

    def save(self, *args, **kwargs):
        if self._state.adding and not self.position and self.user_id:
            last = Habit.objects.filter(user_id=self.user_id).aggregate(m=models.Max("position"))["m"]
            self.position = (last or 0) + 1
        super().save(*args, **kwargs)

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


class Achievement(models.Model):
    """A badge: the habit's streak reached a goal the user set. Kept even if the habit is deleted."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="achievements")
    habit = models.ForeignKey(Habit, null=True, blank=True, on_delete=models.SET_NULL, related_name="achievements")
    habit_name = models.CharField(max_length=100)   # snapshot, for when the habit is deleted
    habit_emoji = models.CharField(max_length=16)
    goal_days = models.PositiveSmallIntegerField()
    achieved_on = models.DateField()                # the user's local date
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        constraints = [models.UniqueConstraint(fields=["habit", "goal_days"], name="unique_achievement_per_goal")]

    def __str__(self):
        return f"{self.habit_name}: {self.goal_days} days ({self.user})"
