from django.db import transaction
from rest_framework.decorators import api_view
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.response import Response

from habits import goals
from habits.models import Habit, HabitLog
from habits.serializers import HabitSerializer
from habits.timezones import local_date, user_today, user_tz
from habits.views import _streak_map

from .models import GAMES, LEVELS, GameRecord


def _better(game, a, b) -> bool:
    """True when score a beats score b."""
    lower, _, _ = GAMES[game]
    return a < b if lower else a > b


def _json(game, rec, today, level=""):
    lower = GAMES[game][0]
    base = {"game": game, "level": level or None, "lower_is_better": lower}
    if rec is None:
        return {**base, "best": None, "today_best": None, "last": None, "plays": 0}
    return {
        **base,
        "best": rec.best,
        "today_best": rec.today_best if rec.today_date == today else None,
        "last": rec.last,
        "plays": rec.plays,
    }


@api_view(["GET"])
def games(request):
    """
    GET → [{game, level, lower_is_better, best, today_best, last, plays}]: one entry per game,
    or per level for games with levels (sudoku: easy, medium, hard). Nulls before the first play.
    """
    today = user_today(request)
    recs = {(r.game, r.level): r for r in GameRecord.objects.filter(user=request.user)}
    return Response([_json(g, recs.get((g, lv)), today, lv) for g in GAMES for lv in LEVELS.get(g, [""])])


@api_view(["POST"])
def play(request, game):
    """POST {score, level?} (level required-ish for sudoku: easy|medium|hard, default medium) → the game's record, new_best / new_today_best flags and completed_habits (habits linked to the game, ticked now)."""
    if game not in GAMES:
        raise NotFound()
    _, lo, hi = GAMES[game]
    score = request.data.get("score")
    if isinstance(score, bool) or not isinstance(score, int) or not lo <= score <= hi:
        raise ValidationError({"score": [f"Must be a whole number from {lo} to {hi}."]})

    levels = LEVELS.get(game)
    level = request.data.get("level") or ""
    if levels:
        level = level or "medium"  # clients from before levels existed played medium
        if level not in levels:
            raise ValidationError({"level": [f"Must be one of: {', '.join(levels)}."]})
    elif level:
        raise ValidationError({"level": ["This game has no levels."]})

    today = user_today(request)
    with transaction.atomic():
        rec, created = GameRecord.objects.select_for_update().get_or_create(
            user=request.user, game=game, level=level,
            defaults={"best": score, "today_best": score, "today_date": today, "last": score})
        data = _save(game, rec, created, score, today, level)
        data["completed_habits"] = _tick_linked_habits(request, game, today)
    return Response(data)


def _tick_linked_habits(request, game, today):
    """
    Finishing a round ticks today the user's active habits linked to this game
    (only where due today and not done yet). Returns what was ticked, for the app to celebrate.
    """
    tz = user_tz(request)
    done = []
    for habit in Habit.objects.filter(user=request.user, game=game, archived=False):
        if not habit.is_due(today) or local_date(habit.created_at, tz) > today:
            continue
        _, created = HabitLog.objects.get_or_create(habit=habit, date=today)
        if not created:
            continue
        habit = Habit.objects.prefetch_related("logs", "achievements").get(pk=habit.pk)
        streaks = _streak_map([habit], request)
        new_badge = goals.sync(habit, streaks[habit.id][0], today)
        habit = Habit.objects.prefetch_related("logs", "achievements").get(pk=habit.pk)
        done.append({
            "habit": HabitSerializer(habit, context={"request": request, "streaks": streaks}).data,
            "new_achievement": goals.badge_json(new_badge) if new_badge else None,
        })
    return done


def _save(game, rec, created, score, today, level=""):
    if created:
        new_best = new_today = True
    else:
        new_best = _better(game, score, rec.best)
        new_today = rec.today_date != today or _better(game, score, rec.today_best)
        if new_best:
            rec.best = score
        if new_today:
            rec.today_best, rec.today_date = score, today
        rec.last = score
    rec.plays += 1
    rec.save()
    return {**_json(game, rec, today, level), "new_best": new_best, "new_today_best": new_today}
