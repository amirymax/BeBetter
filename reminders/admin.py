from django.contrib import admin

from .models import PushSubscription, ReminderSettings


@admin.register(ReminderSettings)
class ReminderSettingsAdmin(admin.ModelAdmin):
    list_display = ["user", "enabled", "push_enabled", "interval_hours", "start_hour", "end_hour", "timezone", "language",
                    "sent_count", "last_sent_at"]
    list_filter = ["enabled", "interval_hours", "language"]
    search_fields = ["user__username", "timezone"]
    readonly_fields = ["last_slot", "last_sent_at", "sent_count", "updated_at"]


@admin.register(PushSubscription)
class PushSubscriptionAdmin(admin.ModelAdmin):
    list_display = ["user", "user_agent", "created_at", "last_success_at"]
    search_fields = ["user__username"]
    readonly_fields = ["endpoint", "p256dh", "auth", "user_agent", "created_at", "last_success_at"]
