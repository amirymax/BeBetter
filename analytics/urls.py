from django.urls import path

from . import api

urlpatterns = [
    path("track/visit/", api.track_visit, name="api-track-visit"),
]
