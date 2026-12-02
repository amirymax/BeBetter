from django.urls import path

from .api import push_key, push_subscribe, push_test, push_unsubscribe, reminder_settings

urlpatterns = [
    path("reminders/", reminder_settings, name="api-reminders"),
    path("push/key/", push_key, name="api-push-key"),
    path("push/subscribe/", push_subscribe, name="api-push-subscribe"),
    path("push/unsubscribe/", push_unsubscribe, name="api-push-unsubscribe"),
    path("push/test/", push_test, name="api-push-test"),
]
