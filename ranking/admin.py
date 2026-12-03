from django.contrib import admin

from .models import RankingProfile


@admin.register(RankingProfile)
class RankingProfileAdmin(admin.ModelAdmin):
    list_display = ["user", "visible", "updated_at"]
    list_filter = ["visible"]
    search_fields = ["user__username", "user__first_name"]
