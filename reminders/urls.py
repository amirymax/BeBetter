from django.urls import path

from .api import reminder_settings

urlpatterns = [
    path("reminders/", reminder_settings, name="api-reminders"),
]
