import pytest
from django.contrib.auth.models import User
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from games.models import GameRecord

pytestmark = pytest.mark.django_db


@pytest.fixture
def client():
    user = User.objects.create_user("ann", password="x")
    c = APIClient()
    c.credentials(HTTP_AUTHORIZATION=f"Bearer {Token.objects.create(user=user).key}")
    c.user = user
    return c


def test_list_before_playing(client):
    res = client.get("/api/games/").data
    assert [(g["game"], g["level"]) for g in res] == [
        ("memory", None), ("numbers", None), ("colors", None), ("sudoku", "easy"), ("sudoku", "medium"), ("sudoku", "hard"),
        ("jigsaw", None)]
    assert res[0] == {"game": "memory", "level": None, "lower_is_better": True, "best": None, "today_best": None,
                      "last": None, "plays": 0}
    assert res[2]["lower_is_better"] is False


def test_lower_is_better_for_timed_games(client):
    r = client.post("/api/games/numbers/", {"score": 20000}, format="json").data
    assert r["new_best"] and r["best"] == 20000 and r["plays"] == 1
    r = client.post("/api/games/numbers/", {"score": 25000}, format="json").data
    assert not r["new_best"] and not r["new_today_best"] and r["best"] == 20000 and r["last"] == 25000
    r = client.post("/api/games/numbers/", {"score": 15000}, format="json").data
    assert r["new_best"] and r["best"] == 15000 and r["today_best"] == 15000 and r["plays"] == 3


def test_higher_is_better_and_new_day(client):
    client.post("/api/games/colors/", {"score": 30}, format="json")
    r = client.post("/api/games/colors/", {"score": 20}, format="json").data
    assert r["best"] == 30 and not r["new_best"]
    GameRecord.objects.update(today_date="2000-01-01")
    assert client.get("/api/games/").data[2]["today_best"] is None
    r = client.post("/api/games/colors/", {"score": 10}, format="json").data
    assert r["new_today_best"] and r["today_best"] == 10 and r["best"] == 30


@pytest.mark.parametrize("score", [None, "12", 1.5, True, -1, 501])
def test_rejects_bad_scores(client, score):
    assert client.post("/api/games/colors/", {"score": score}, format="json").status_code == 400


def test_unknown_game_and_auth(client):
    assert client.post("/api/games/chess/", {"score": 1}, format="json").status_code == 404
    assert APIClient().get("/api/games/").status_code == 401
    assert client.post("/api/games/memory/", {"score": 100}, format="json").status_code == 400  # faster than possible


def test_finishing_a_game_ticks_linked_habits(client):
    from django.utils import timezone

    from habits.models import Achievement, Habit, HabitLog

    today = timezone.localdate()
    linked = Habit.objects.create(user=client.user, name="Solve Sudoku", game="sudoku", goal_days=1)
    other_day = Habit.objects.create(user=client.user, name="Weekly", game="sudoku", schedule_type="weekdays",
                                     weekdays=[(today.weekday() + 1) % 7])
    archived = Habit.objects.create(user=client.user, name="Old", game="sudoku", archived=True)
    unlinked = Habit.objects.create(user=client.user, name="Run")
    Habit.objects.create(user=User.objects.create_user("bob", password="x"), name="Bob's", game="sudoku")

    r = client.post("/api/games/sudoku/", {"score": 300000}, format="json").data
    assert [c["habit"]["name"] for c in r["completed_habits"]] == ["Solve Sudoku"]
    c = r["completed_habits"][0]
    assert c["habit"]["current_streak"] == 1 and c["habit"]["game"] == "sudoku"
    assert c["new_achievement"]["goal_days"] == 1
    assert HabitLog.objects.filter(habit=linked, date=today).exists()
    assert not HabitLog.objects.filter(habit__in=[other_day, archived, unlinked]).exists()
    assert HabitLog.objects.count() == 1 and Achievement.objects.count() == 1

    # already done today: nothing more to celebrate
    assert client.post("/api/games/sudoku/", {"score": 200000}, format="json").data["completed_habits"] == []
    # other games don't tick it
    assert client.post("/api/games/colors/", {"score": 10}, format="json").data["completed_habits"] == []


def test_habit_game_field_via_api(client):
    r = client.post("/api/habits/", {"name": "Solve Sudoku", "game": "sudoku"}, format="json")
    assert r.status_code == 201 and r.data["game"] == "sudoku"
    assert client.post("/api/habits/", {"name": "x", "game": "chess"}, format="json").status_code == 400
    r = client.patch(f"/api/habits/{r.data['id']}/", {"game": None}, format="json")
    assert r.data["game"] is None
    assert client.post("/api/habits/", {"name": "Plain"}, format="json").data["game"] is None


def test_sudoku_bests_are_per_level(client):
    r = client.post("/api/games/sudoku/", {"score": 300000, "level": "easy"}, format="json").data
    assert r["level"] == "easy" and r["new_best"]
    r = client.post("/api/games/sudoku/", {"score": 900000, "level": "hard"}, format="json").data
    assert r["level"] == "hard" and r["new_best"] and r["best"] == 900000
    r = client.post("/api/games/sudoku/", {"score": 600000}, format="json").data  # old clients: medium
    assert r["level"] == "medium"
    res = {g["level"]: g["best"] for g in client.get("/api/games/").data if g["game"] == "sudoku"}
    assert res == {"easy": 300000, "medium": 600000, "hard": 900000}
    assert client.post("/api/games/sudoku/", {"score": 60000, "level": "expert"}, format="json").status_code == 400
    assert client.post("/api/games/colors/", {"score": 5, "level": "easy"}, format="json").status_code == 400


def test_jigsaw_levels_unlock_one_by_one(client):
    res = client.get("/api/games/jigsaw/levels/").data
    assert res["total"] == 50 and res["solved"] == 0
    first, second = res["levels"][0], res["levels"][1]
    assert first["unlocked"] and not second["unlocked"]
    assert first["grid"] == 3 and res["levels"][-1]["grid"] == 8
    assert [lv["grid"] for lv in res["levels"]] == sorted(lv["grid"] for lv in res["levels"])  # never fewer pieces later
    assert first["image"] == "/static/jigsaw/01.jpg" and first["thumb"] == "/static/jigsaw/thumbs/01.jpg"
    assert first["author"]

    assert client.post("/api/games/jigsaw/", {"score": 30000, "level": 2}, format="json").status_code == 400  # locked
    assert client.post("/api/games/jigsaw/", {"score": 30000}, format="json").status_code == 400  # no level
    assert client.post("/api/games/jigsaw/", {"score": 30000, "level": 51}, format="json").status_code == 400
    r = client.post("/api/games/jigsaw/", {"score": 30000, "level": 1}, format="json").data
    assert r["level"] == "1" and r["new_best"]
    assert client.post("/api/games/jigsaw/", {"score": 60000, "level": "2"}, format="json").status_code == 200

    res = client.get("/api/games/jigsaw/levels/").data
    assert res["solved"] == 2 and res["levels"][2]["unlocked"] and not res["levels"][3]["unlocked"]
    assert res["levels"][0]["best"] == 30000
    summary = [g for g in client.get("/api/games/").data if g["game"] == "jigsaw"]
    assert len(summary) == 1 and summary[0]["plays"] == 2


def test_every_jigsaw_photo_exists():
    from pathlib import Path

    from games import jigsaw

    root = Path(jigsaw.__file__).parent / "static" / "jigsaw"
    for p in jigsaw.photos():
        assert (root / p["file"]).is_file() and (root / "thumbs" / p["file"]).is_file()
        assert p["author"] and p["source"].startswith("https://unsplash.com/")
