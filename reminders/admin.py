from django.contrib import admin

from .models import ReminderSettings


@admin.register(ReminderSettings)
class ReminderSettingsAdmin(admin.ModelAdmin):
    list_display = ["user", "enabled", "interval_hours", "start_hour", "end_hour", "timezone", "language",
                    "sent_count", "last_sent_at"]
    list_filter = ["enabled", "interval_hours", "language"]
    search_fields = ["user__username", "timezone"]
    readonly_fields = ["last_slot", "last_sent_at", "sent_count", "updated_at"]
