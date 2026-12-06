from datetime import date, timedelta

from habits import streaks
from habits.models import Habit

TODAY = date(2026, 11, 29)  # Sunday
START = TODAY - timedelta(days=60)


def daily():
    return Habit(schedule_type=Habit.SCHEDULE_DAILY, weekdays=[])


def days_ago(*ns):
    return {TODAY - timedelta(days=n) for n in ns}


def test_current_streak_counts_back_from_today():
    assert streaks.current_streak(daily(), days_ago(0, 1, 2), TODAY, START) == 3


def test_today_not_done_does_not_break_streak():
    assert streaks.current_streak(daily(), days_ago(1, 2), TODAY, START) == 2


def test_missed_day_breaks_streak():
    assert streaks.current_streak(daily(), days_ago(0, 2, 3), TODAY, START) == 1


def test_weekday_habit_skips_unscheduled_days():
    habit = Habit(schedule_type=Habit.SCHEDULE_WEEKDAYS, weekdays=[0, 2, 4])  # Mon, Wed, Fri
    # Today is Sunday. Fri=2, Wed=4, Mon=6 days ago.
    assert streaks.current_streak(habit, days_ago(2, 4, 6), TODAY, START) == 3
    assert streaks.current_streak(habit, days_ago(2, 6), TODAY, START) == 1


def test_streak_does_not_go_before_start():
    assert streaks.current_streak(daily(), days_ago(0, 1, 2, 3), TODAY, TODAY - timedelta(days=1)) == 2


def test_best_streak():
    done = days_ago(0, 1) | days_ago(5, 6, 7, 8)
    assert streaks.best_streak(daily(), done, TODAY, START) == 4


def test_completion_rate_ignores_today_until_done():
    start = TODAY - timedelta(days=3)
    assert streaks.completion_rate(daily(), days_ago(1, 2), TODAY, start) == round(2 / 3, 4)
    assert streaks.completion_rate(daily(), days_ago(0, 1, 2), TODAY, start) == 0.75


def test_completion_rate_no_due_days():
    assert streaks.completion_rate(daily(), set(), TODAY, TODAY) == 0.0


def test_history_range_and_flags():
    habit = Habit(schedule_type=Habit.SCHEDULE_WEEKDAYS, weekdays=[6])
    rows = streaks.history(habit, days_ago(0, 7), TODAY, TODAY - timedelta(days=6), first=TODAY - timedelta(days=182))
    assert len(rows) == 183
    assert rows[-1] == {"date": "2026-11-29", "done": True, "due": True}
    assert rows[-8] == {"date": "2026-11-22", "done": True, "due": False}  # Sunday, but before start
    assert rows[-2]["due"] is False  # Saturday, not scheduled


def test_history_starts_at_launch():
    today = streaks.LAUNCH_DATE + timedelta(days=20)
    rows = streaks.history(daily(), set(), today, today - timedelta(days=3))
    assert rows[0]["date"] == streaks.LAUNCH_DATE.isoformat()
    assert len(rows) == 21
    # a habit older than the launch shows from its own start
    rows = streaks.history(daily(), set(), today, streaks.LAUNCH_DATE - timedelta(days=5))
    assert len(rows) == 26
