"""Habit goals ("keep it N days in a row") and the badges for reaching them."""
from .models import Achievement

SUGGESTED_GOALS = [7, 14, 21, 30, 60, 100]
MAX_GOAL = 365
TIERS = [(100, "diamond"), (30, "gold"), (14, "silver"), (1, "bronze")]


def tier(days: int) -> str:
    return next(name for limit, name in TIERS if days >= limit)


def next_goal(days: int | None) -> int | None:
    """The goal to suggest after `days` is reached."""
    if not days:
        return SUGGESTED_GOALS[0]
    for g in SUGGESTED_GOALS:
        if g > days:
            return g
    nxt = (days // 100 + 1) * 100
    return min(nxt, MAX_GOAL) if days < MAX_GOAL else None


def sync(habit, current_streak: int, today) -> Achievement | None:
    """
    Awards the badge when the current streak reaches the habit's goal, then moves the goal on to
    the next one (7 → 14 → 21 → 30 → 60 → 100 → 200 …); the streak keeps counting toward it.
    Returns the badge if new. Unticking on the same day takes back badges earned today and puts
    the goal back.
    """
    taken = Achievement.objects.filter(habit=habit, achieved_on=today, goal_days__gt=current_streak)
    back = min((a.goal_days for a in taken), default=None)
    if back is not None:
        taken.delete()
        habit.goal_days = back
        habit.save(update_fields=["goal_days"])
    goal = habit.goal_days
    if not goal or current_streak < goal:
        return None
    badge, created = Achievement.objects.get_or_create(
        habit=habit, goal_days=goal,
        defaults={"user_id": habit.user_id, "habit_name": habit.name, "habit_emoji": habit.emoji,
                  "achieved_on": today},
    )
    nxt = next_goal(max(goal, current_streak))
    if nxt:
        habit.goal_days = nxt
        habit.save(update_fields=["goal_days"])
    return badge if created else None


def badge_json(a: Achievement) -> dict:
    return {
        "id": a.id, "habit_id": a.habit_id, "habit_name": a.habit_name, "emoji": a.habit_emoji,
        "goal_days": a.goal_days, "tier": tier(a.goal_days), "achieved_on": a.achieved_on.isoformat(),
        "next_goal": next_goal(a.goal_days),
    }
