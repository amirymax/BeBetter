from django.urls import path

from .api import games, play

urlpatterns = [
    path("games/", games, name="api-games"),
    path("games/<str:game>/", play, name="api-games-play"),
]
