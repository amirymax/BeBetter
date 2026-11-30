from django.contrib import admin
from django.urls import path, include

from analytics.views import stats_view

admin.site.site_header = "BeBetter admin"
admin.site.site_title = "BeBetter admin"
admin.site.index_template = "analytics/admin_index.html"

urlpatterns = [
    path('admin/stats/', stats_view, name='admin-stats'),
    path('admin/', admin.site.urls),
    path('api/', include('tgauth.urls')),  # register, password reset, Telegram webhook
    path('api/auth/', include('accounts.api_urls')),
    path('api/', include('habits.urls')),
    path('', include('accounts.urls')),
]
