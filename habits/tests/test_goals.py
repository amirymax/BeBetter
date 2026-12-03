from datetime import timedelta

import pytest
from django.utils import timezone

from habits import goals
from habits.models import Achievement, Habit
from habits.tests.test_api import backdate, make_client

pytestmark = pytest.mark.django_db


def tick(client, habit, day, done=True):
    return client.put(f"/api/habits/{habit.pk}/logs/{day.isoformat()}/", {"done": done}, format="json")


def test_next_goal_and_tier():
    assert [goals.next_goal(d) for d in (None, 7, 10, 30, 100, 150, 300, 365)] == [7, 14, 14, 60, 200, 200, 365, None]
    assert [goals.tier(d) for d in (3, 7, 14, 29, 30, 99, 100)] == [
        "bronze", "bronze", "silver", "silver", "gold", "gold", "diamond"]


def test_create_with_goal_and_validation():
    client, _ = make_client()
    res = client.post("/api/habits/", {"name": "Read", "goal_days": 7}, format="json")
    assert res.status_code == 201
    assert res.data["goal_days"] == 7 and res.data["goal_progress"] == 0 and res.data["goal_reached"] is False
    assert res.data["next_goal"] == 14 and res.data["badges"] == []
    assert client.post("/api/habits/", {"name": "X", "goal_days": 0}, format="json").status_code == 400
    assert client.post("/api/habits/", {"name": "X", "goal_days": 366}, format="json").status_code == 400
    res = client.post("/api/habits/", {"name": "No goal"}, format="json")
    assert res.data["goal_days"] is None and res.data["goal_progress"] is None and res.data["next_goal"] == 7
    pk = res.data["id"]
    assert client.patch(f"/api/habits/{pk}/", {"goal_days": 10}, format="json").data["goal_days"] == 10
    assert client.patch(f"/api/habits/{pk}/", {"goal_days": None}, format="json").data["goal_days"] is None


def test_reaching_goal_awards_badge_once_and_untick_takes_it_back():
    client, user = make_client()
    habit = Habit.objects.create(user=user, name="Run", emoji="🏃", goal_days=3)
    backdate(habit, 5)
    today = timezone.localdate()
    tick(client, habit, today - timedelta(days=2))
    res = tick(client, habit, today - timedelta(days=1))
    assert res.data["goal_progress"] == 2 and res.data["new_achievement"] is None

    res = tick(client, habit, today)
    badge = res.data["new_achievement"]
    assert badge["goal_days"] == 3 and badge["tier"] == "bronze" and badge["next_goal"] == 7
    assert res.data["goal_progress"] == 3
    assert tick(client, habit, today).data["new_achievement"] is None  # not twice

    got = client.get(f"/api/habits/{habit.pk}/").data
    assert got["goal_reached"] is True and got["badges"] == [{"goal_days": 3, "tier": "bronze"}]
    assert client.get("/api/today/").data[0]["habit"]["goal_reached"] is True

    tick(client, habit, today, done=False)  # changed their mind today
    assert not Achievement.objects.exists()


def test_badge_kept_when_streak_breaks_later_and_next_goal():
    client, user = make_client()
    habit = Habit.objects.create(user=user, name="Run", goal_days=2)
    backdate(habit, 10)
    today = timezone.localdate()
    tick(client, habit, today - timedelta(days=1))
    assert tick(client, habit, today).data["new_achievement"]["goal_days"] == 2
    Achievement.objects.update(achieved_on=today - timedelta(days=3))  # as if earned on an earlier day
    tick(client, habit, today, done=False)  # streak drops below the goal later: the badge stays
    assert Achievement.objects.count() == 1

    # Setting a goal at or below the current streak (1) is reached immediately.
    res = client.patch(f"/api/habits/{habit.pk}/", {"goal_days": 1}, format="json")
    assert res.data["goal_reached"] is True
    assert [b["goal_days"] for b in res.data["badges"]] == [1, 2]

    res = client.get("/api/achievements/")
    assert [a["goal_days"] for a in res.data] == [1, 2] and res.data[0]["habit_name"] == "Run"


def test_badges_survive_habit_deletion_and_are_private():
    client, user = make_client()
    habit = Habit.objects.create(user=user, name="Read", emoji="📖", goal_days=1)
    tick(client, habit, timezone.localdate())
    client.delete(f"/api/habits/{habit.pk}/")
    res = client.get("/api/achievements/")
    assert len(res.data) == 1 and res.data[0]["habit_id"] is None and res.data[0]["emoji"] == "📖"
    other, _ = make_client("bob")
    assert other.get("/api/achievements/").data == []
