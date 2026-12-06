"""Goals now move on by themselves once reached: advance the ones already reached."""
from django.db import migrations

SUGGESTED_GOALS = [7, 14, 21, 30, 60, 100]
MAX_GOAL = 365


def next_goal(days):
    for g in SUGGESTED_GOALS:
        if g > days:
            return g
    return min((days // 100 + 1) * 100, MAX_GOAL) if days < MAX_GOAL else None


def advance(apps, schema_editor):
    Habit = apps.get_model("habits", "Habit")
    Achievement = apps.get_model("habits", "Achievement")
    for habit in Habit.objects.exclude(goal_days=None):
        if Achievement.objects.filter(habit=habit, goal_days=habit.goal_days).exists():
            nxt = next_goal(habit.goal_days)
            if nxt:
                habit.goal_days = nxt
                habit.save(update_fields=["goal_days"])


class Migration(migrations.Migration):
    dependencies = [("habits", "0005_habit_position")]
    operations = [migrations.RunPython(advance, migrations.RunPython.noop)]
