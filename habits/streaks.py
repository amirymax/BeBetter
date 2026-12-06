"""Streak and stats calculations. Pure functions, no DB access."""
from datetime import date, timedelta


def _days(start: date, end: date):
    day = start
    while day <= end:
        yield day
        day += timedelta(days=1)


def current_streak(habit, done_dates: set, today: date, start: date) -> int:
    """
    Consecutive scheduled days done, counting back from today.
    Days the habit isn't scheduled are skipped. Today not done yet doesn't break the streak
    (the day isn't over), it just isn't counted.
    """
    streak = 0
    day = today
    while day >= start:
        if habit.is_due(day):
            if day in done_dates:
                streak += 1
            elif day != today:
                break
        day -= timedelta(days=1)
    return streak


def best_streak(habit, done_dates: set, today: date, start: date) -> int:
    best = run = 0
    for day in _days(start, today):
        if not habit.is_due(day):
            continue
        if day in done_dates:
            run += 1
            best = max(best, run)
        elif day != today:
            run = 0
    return best


def completion_rate(habit, done_dates: set, today: date, start: date, window_days: int = 30) -> float:
    """Share of scheduled days done in the last `window_days` days (today counts only if done)."""
    window_start = max(start, today - timedelta(days=window_days - 1))
    due = done = 0
    for day in _days(window_start, today):
        if not habit.is_due(day):
            continue
        is_done = day in done_dates
        if day == today and not is_done:
            continue
        due += 1
        done += is_done
    return round(done / due, 4) if due else 0.0


# The day BeBetter (the habit tracker) went live: the heatmap starts here.
LAUNCH_DATE = date(2026, 11, 30)


def history(habit, done_dates: set, today: date, start: date, first: date | None = None):
    """
    Per-day list for the heatmap, oldest first: from the launch day (or the habit's start, if
    earlier) to today. Days before `start` are not due.
    """
    first = min(first or LAUNCH_DATE, start, today)
    return [
        {"date": day.isoformat(), "done": day in done_dates, "due": day >= start and habit.is_due(day)}
        for day in _days(first, today)
    ]
