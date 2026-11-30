from django.urls import path

from . import views

urlpatterns = [
    path("auth/register/", views.register, name="api-register"),
    path("auth/password-reset/", views.password_reset, name="api-password-reset"),
    path("auth/password-reset/confirm/", views.password_reset_confirm, name="api-password-reset-confirm"),
    path("auth/telegram/miniapp/", views.miniapp_auth, name="api-telegram-miniapp"),
    path("auth/telegram/<str:key>/", views.verification_status, name="api-telegram-status"),
    path("telegram/webhook/", views.webhook, name="telegram-webhook"),
]
