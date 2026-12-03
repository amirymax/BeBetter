from django.urls import path
from rest_framework.routers import DefaultRouter

from .views import HabitViewSet, achievements_view, today_view

router = DefaultRouter()
router.register("habits", HabitViewSet, basename="habit")

urlpatterns = [
    path("today/", today_view, name="api-today"),
    path("achievements/", achievements_view, name="api-achievements"),
    *router.urls,
]
