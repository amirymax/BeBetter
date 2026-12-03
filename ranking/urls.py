from django.urls import path

from .api import ranking

urlpatterns = [path("ranking/", ranking, name="api-ranking")]
