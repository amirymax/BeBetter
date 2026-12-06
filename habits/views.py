from datetime import date

from django.shortcuts import get_object_or_404
from rest_framework import status, viewsets
from rest_framework.decorators import action, api_view
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from . import goals, streaks
from .models import Achievement, Habit, HabitLog
from .serializers import HabitSerializer, LogSerializer
from .timezones import local_date, user_today, user_tz
from django.utils.translation import gettext as _


def _parse_date(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError):
        raise ValidationError({"date": [_("Use the format YYYY-MM-DD.")]})


def _done_dates(habit) -> set:
    # Uses prefetched logs when available.
    return {log.date for log in habit.logs.all()}


def _streak_map(habits, request):
    today, tz = user_today(request), user_tz(request)
    result = {}
    for habit in habits:
        done, start = _done_dates(habit), local_date(habit.created_at, tz)
        result[habit.id] = (
            streaks.current_streak(habit, done, today, start),
            streaks.best_streak(habit, done, today, start),
        )
    return result


class HabitViewSet(viewsets.ModelViewSet):
    serializer_class = HabitSerializer
    http_method_names = ["get", "post", "patch", "delete", "put"]

    def get_queryset(self):
        return Habit.objects.filter(user=self.request.user).prefetch_related("logs", "achievements")

    def get_serializer_context(self):
        context = super().get_serializer_context()
        context["streaks"] = getattr(self, "_streaks", {})
        return context

    def list(self, request, *args, **kwargs):
        archived = request.query_params.get("archived", "false").lower() in ("1", "true")
        habits = list(self.get_queryset().filter(archived=archived))
        self._streaks = _streak_map(habits, request)
        return Response(self.get_serializer(habits, many=True).data)

    def retrieve(self, request, *args, **kwargs):
        habit = self.get_object()
        self._streaks = _streak_map([habit], request)
        return Response(self.get_serializer(habit).data)

    def update(self, request, *args, **kwargs):
        if not kwargs.get("partial"):
            return Response({"detail": _("Use PATCH to edit a habit.")}, status=status.HTTP_405_METHOD_NOT_ALLOWED)
        response = super().update(request, *args, **kwargs)
        habit = self.get_object()
        self._streaks = _streak_map([habit], request)
        if "goal_days" in request.data:  # a goal at or below the current streak is reached right away
            goals.sync(habit, self._streaks[habit.id][0], user_today(request))
            habit = self.get_queryset().get(pk=habit.pk)
        response.data = self.get_serializer(habit).data
        return response

    def perform_create(self, serializer):
        serializer.save(user=self.request.user)

    @action(detail=True, methods=["put"], url_path=r"logs/(?P<day>[^/]+)")
    def log(self, request, pk=None, day=None):
        habit = self.get_object()
        day = _parse_date(day)
        today, tz = user_today(request), user_tz(request)
        if day > today:
            raise ValidationError({"date": [_("Can't log a future day.")]})
        if day < local_date(habit.created_at, tz):
            raise ValidationError({"date": [_("Can't log a day before the habit was created.")]})

        body = LogSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        done = body.validated_data["done"]
        if done:
            HabitLog.objects.get_or_create(habit=habit, date=day)
        else:
            HabitLog.objects.filter(habit=habit, date=day).delete()

        habit = self.get_queryset().get(pk=habit.pk)  # refresh prefetched logs
        current, best = _streak_map([habit], request)[habit.id]
        new_badge = goals.sync(habit, current, today)
        return Response({
            "date": day.isoformat(), "done": done, "current_streak": current, "best_streak": best,
            "goal_days": habit.goal_days,
            "goal_progress": min(current, habit.goal_days) if habit.goal_days else None,
            "new_achievement": goals.badge_json(new_badge) if new_badge else None,  # show a celebration
        })

    @action(detail=False, methods=["post"])
    def reorder(self, request):
        """Body {ids: [...]}: the user's habits in their new order (others keep theirs, after these)."""
        ids = request.data.get("ids")
        if not isinstance(ids, list) or not ids or any(not isinstance(i, int) or isinstance(i, bool) for i in ids):
            raise ValidationError({"ids": [_("Send a list of habit ids.")]})
        mine = {h.id: h for h in Habit.objects.filter(user=request.user)}
        ordered = [mine[i] for i in dict.fromkeys(ids) if i in mine]
        rest = [h for h in sorted(mine.values(), key=lambda h: (h.position, h.created_at, h.id)) if h not in ordered]
        for n, habit in enumerate(ordered + rest, start=1):
            habit.position = n
        Habit.objects.bulk_update(ordered + rest, ["position"])
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=True, methods=["get"])
    def stats(self, request, pk=None):
        habit = self.get_object()
        today, tz = user_today(request), user_tz(request)
        done, start = _done_dates(habit), local_date(habit.created_at, tz)
        return Response({
            "current_streak": streaks.current_streak(habit, done, today, start),
            "best_streak": streaks.best_streak(habit, done, today, start),
            "completion_rate_30d": streaks.completion_rate(habit, done, today, start),
            "history": streaks.history(habit, done, today, start),
        })


@api_view(["GET"])
def today_view(request):
    """Habits scheduled on ?date= (default: user's today), with done status."""
    today = user_today(request)
    day = _parse_date(request.query_params["date"]) if "date" in request.query_params else today
    tz = user_tz(request)

    habits = [
        h for h in Habit.objects.filter(user=request.user, archived=False).prefetch_related("logs", "achievements")
        if h.is_due(day) and local_date(h.created_at, tz) <= day
    ]
    streak_map = _streak_map(habits, request)
    context = {"request": request, "streaks": streak_map}
    return Response([
        {"habit": HabitSerializer(h, context=context).data, "done": day in _done_dates(h)}
        for h in habits
    ])


@api_view(["GET"])
def achievements_view(request):
    """All badges the user earned, newest first."""
    return Response([goals.badge_json(a) for a in Achievement.objects.filter(user=request.user)])
