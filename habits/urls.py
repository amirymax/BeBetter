from django.urls import path
from rest_framework.routers import DefaultRouter

from .views import HabitViewSet, today_view

router = DefaultRouter()
router.register("habits", HabitViewSet, basename="habit")

urlpatterns = [
    path("today/", today_view, name="api-today"),
    *router.urls,
]
