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


from .export import subscribers_csv
from .models import BotSubscriber


@admin.register(BotSubscriber)
class BotSubscriberAdmin(admin.ModelAdmin):
    list_display = ["__str__", "first_name", "language_code", "source", "has_account", "can_message", "first_seen", "last_seen"]
    list_filter = ["source", "started", "blocked", "language_code", ("user", admin.EmptyFieldListFilter)]
    search_fields = ["username", "first_name", "last_name", "telegram_id", "user__username"]
    readonly_fields = [f.name for f in BotSubscriber._meta.fields]
    actions = ["export_csv"]

    @admin.display(boolean=True, description="Account")
    def has_account(self, obj):
        return obj.user_id is not None

    @admin.display(boolean=True, description="Can message")
    def can_message(self, obj):
        return obj.can_message

    def has_add_permission(self, request):
        return False

    @admin.action(description="Export selected to CSV (mailing list)")
    def export_csv(self, request, queryset):
        return subscribers_csv(queryset)
