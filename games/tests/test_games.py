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
    assert [g["game"] for g in res] == ["memory", "numbers", "colors"]
    assert res[0] == {"game": "memory", "lower_is_better": True, "best": None, "today_best": None, "last": None, "plays": 0}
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
