"""
Ranking points:
  +1 for every habit ticked, at most DAILY_CAP per day (so 50 tiny habits don't win),
  +goal_days for every badge earned on a milestone goal (7, 14, 21, 30, 60, 100, 200, 300, 365):
   a 7-day badge = 7 points, a 30-day badge = 30. Custom goals still earn badges but no points,
   otherwise goals 1, 2, 3 … N set one after another on one long streak would pay N²/2.
Periods: the last 7 days, the last 30 days, or all time, ending on the viewer's today.
"""
from collections import defaultdict
from datetime import timedelta

from django.db.models import Count, Sum

from habits.goals import SUGGESTED_GOALS
from habits.models import Achievement, HabitLog

DAILY_CAP = 10
PERIODS = {"week": 7, "month": 30, "all": None}
MILESTONES = sorted({*SUGGESTED_GOALS, 200, 300, 365})


def period_start(period: str, today):
    days = PERIODS[period]
    return None if days is None else today - timedelta(days=days - 1)


def points(user_ids, start, end) -> dict[int, int]:
    """{user_id: points} for logs/badges dated start..end (start None = all time)."""
    logs = HabitLog.objects.filter(habit__user_id__in=user_ids, date__lte=end)
    badges = Achievement.objects.filter(user_id__in=user_ids, achieved_on__lte=end, goal_days__in=MILESTONES)
    if start is not None:
        logs = logs.filter(date__gte=start)
        badges = badges.filter(achieved_on__gte=start)
    result = defaultdict(int)
    for row in logs.values("habit__user_id", "date").annotate(n=Count("id")).order_by():
        result[row["habit__user_id"]] += min(row["n"], DAILY_CAP)
    for row in badges.values("user_id").annotate(n=Sum("goal_days")).order_by():
        result[row["user_id"]] += row["n"]
    return result


def ranked(scores: dict[int, int]) -> list[tuple[int, int, int]]:
    """[(rank, user_id, points)] best first; equal points share a rank (1, 2, 2, 4)."""
    rows = sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))
    out, rank, prev = [], 0, None
    for i, (uid, pts) in enumerate(rows, start=1):
        if pts != prev:
            rank, prev = i, pts
        out.append((rank, uid, pts))
    return out
