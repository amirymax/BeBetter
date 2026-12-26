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


# --- checked results and game boards ---

from datetime import timedelta  # noqa: E402

from django.utils import timezone  # noqa: E402

from games.models import GameSession  # noqa: E402
from ranking.models import RankingProfile  # noqa: E402


def _start(c, game, level=None, ago_ms=0):
    r = c.post(f"/api/games/{game}/start/", {"level": level} if level else {}, format="json")
    assert r.status_code == 201
    GameSession.objects.filter(pk=r.data["session"]).update(started_at=timezone.now() - timedelta(milliseconds=ago_ms))
    return r.data["session"]


def _user(name, visible=True):
    u = User.objects.create_user(name, password="x", first_name=name.title())
    RankingProfile.objects.create(user=u, visible=visible)
    c = APIClient()
    c.credentials(HTTP_AUTHORIZATION=f"Bearer {Token.objects.create(user=u).key}")
    return c


def test_without_session_result_is_personal_only(client):
    r = client.post("/api/games/memory/", {"score": 20000}, format="json").data
    assert r["best"] == 20000 and r["ranked"] is None and not r["new_ranked_best"]


def test_honest_timed_result_is_ranked_as_is(client):
    sid = _start(client, "memory", ago_ms=21000)
    r = client.post("/api/games/memory/", {"score": 20000, "session": sid}, format="json").data
    assert r["ranked"] == 20000 and r["new_ranked_best"]
    # the session is used up
    assert client.post("/api/games/memory/", {"score": 19000, "session": sid}, format="json").data["ranked"] is None


def test_faked_fast_time_is_ranked_with_real_elapsed_time(client):
    sid = _start(client, "numbers", ago_ms=60000)
    r = client.post("/api/games/numbers/", {"score": 5000, "session": sid}, format="json").data
    assert r["best"] == 5000  # personal record keeps what the app said
    assert 56000 <= r["ranked"] <= 58000  # the board gets the real time, minus the allowance


def test_colors_round_must_last(client):
    sid = _start(client, "colors", ago_ms=10000)
    assert client.post("/api/games/colors/", {"score": 80, "session": sid}, format="json").data["ranked"] is None
    sid = _start(client, "colors", ago_ms=45500)
    assert client.post("/api/games/colors/", {"score": 80, "session": sid}, format="json").data["ranked"] == 80


def test_session_must_match_game_level_and_user(client):
    sid = _start(client, "sudoku", "easy", ago_ms=300000)
    assert client.post("/api/games/sudoku/", {"score": 290000, "level": "hard", "session": sid}, format="json").data["ranked"] is None
    other = _user("bob")
    assert other.post("/api/games/sudoku/", {"score": 290000, "level": "easy", "session": sid}, format="json").data["ranked"] is None
    assert client.post("/api/games/sudoku/", {"score": 290000, "level": "easy", "session": "nope"}, format="json").data["ranked"] is None
    r = client.post("/api/games/sudoku/", {"score": 290000, "level": "easy", "session": sid}, format="json").data
    assert r["ranked"] == 290000


def test_old_sessions_expire_and_are_capped(client):
    sid = _start(client, "memory", ago_ms=26 * 3600 * 1000)
    assert client.post("/api/games/memory/", {"score": 20000, "session": sid}, format="json").data["ranked"] is None
    for _ in range(25):
        _start(client, "memory")
    assert GameSession.objects.filter(user=client.user).count() == 20


def test_jigsaw_start_needs_unlocked_level(client):
    assert client.post("/api/games/jigsaw/start/", {"level": 2}, format="json").status_code == 400
    assert client.post("/api/games/jigsaw/start/", {"level": 1}, format="json").status_code == 201


def test_game_board(client):
    RankingProfile.objects.create(user=client.user, visible=False)
    bob, cat, dan = _user("bob"), _user("cat"), _user("dan", visible=False)
    for c, ms in [(client, 30000), (bob, 20000), (cat, 20000), (dan, 10000)]:
        sid = _start(c, "memory", ago_ms=ms)
        c.post("/api/games/memory/", {"score": ms, "session": sid}, format="json")
    _user("eve").post("/api/games/memory/", {"score": 5000}, format="json")  # unchecked: not on the board

    res = client.get("/api/games/ranking/?game=memory").data
    assert [(r["rank"], r["username"], r["score"]) for r in res["top"]] == [(1, "bob", 20000), (1, "cat", 20000)]
    assert res["me"] == {"rank": None, "score": 30000, "levels": None, "visible": False}
    assert res["participants"] == 2 and res["lower_is_better"]

    client.patch("/api/ranking/", {"visible": True}, format="json")
    res = client.get("/api/games/ranking/?game=memory").data
    assert [r["rank"] for r in res["top"]] == [1, 1, 3] and res["top"][2]["is_me"] and res["me"]["rank"] == 3


def test_colors_board_higher_wins_and_sudoku_levels(client):
    bob, cat = _user("bob"), _user("cat")
    for c, pts in [(bob, 40), (cat, 60)]:
        sid = _start(c, "colors", ago_ms=46000)
        c.post("/api/games/colors/", {"score": pts, "session": sid}, format="json")
    assert [r["username"] for r in client.get("/api/games/ranking/?game=colors").data["top"]] == ["cat", "bob"]

    sid = _start(bob, "sudoku", "hard", ago_ms=100000)
    bob.post("/api/games/sudoku/", {"score": 99000, "level": "hard", "session": sid}, format="json")
    assert client.get("/api/games/ranking/?game=sudoku&level=hard").data["top"][0]["username"] == "bob"
    assert client.get("/api/games/ranking/?game=sudoku").data["top"] == []  # medium
    assert client.get("/api/games/ranking/?game=sudoku&level=x").status_code == 400
    assert client.get("/api/games/ranking/?game=chess").status_code == 400


def test_jigsaw_board_more_levels_then_less_time(client):
    bob, cat = _user("bob"), _user("cat")
    for c, times in [(bob, [10000, 10000]), (cat, [5000])]:
        for lv, ms in enumerate(times, start=1):
            sid = _start(c, "jigsaw", lv, ago_ms=ms)
            c.post("/api/games/jigsaw/", {"score": ms, "level": lv, "session": sid}, format="json")
    top = client.get("/api/games/ranking/?game=jigsaw").data["top"]
    assert [(r["username"], r["levels"], r["score"]) for r in top] == [("bob", 2, 20000), ("cat", 1, 5000)]


@pytest.mark.parametrize("game,level", [("jigsaw", "1"), ("sudoku", "medium")])
def test_resumed_puzzle_board_uses_only_play_time(client, game, level):
    sid = _start(client, game, level, ago_ms=36 * 3600_000)
    for _ in range(21):
        _start(client, "numbers")
    result = {"score": 600_000, "session": sid, "level": level}
    assert client.post(f"/api/games/{game}/", result, format="json").data["ranked"] == 600_000
    assert client.get(f"/api/games/ranking/?game={game}").data["me"]["score"] == 600_000
    assert client.post(f"/api/games/{game}/", result, format="json").data["ranked"] is None
    for age in (1000, 31 * 86400_000):
        result["session"] = _start(client, game, level, ago_ms=age)
        assert client.post(f"/api/games/{game}/", result, format="json").data["ranked"] is None
