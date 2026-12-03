from django.urls import path

from .api import games, jigsaw_levels, play

urlpatterns = [
    path("games/", games, name="api-games"),
    path("games/jigsaw/levels/", jigsaw_levels, name="api-jigsaw-levels"),
    path("games/<str:game>/", play, name="api-games-play"),
]
