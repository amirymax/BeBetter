import time
from datetime import timedelta
from unittest import mock

import pytest
from django.contrib.auth.models import User
from django.core.cache import cache
from django.utils import timezone
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from analytics.models import LoginEvent, PageView, UserActivity, Visitor
from habits.models import Habit, HabitLog
from tgauth import initdata
from tgauth.models import BotSubscriber, TelegramLink

pytestmark = pytest.mark.django_db
PASSWORD = "Str0ng-pass-123"
SECRET = "s"
TOKEN = "123:T"


@pytest.fixture(autouse=True)
def setup(settings):
    settings.TELEGRAM_WEBHOOK_SECRET = SECRET
    settings.TELEGRAM_BOT_TOKEN = TOKEN
    cache.clear()


def webhook(update):
    with mock.patch("tgauth.bot.send_message"):
        return APIClient().post("/api/telegram/webhook/", update, format="json", HTTP_X_TELEGRAM_BOT_API_SECRET_TOKEN=SECRET)


def test_password_login_and_activity_are_recorded():
    User.objects.create_user(username="ali", password=PASSWORD)
    res = APIClient().post("/api/auth/login/", {"username": "ali", "password": PASSWORD}, format="json")
    assert LoginEvent.objects.get().method == "password"
    c = APIClient()
    c.credentials(HTTP_AUTHORIZATION=f"Bearer {res.data['token']}")
    c.get("/api/habits/")
    c.get("/api/habits/")
    assert UserActivity.objects.filter(date=timezone.localdate()).count() == 1


def test_anyone_who_starts_the_bot_joins_the_mailing_list():
    webhook({"message": {"text": "/start", "chat": {"id": 7, "type": "private"},
                         "from": {"id": 7, "is_bot": False, "username": "visitor", "first_name": "Vi", "language_code": "ru"}}})
    s = BotSubscriber.objects.get(telegram_id=7)
    assert (s.username, s.first_name, s.source, s.started, s.can_message, s.user) == ("visitor", "Vi", "bot", True, True, None)

    # blocked / unblocked
    member = {"chat": {"id": 7, "type": "private"}, "from": {"id": 7, "is_bot": False},
              "new_chat_member": {"status": "kicked"}}
    webhook({"my_chat_member": member})
    assert BotSubscriber.objects.get(telegram_id=7).blocked
    member["new_chat_member"]["status"] = "member"
    webhook({"my_chat_member": member})
    assert not BotSubscriber.objects.get(telegram_id=7).blocked


def test_miniapp_open_records_subscriber_and_links_account():
    user = User.objects.create_user(username="ali", password=PASSWORD)
    TelegramLink.objects.create(user=user, telegram_id=111)
    data = initdata.sign({"user": {"id": 111, "first_name": "Ali", "allows_write_to_pm": True},
                          "auth_date": int(time.time())}, TOKEN)
    APIClient().post("/api/auth/telegram/miniapp/", {"init_data": data}, format="json")
    s = BotSubscriber.objects.get(telegram_id=111)
    assert s.source == "miniapp" and s.user == user and s.allows_write and s.can_message
    assert LoginEvent.objects.get().method == "miniapp"


def test_send_message_403_marks_blocked():
    BotSubscriber.objects.create(telegram_id=9, source="bot", started=True)
    from tgauth import telegram
    with mock.patch("tgauth.telegram.call", return_value={"ok": False, "error_code": 403}):
        telegram.send_message(9, "hi")
    assert BotSubscriber.objects.get(telegram_id=9).blocked


def test_panel_is_staff_only(client):
    assert client.get("/admin/panel/").status_code == 302  # to login
    assert client.get("/admin/panel/api/summary/").status_code == 302
    User.objects.create_user(username="plain", password=PASSWORD)
    client.login(username="plain", password=PASSWORD)
    assert client.get("/admin/panel/").status_code == 302
    assert client.get("/admin/panel/subscribers.csv").status_code == 302


def _fill():
    admin = User.objects.create_superuser(username="boss", password=PASSWORD, first_name="Amiri")
    new = User.objects.create_user(username="newbie", password=PASSWORD)
    TelegramLink.objects.create(user=new, telegram_id=5, telegram_username="nb")
    LoginEvent.objects.create(user=new, method=LoginEvent.SIGNUP_SITE)
    h = Habit.objects.create(user=admin, name="Read")
    HabitLog.objects.create(habit=h, date=timezone.localdate())
    UserActivity.objects.create(user=admin, date=timezone.localdate())
    BotSubscriber.objects.create(telegram_id=1, source="bot", started=True, user=admin)
    BotSubscriber.objects.create(telegram_id=2, source="miniapp", username="lurker")
    v = Visitor.objects.create(visitor_id="v-11111111", referrer="google.com", device="mobile", user=new)
    PageView.objects.create(visitor=v, path="/")
    Visitor.objects.filter(pk=v.pk).update(first_seen=new.date_joined - timedelta(minutes=5))  # came, then signed up
    Visitor.objects.create(visitor_id="v-22222222", in_telegram=True)
    return admin


def test_panel_endpoints(client):
    _fill()
    client.login(username="boss", password=PASSWORD)
    assert "Amiri" in client.get("/admin/panel/").content.decode()
    assert "BeBetter panel" in client.get("/admin/").content.decode()
    assert client.get("/admin/stats/")["Location"] == "/admin/panel/"

    s = client.get("/admin/panel/api/summary/?tz=Asia/Tashkent").json()
    assert s["timezone"] == "Asia/Tashkent"
    assert s["users"]["total"] == 2 and s["users"]["habits"] == 1 and s["bot"]["total"] == 2
    assert s["signups"]["value"] == 2 and s["visitors"]["value"] == 1 and s["bot"]["can_message"] == 1
    assert {r["label"]: r["pct"] for r in s["rings"]}["Bot → account"] == 50
    # Activity is stored by server (UTC) date; from 19:00 UTC Tashkent is already on the next day.
    stored = UserActivity.objects.get().date
    last = -1 if s["today"] == stored.isoformat() else -2
    assert s["bars"]["series"][0]["data"][last] == 1 and len(s["bars"]["keys"]) == 14

    for period in ("today", "7d", "30d", "all"):
        a = client.get(f"/admin/panel/api/analytics/?period={period}&tz=bad/zone").json()
        assert a["kpis"]["signups"]["value"] == 2 and a["kpis"]["visitors"]["value"] == 1
        assert a["kpis"]["site_conversion"] == {"value": 50, "part": 1, "whole": 2}
        assert [f["value"] for f in a["funnel"]] == [2, 2, 2, 1, 0]
        assert {c["label"]: c["accounts"] for c in a["channels"]}["Website (Telegram confirmation)"] == 1
        assert {x["label"] for x in a["sources"]} == {"google.com", "Telegram Mini App"}
        assert all(len(c["data"]) == len(a["keys"]) for c in a["charts"]["growth"])
    assert a["retention"][-1]["size"] == 2

    u = client.get("/admin/panel/api/users/?filter=no_habits").json()
    assert [x["username"] for x in u["items"]] == ["newbie"] and u["items"][0]["telegram"] == "nb"
    assert u["counts"] == {"all": 2, "active7": 1, "inactive": 1, "no_habits": 1, "no_telegram": 1, "staff": 1}
    assert client.get("/admin/panel/api/users/?q=5").json()["total"] == 1
    assert client.get("/admin/panel/api/users/?sort=active&page=9").json()["items"][0]["username"] == "boss"

    b = client.get("/admin/panel/api/subscribers/?filter=no_account").json()
    assert [x["username"] for x in b["items"]] == ["lurker"] and b["counts"]["can_message"] == 1
    csv = client.get("/admin/panel/subscribers.csv?filter=no_account").content.decode("utf-8-sig")
    assert "lurker" in csv and csv.count("\n") == 2
    assert client.get("/admin/panel/api/nope/").status_code == 404


def test_page_view_beacon():
    c = APIClient(HTTP_USER_AGENT="Mozilla/5.0 (iPhone)")
    body = {"vid": "abcdef12-3456", "path": "/login?x=1", "ref": "https://t.me/somechannel", "utm": "ad1"}
    assert c.post("/api/track/visit/", body, format="json").status_code == 204
    c.post("/api/track/visit/", body, format="json")  # double fire: counted once
    v = Visitor.objects.get()
    assert (v.landing_path, v.referrer, v.utm_source, v.device, v.user) == ("/login", "t.me", "ad1", "mobile", None)
    assert PageView.objects.count() == 1

    user = User.objects.create_user(username="ali", password=PASSWORD)
    c.credentials(HTTP_AUTHORIZATION=f"Bearer {Token.objects.create(user=user).key}")
    c.post("/api/track/visit/", {**body, "path": "/app"}, format="json")
    assert Visitor.objects.get().user == user and PageView.objects.count() == 2

    c.credentials(HTTP_AUTHORIZATION="Bearer stale")
    assert c.post("/api/track/visit/", {**body, "path": "/x"}, format="json").status_code == 204
    assert APIClient().post("/api/track/visit/", {"vid": "bad id!"}, format="json").status_code == 204
    APIClient(HTTP_USER_AGENT="Googlebot").post("/api/track/visit/", {"vid": "zzzzzzzz9"}, format="json")
    own = APIClient().post("/api/track/visit/", {"vid": "own-ref-1", "ref": "https://www.bebetter.site/x"}, format="json")
    assert own.status_code == 204 and Visitor.objects.get(visitor_id="own-ref-1").referrer == ""
    assert Visitor.objects.count() == 2


def test_subscriber_csv_export(client):
    User.objects.create_superuser(username="boss", password=PASSWORD)
    BotSubscriber.objects.create(telegram_id=1, username="a", first_name="Ая", source="bot", started=True)
    client.login(username="boss", password=PASSWORD)
    res = client.post("/admin/tgauth/botsubscriber/", {"action": "export_csv", "_selected_action": [BotSubscriber.objects.get().pk]})
    assert res["Content-Type"].startswith("text/csv")
    assert "Ая" in res.content.decode("utf-8-sig")


@pytest.mark.parametrize("unsubscribe", [False, True])
def test_delete_account_optionally_leaves_mailing_list(unsubscribe):
    user = User.objects.create_user(username="ali", password=PASSWORD)
    TelegramLink.objects.create(user=user, telegram_id=77)
    BotSubscriber.objects.create(telegram_id=77, source="bot", started=True, user=user)
    BotSubscriber.objects.create(telegram_id=88, source="bot", started=True)  # someone else
    Visitor.objects.create(visitor_id="v-ali-0001", user=user)
    c = APIClient()
    c.credentials(HTTP_AUTHORIZATION=f"Bearer {Token.objects.create(user=user).key}")
    assert c.delete("/api/auth/me/", {"password": PASSWORD, "unsubscribe": unsubscribe}, format="json").status_code == 204
    assert not User.objects.exists() and not Visitor.objects.exists()
    left = set(BotSubscriber.objects.values_list("telegram_id", flat=True))
    assert left == ({88} if unsubscribe else {77, 88})
    if not unsubscribe:
        assert BotSubscriber.objects.get(telegram_id=77).user is None
