from django.contrib import admin
from django.urls import path, include

urlpatterns = [
    path('admin/', admin.site.urls),
    path('api/', include('tgauth.urls')),  # register, password reset, Telegram webhook
    path('api/auth/', include('accounts.api_urls')),
    path('api/', include('habits.urls')),
    path('', include('accounts.urls')),
]
