from django.contrib import admin

from .models import Achievement, Habit, HabitLog


@admin.register(Habit)
class HabitAdmin(admin.ModelAdmin):
    list_display = ["name", "user", "schedule_type", "archived", "created_at"]
    list_filter = ["schedule_type", "archived"]
    search_fields = ["name", "user__username"]


@admin.register(HabitLog)
class HabitLogAdmin(admin.ModelAdmin):
    list_display = ["habit", "date"]
    list_filter = ["date"]


@admin.register(Achievement)
class AchievementAdmin(admin.ModelAdmin):
    list_display = ["habit_name", "user", "goal_days", "achieved_on"]
    list_filter = ["goal_days"]
    search_fields = ["habit_name", "user__username"]
