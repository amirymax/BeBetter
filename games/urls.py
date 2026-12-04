from django.urls import path

from .api import games, jigsaw_levels, play, ranking, start

urlpatterns = [
    path("games/", games, name="api-games"),
    path("games/jigsaw/levels/", jigsaw_levels, name="api-jigsaw-levels"),
    path("games/ranking/", ranking, name="api-games-ranking"),
    path("games/<str:game>/start/", start, name="api-games-start"),
    path("games/<str:game>/", play, name="api-games-play"),
]
