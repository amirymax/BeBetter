from django.urls import path

from . import api

urlpatterns = [
    path("register/", api.register, name="api-register"),
    path("login/", api.login, name="api-login"),
    path("logout/", api.logout, name="api-logout"),
    path("me/", api.me, name="api-me"),
]
