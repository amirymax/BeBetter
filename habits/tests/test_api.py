from datetime import date, timedelta

import pytest
from django.contrib.auth.models import User
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from habits.models import Habit, HabitLog

pytestmark = pytest.mark.django_db
PASSWORD = "Str0ng-pass-123"


def make_client(username="ali"):
    user = User.objects.create_user(username=username, password=PASSWORD, first_name="Ali")
    token = Token.objects.create(user=user)
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {token.key}")
    return client, user


@pytest.fixture
def api():
    return make_client()


def backdate(habit, days):
    Habit.objects.filter(pk=habit.pk).update(created_at=habit.created_at - timedelta(days=days))


# --- auth ---------------------------------------------------------------

def test_login_and_logout():
    User.objects.create_user(username="ali", password=PASSWORD)
    client = APIClient()
    res = client.post("/api/auth/login/", {"username": "ali", "password": "wrong"}, format="json")
    assert res.status_code == 400 and "detail" in res.data

    res = client.post("/api/auth/login/", {"username": "ali", "password": PASSWORD}, format="json")
    assert res.status_code == 200
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {res.data['token']}")
    assert client.get("/api/auth/me/").status_code == 200
    assert client.post("/api/auth/logout/").status_code == 204
    assert client.get("/api/auth/me/").status_code == 401


def test_requires_auth():
    assert APIClient().get("/api/habits/").status_code == 401


def test_update_me_and_password(api):
    client, user = api
    res = client.patch("/api/auth/me/", {"first_name": "Amiri", "password": "An0ther-pass-456"}, format="json")
    assert res.status_code == 200 and res.data["first_name"] == "Amiri"
    user.refresh_from_db()
    assert user.check_password("An0ther-pass-456")


def test_delete_me_needs_password(api):
    client, user = api
    assert client.delete("/api/auth/me/", {"password": "nope"}, format="json").status_code == 400
    assert client.delete("/api/auth/me/", {"password": PASSWORD}, format="json").status_code == 204
    assert not User.objects.filter(pk=user.pk).exists()


# --- habits -------------------------------------------------------------

def test_create_and_list_habits(api):
    client, _ = api
    res = client.post("/api/habits/", {"name": " Read ", "emoji": "📚", "color": "#8bc34a",
                                       "schedule_type": "daily", "weekdays": [1]}, format="json")
    assert res.status_code == 201
    assert res.data["name"] == "Read"
    assert res.data["color"] == "#8BC34A"
    assert res.data["weekdays"] == []  # ignored for daily
    assert res.data["current_streak"] == 0

    assert [h["name"] for h in client.get("/api/habits/").data] == ["Read"]


def test_weekdays_validation(api):
    client, _ = api
    res = client.post("/api/habits/", {"name": "Gym", "schedule_type": "weekdays", "weekdays": []}, format="json")
    assert res.status_code == 400 and "weekdays" in res.data
    res = client.post("/api/habits/", {"name": "Gym", "schedule_type": "weekdays", "weekdays": [7]}, format="json")
    assert res.status_code == 400
    res = client.post("/api/habits/", {"name": "Gym", "schedule_type": "weekdays", "weekdays": [4, 0, 0]}, format="json")
    assert res.status_code == 201 and res.data["weekdays"] == [0, 4]


def test_archive_filter_edit_delete(api):
    client, user = api
    habit = Habit.objects.create(user=user, name="Run")
    res = client.patch(f"/api/habits/{habit.id}/", {"archived": True}, format="json")
    assert res.status_code == 200 and res.data["archived"] is True
    assert client.get("/api/habits/").data == []
    assert len(client.get("/api/habits/?archived=true").data) == 1
    assert client.put(f"/api/habits/{habit.id}/", {"name": "x"}, format="json").status_code == 405
    assert client.delete(f"/api/habits/{habit.id}/").status_code == 204


def test_cannot_touch_other_users_habits(api):
    client, _ = api
    _, other = make_client("other")
    habit = Habit.objects.create(user=other, name="Secret")
    assert client.get(f"/api/habits/{habit.id}/").status_code == 404
    assert client.patch(f"/api/habits/{habit.id}/", {"name": "x"}, format="json").status_code == 404
    assert client.put(f"/api/habits/{habit.id}/logs/{date.today()}/", {"done": True}, format="json").status_code == 404


# --- logs, today, stats -------------------------------------------------

def test_log_toggle_updates_streak(api):
    client, user = api
    habit = Habit.objects.create(user=user, name="Read")
    backdate(habit, 5)
    today = date.today()  # settings.TIME_ZONE is UTC and no X-Timezone header here
    yesterday = today - timedelta(days=1)

    res = client.put(f"/api/habits/{habit.id}/logs/{yesterday}/", {"done": True}, format="json")
    assert res.status_code == 200 and res.data["current_streak"] == 1
    res = client.put(f"/api/habits/{habit.id}/logs/{today}/", {"done": True}, format="json")
    assert res.data == {"date": today.isoformat(), "done": True, "current_streak": 2, "best_streak": 2,
                        "goal_days": None, "goal_progress": None, "new_achievement": None}

    # idempotent
    client.put(f"/api/habits/{habit.id}/logs/{today}/", {"done": True}, format="json")
    assert HabitLog.objects.filter(habit=habit).count() == 2

    res = client.put(f"/api/habits/{habit.id}/logs/{today}/", {"done": False}, format="json")
    assert res.data["done"] is False and res.data["current_streak"] == 1


def test_log_rejects_bad_dates(api):
    client, user = api
    habit = Habit.objects.create(user=user, name="Read")
    tomorrow = date.today() + timedelta(days=1)
    before = date.today() - timedelta(days=3)
    assert client.put(f"/api/habits/{habit.id}/logs/{tomorrow}/", {"done": True}, format="json").status_code == 400
    assert client.put(f"/api/habits/{habit.id}/logs/{before}/", {"done": True}, format="json").status_code == 400
    assert client.put(f"/api/habits/{habit.id}/logs/not-a-date/", {"done": True}, format="json").status_code == 400
    assert client.put(f"/api/habits/{habit.id}/logs/{date.today()}/", {}, format="json").status_code == 400


def test_today_lists_due_habits_with_done(api):
    client, user = api
    today = date.today()
    read = Habit.objects.create(user=user, name="Read")
    Habit.objects.create(user=user, name="Not today", schedule_type="weekdays", weekdays=[(today.weekday() + 1) % 7])
    Habit.objects.create(user=user, name="Archived", archived=True)
    HabitLog.objects.create(habit=read, date=today)

    res = client.get("/api/today/")
    assert res.status_code == 200
    assert [(i["habit"]["name"], i["done"]) for i in res.data] == [("Read", True)]
    assert res.data[0]["habit"]["current_streak"] == 1

    # a day before the habit existed shows nothing
    assert client.get(f"/api/today/?date={today - timedelta(days=2)}").data == []


def test_x_timezone_header_sets_today(api):
    client, user = api
    habit = Habit.objects.create(user=user, name="Read")
    backdate(habit, 3)
    # Pacific/Kiritimati is UTC+14: its "today" is often the server's tomorrow; must be accepted.
    from django.utils import timezone
    from zoneinfo import ZoneInfo
    kiri_today = timezone.localdate(timezone=ZoneInfo("Pacific/Kiritimati"))
    res = client.put(f"/api/habits/{habit.id}/logs/{kiri_today}/", {"done": True}, format="json",
                     HTTP_X_TIMEZONE="Pacific/Kiritimati")
    assert res.status_code == 200
    # unknown timezone falls back to server tz instead of crashing
    assert client.get("/api/today/", HTTP_X_TIMEZONE="Mars/Base").status_code == 200


def test_stats(api):
    client, user = api
    habit = Habit.objects.create(user=user, name="Read")
    backdate(habit, 9)
    today = date.today()
    for n in (1, 2, 3):
        HabitLog.objects.create(habit=habit, date=today - timedelta(days=n))

    res = client.get(f"/api/habits/{habit.id}/stats/")
    assert res.status_code == 200
    assert res.data["current_streak"] == 3
    assert res.data["best_streak"] == 3
    assert res.data["completion_rate_30d"] == round(3 / 9, 4)  # 9 past days, today not done yet
    assert res.data["history"][0]["date"] == min(today - timedelta(days=9), date(2026, 11, 30)).isoformat()
    assert res.data["history"][-1]["date"] == today.isoformat()
    assert sum(r["due"] for r in res.data["history"]) == 10


def test_reorder_and_new_habits_go_last(api):
    client, user = api
    a, b, c = (Habit.objects.create(user=user, name=n) for n in "abc")
    res = client.post("/api/habits/reorder/", {"ids": [c.id, a.id]}, format="json")
    assert res.status_code == 204
    assert [h["name"] for h in client.get("/api/habits/").data] == ["c", "a", "b"]
    assert [i["habit"]["name"] for i in client.get("/api/today/").data] == ["c", "a", "b"]
    client.post("/api/habits/", {"name": "d", "schedule_type": "daily", "weekdays": []}, format="json")
    assert [h["name"] for h in client.get("/api/habits/").data][-1] == "d"


def test_reorder_ignores_other_users_habits(api):
    client, user = api
    _, other = make_client("bob")
    theirs = Habit.objects.create(user=other, name="x")
    mine = Habit.objects.create(user=user, name="m")
    assert client.post("/api/habits/reorder/", {"ids": [theirs.id, mine.id]}, format="json").status_code == 204
    theirs.refresh_from_db()
    assert theirs.position == 1  # untouched
    assert client.post("/api/habits/reorder/", {"ids": "nope"}, format="json").status_code == 400
