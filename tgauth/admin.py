from django.contrib import admin

from .models import TelegramLink, Verification


@admin.register(TelegramLink)
class TelegramLinkAdmin(admin.ModelAdmin):
    list_display = ["user", "telegram_id", "telegram_username", "linked_at"]
    search_fields = ["user__username", "telegram_username", "telegram_id"]


@admin.register(Verification)
class VerificationAdmin(admin.ModelAdmin):
    list_display = ["purpose", "status", "reason", "username", "telegram_username", "created_at"]
    list_filter = ["purpose", "status"]
    exclude = ["password_hash", "key"]
