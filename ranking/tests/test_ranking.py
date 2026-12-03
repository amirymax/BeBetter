from datetime import timedelta

import pytest
from django.contrib.auth.models import User
from django.utils import timezone
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from habits.models import Achievement, Habit, HabitLog
from ranking.models import RankingProfile

pytestmark = pytest.mark.django_db


def person(name, visible=True, ticks=0, days_ago=0, habits=1):
    user = User.objects.create_user(name.lower(), password="x", first_name=name)
    RankingProfile.objects.create(user=user, visible=visible)
    today = timezone.localdate()
    hs = [Habit.objects.create(user=user, name=f"h{i}") for i in range(habits)]
    for d in range(ticks):
        for h in hs:
            HabitLog.objects.create(habit=h, date=today - timedelta(days=days_ago + d))
    return user


def client_for(user):
    c = APIClient()
    c.credentials(HTTP_AUTHORIZATION=f"Bearer {Token.objects.create(user=user).key}")
    return c


def test_ranking_opt_in_order_ties_and_privacy():
    ann = person("Ann", ticks=5)
    person("Bob", ticks=3)
    person("Cid", ticks=3)
    person("Hidden", visible=False, ticks=9)
    person("Zero", ticks=0)
    res = client_for(ann).get("/api/ranking/?period=week").data
    assert [(r["rank"], r["name"], r["points"]) for r in res["top"]] == [(1, "Ann", 5), (2, "Bob", 3), (2, "Cid", 3)]
    assert res["top"][0]["is_me"] is True and res["participants"] == 3
    assert res["me"] == {"rank": 1, "points": 5, "visible": True}
    assert res["top"][0]["username"] == "ann"
    assert set(res["top"][0]) == {"rank", "name", "username", "points", "is_me"}  # nothing about habits


def test_hidden_user_sees_own_points_and_can_opt_in():
    person("Ann", ticks=2)
    me = User.objects.create_user("me", password="x", first_name="Me")
    HabitLog.objects.create(habit=Habit.objects.create(user=me, name="x"), date=timezone.localdate())
    c = client_for(me)
    res = c.get("/api/ranking/").data
    assert res["me"] == {"rank": None, "points": 1, "visible": False} and res["participants"] == 1
    res = c.patch("/api/ranking/", {"visible": True}, format="json").data
    assert res["me"]["visible"] is True and res["me"]["rank"] == 2
    assert c.patch("/api/ranking/", {"visible": "maybe"}, format="json").status_code == 400


def test_periods_daily_cap_and_badge_bonus():
    many = person("Many", ticks=1, habits=15)  # 15 ticks in one day -> capped at 10
    old = person("Old", ticks=3, days_ago=10)  # outside the week, inside the month
    h = old.habits.first()
    Achievement.objects.create(user=old, habit=h, habit_name="h", habit_emoji="x", goal_days=7,
                               achieved_on=timezone.localdate())
    Achievement.objects.create(user=old, habit=h, habit_name="h", habit_emoji="x", goal_days=3,
                               achieved_on=timezone.localdate())  # custom goal: no points
    c = client_for(many)
    week = {r["name"]: r["points"] for r in c.get("/api/ranking/?period=week").data["top"]}
    month = {r["name"]: r["points"] for r in c.get("/api/ranking/?period=month").data["top"]}
    assert week == {"Many": 10, "Old": 7}
    assert month == {"Many": 10, "Old": 10}
    assert c.get("/api/ranking/?period=bogus").data["period"] == "week"
