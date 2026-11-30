from django.urls import path

from . import api

urlpatterns = [
    path("login/", api.login, name="api-login"),
    path("logout/", api.logout, name="api-logout"),
    path("me/", api.me, name="api-me"),
]
