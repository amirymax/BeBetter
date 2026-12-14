from datetime import date

from django.db import transaction
from django.db.models import F, Max
from django.utils import timezone
from django.utils.translation import gettext as _
from rest_framework import serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from habits.timezones import user_today

from .models import Task
from .serializers import TaskSerializer

MAX_OVERDUE = 50


def _parse_date(value, field="date") -> date:
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError):
        raise ValidationError({field: [_("Use the format YYYY-MM-DD.")]})


class OrderSerializer(serializers.Serializer):
    date = serializers.DateField()
    ids = serializers.ListField(child=serializers.IntegerField(min_value=1), allow_empty=False)


class TaskViewSet(viewsets.ModelViewSet):
    """
    GET    /api/tasks/?date=YYYY-MM-DD   tasks of that day
    GET    /api/tasks/overdue/           unfinished tasks from days before today (user's timezone)
    POST   /api/tasks/                   {title, date, time?}
    PATCH  /api/tasks/<id>/              any of {title, date, time, done, pinned}
    DELETE /api/tasks/<id>/
    """

    serializer_class = TaskSerializer
    http_method_names = ["get", "post", "patch", "delete"]

    def get_queryset(self):
        return Task.objects.filter(user=self.request.user)

    def list(self, request, *args, **kwargs):
        day = _parse_date(request.query_params.get("date"))
        tasks = self.get_queryset().filter(date=day)
        order = ["-pinned"]
        if not tasks.filter(manual_order=True).exists():
            order.append(F("time").asc(nulls_last=True))
        return Response(self.get_serializer(tasks.order_by(*order, "position", "id"), many=True).data)

    @action(detail=False, methods=["post"])
    @transaction.atomic
    def reorder(self, request):
        payload = OrderSerializer(data=request.data)
        payload.is_valid(raise_exception=True)
        ids = payload.validated_data["ids"]
        tasks = list(self.get_queryset().select_for_update().filter(date=payload.validated_data["date"]).order_by("id"))
        positions = {pk: i for i, pk in enumerate(ids, 1)}
        if len(positions) != len(ids) or set(positions) != {task.pk for task in tasks}:
            raise ValidationError({"ids": [_("Include each task for this date exactly once.")]})
        for task in tasks:
            task.position = positions[task.pk]
            task.manual_order = True
        Task.objects.bulk_update(tasks, ["position", "manual_order"])
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=False, methods=["get"])
    def overdue(self, request):
        tasks = self.get_queryset().filter(done=False, date__lt=user_today(request)).order_by("date", "id")[:MAX_OVERDUE]
        return Response(self.get_serializer(tasks, many=True).data)

    def perform_create(self, serializer):
        day = serializer.validated_data["date"]
        last = self.get_queryset().filter(date=day).aggregate(m=Max("position"))["m"]
        serializer.save(user=self.request.user, position=(last or 0) + 1)

    def perform_update(self, serializer):
        task = serializer.instance
        extra = {}
        if "done" in serializer.validated_data and serializer.validated_data["done"] != task.done:
            extra["done_at"] = timezone.now() if serializer.validated_data["done"] else None
        new_day = serializer.validated_data.get("date")
        if new_day and new_day != task.date:  # moved to another day: goes to the end of that day
            last = self.get_queryset().filter(date=new_day).aggregate(m=Max("position"))["m"]
            extra["manual_order"] = False
            extra["position"] = (last or 0) + 1
        serializer.save(**extra)

    def update(self, request, *args, **kwargs):
        if not kwargs.get("partial"):
            return Response({"detail": _("Use PATCH to edit a task.")}, status=status.HTTP_405_METHOD_NOT_ALLOWED)
        return super().update(request, *args, **kwargs)
