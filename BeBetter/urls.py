from django.contrib import admin
from django.urls import path, include
from django.views.generic import RedirectView

from analytics import views as panel
from tgauth import views as tg_views

admin.site.site_header = "BeBetter admin"
admin.site.site_title = "BeBetter admin"
admin.site.index_template = "analytics/admin_index.html"

urlpatterns = [
    path('admin/panel/', panel.panel_page, name='admin-panel'),
    path('admin/panel/api/<slug:section>/', panel.panel_api, name='admin-panel-api'),
    path('admin/panel/subscribers.csv', panel.subscribers_export, name='admin-panel-subscribers-csv'),
    path('admin/telegram-login/<str:key>/', tg_views.admin_telegram_login, name='admin-telegram-login'),
    path('admin/stats/', RedirectView.as_view(pattern_name='admin-panel')),  # the old dashboard
    path('admin/', admin.site.urls),
    path('api/', include('tgauth.urls')),  # register, password reset, Telegram webhook
    path('api/', include('analytics.urls')),  # page-view beacon
    path('api/auth/', include('accounts.api_urls')),
    path('api/', include('habits.urls')),
    path('api/', include('reminders.urls')),
    path('api/', include('ranking.urls')),  # opt-in leaderboard
    path('api/', include('games.urls')),  # mini games: personal bests
    path('api/', include('tasks.urls')),  # day planner
    path('', include('accounts.urls')),
]
