from django.contrib import admin

from .models import Habit, HabitLog


@admin.register(Habit)
class HabitAdmin(admin.ModelAdmin):
    list_display = ["name", "user", "schedule_type", "archived", "created_at"]
    list_filter = ["schedule_type", "archived"]
    search_fields = ["name", "user__username"]


@admin.register(HabitLog)
class HabitLogAdmin(admin.ModelAdmin):
    list_display = ["habit", "date"]
    list_filter = ["date"]
