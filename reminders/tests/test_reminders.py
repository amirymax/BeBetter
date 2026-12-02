from datetime import date, datetime, timedelta, timezone as dt_tz
from unittest import mock
from zoneinfo import ZoneInfo

import pytest
from django.contrib.auth.models import User
from django.core.cache import cache
from django.utils import timezone
from rest_framework.test import APIClient

from habits.models import Habit, HabitLog
from reminders.models import ReminderSettings
from reminders.sender import send_due
from tgauth.models import BotSubscriber, TelegramLink

pytestmark = pytest.mark.django_db
SECRET = "test-webhook-secret"
DUSHANBE = ZoneInfo("Asia/Dushanbe")  # UTC+5


@pytest.fixture(autouse=True)
def setup(settings):
    settings.TELEGRAM_WEBHOOK_SECRET = SECRET
    cache.clear()


@pytest.fixture
def sent():
    messages = []

    def fake(chat, text, markup=None):
        messages.append((chat, text, markup))
        return {"ok": True}

    with mock.patch("reminders.sender.send_message", side_effect=fake), \
         mock.patch("tgauth.bot.send_message", side_effect=fake):
        yield messages


def make_user(username="ali", tg_id=111, tz="Asia/Dushanbe", lang="en"):
    user = User.objects.create_user(username, password="x")
    TelegramLink.objects.create(user=user, telegram_id=tg_id)
    ReminderSettings.objects.create(user=user, timezone=tz, language=lang)
    Habit.objects.filter(pk=Habit.objects.create(user=user, name="Read", emoji="📖").pk).update(
        created_at=timezone.now() - timedelta(days=10))
    return user


def at(local_hour, minute=0, day=date(2026, 12, 2)):
    return datetime(day.year, day.month, day.day, local_hour, minute, tzinfo=DUSHANBE).astimezone(dt_tz.utc)


def test_slots_and_window():
    rs = ReminderSettings(timezone="Asia/Dushanbe")
    assert rs.slot_hours() == [9, 12, 15, 18, 21]
    assert rs.current_slot(at(8, 59)) is None
    assert rs.current_slot(at(9, 10)).hour == 9
    assert rs.current_slot(at(10, 30)) is None  # more than an hour late: skipped
    assert rs.current_slot(at(21, 5)).hour == 21
    assert rs.current_slot(at(23)) is None
    assert ReminderSettings(timezone="").current_slot(at(9)) is None


def test_sends_once_per_slot_with_pending_habits(sent):
    make_user()
    assert send_due(at(9, 5), pause=0)["sent"] == 1
    chat, text, markup = sent[-1]
    assert chat == 111 and "📖 Read" in text and "1 habit" in text
    assert markup["inline_keyboard"][1][0]["callback_data"] == "rem:off"
    assert send_due(at(9, 15), pause=0)["sent"] == 0  # same slot: not again
    assert send_due(at(12, 1), pause=0)["sent"] == 1
    assert ReminderSettings.objects.get().sent_count == 2


def test_last_slot_text(sent):
    make_user()
    send_due(at(21, 0), pause=0)
    assert "almost over" in sent[-1][1]


def test_nothing_when_all_done(sent):
    user = make_user()
    HabitLog.objects.create(habit=user.habits.get(), date=date(2026, 12, 2))
    assert send_due(at(9, 5), pause=0) == {"sent": 0, "push_sent": 0, "nothing_pending": 1, "failed": 0}
    assert sent == []


def test_skips_not_due_disabled_blocked_and_no_timezone(sent):
    u1 = make_user("a", 1)
    u1.habits.update(schedule_type=Habit.SCHEDULE_WEEKDAYS, weekdays=[0])  # Mondays; 2 Dec 2026 is Wednesday
    u2 = make_user("b", 2)
    ReminderSettings.objects.filter(user=u2).update(enabled=False)
    make_user("c", 3)
    BotSubscriber.objects.create(telegram_id=3, source="bot", started=True, blocked=True)
    make_user("d", 4, tz="")
    send_due(at(9, 5), pause=0)
    assert sent == []


def test_new_habit_created_today_counts_but_not_future(sent):
    user = make_user()
    user.habits.update(created_at=at(8))  # created this morning
    send_due(at(9, 5), pause=0)
    assert len(sent) == 1


def test_russian(sent):
    make_user(lang="ru")
    send_due(at(9, 5), pause=0)
    assert "Напоминание" in sent[-1][1]


def test_capture_timezone_and_language():
    user = User.objects.create_user("ali", password="x")
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {user.auth_token.key}" if hasattr(user, "auth_token") else "")
    from rest_framework.authtoken.models import Token

    token = Token.objects.create(user=user)
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {token.key}")
    client.get("/api/habits/", HTTP_X_TIMEZONE="Asia/Dushanbe", HTTP_ACCEPT_LANGUAGE="ru")
    rs = ReminderSettings.objects.get(user=user)
    assert (rs.timezone, rs.language) == ("Asia/Dushanbe", "ru")
    cache.clear()
    client.get("/api/habits/", HTTP_X_TIMEZONE="Not/AZone")
    rs.refresh_from_db()
    assert rs.timezone == "Asia/Dushanbe"  # bad value ignored


def test_settings_api():
    from rest_framework.authtoken.models import Token

    user = User.objects.create_user("ali", password="x")
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {Token.objects.create(user=user).key}")
    res = client.get("/api/reminders/")
    assert res.data == {"enabled": True, "push_enabled": True, "interval_hours": 3, "start_hour": 9,
                        "end_hour": 21, "timezone": "", "telegram_connected": False, "push_available": False,
                        "push_devices": 0}
    res = client.patch("/api/reminders/", {"enabled": False, "interval_hours": 4, "start_hour": 8}, format="json")
    assert res.status_code == 200 and res.data["enabled"] is False and res.data["interval_hours"] == 4
    assert client.patch("/api/reminders/", {"interval_hours": 5}, format="json").status_code == 400
    assert client.patch("/api/reminders/", {"start_hour": 22, "end_hour": 10}, format="json").status_code == 400
    assert client.patch("/api/reminders/", {"timezone": "Mars/Base"}, format="json").status_code == 400
    assert APIClient().get("/api/reminders/").status_code == 401


def _webhook(update):
    return APIClient().post("/api/telegram/webhook/", update, format="json",
                            HTTP_X_TELEGRAM_BOT_API_SECRET_TOKEN=SECRET)


def test_bot_button_turns_reminders_off_and_on(sent):
    make_user()
    calls = []
    with mock.patch("tgauth.bot.answer_callback", side_effect=lambda *a: calls.append(("answer", a))), \
         mock.patch("tgauth.bot.edit_markup", side_effect=lambda *a: calls.append(("edit", a))):
        msg = {"message_id": 5, "chat": {"id": 111, "type": "private"},
               "reply_markup": {"inline_keyboard": [[{"text": "Open", "web_app": {"url": "x"}}]]}}
        _webhook({"callback_query": {"id": "c1", "from": {"id": 111}, "data": "rem:off", "message": msg}})
        assert ReminderSettings.objects.get().enabled is False
        edited = calls[-1][1][2]["inline_keyboard"]
        assert edited[0][0].get("web_app") and edited[1][0]["callback_data"] == "rem:on"
        _webhook({"callback_query": {"id": "c2", "from": {"id": 111}, "data": "rem:on", "message": msg}})
        assert ReminderSettings.objects.get().enabled is True
        _webhook({"callback_query": {"id": "c3", "from": {"id": 999}, "data": "rem:off", "message": msg}})
        assert calls[-1][0] == "answer"  # unknown Telegram user: just an answer, nothing changed


def test_reminders_command(sent):
    make_user()
    _webhook({"message": {"text": "/reminders", "chat": {"id": 111, "type": "private"},
                          "from": {"id": 111, "is_bot": False}}})
    assert "every 3 h" in sent[-1][1] and "9:00" in sent[-1][1] and "21:00" in sent[-1][1]
    _webhook({"message": {"text": "/reminders", "chat": {"id": 222, "type": "private"},
                          "from": {"id": 222, "is_bot": False}}})
    assert "Create one" in sent[-1][1]


# --- Web Push -------------------------------------------------------------------

SUB = {"endpoint": "https://fcm.googleapis.com/fcm/send/abc", "keys": {"p256dh": "BPk", "auth": "xyz"}}


@pytest.fixture
def vapid(settings):
    settings.VAPID_PUBLIC_KEY, settings.VAPID_PRIVATE_KEY = "pub", "priv"


@pytest.fixture
def pushes():
    calls = []
    with mock.patch("pywebpush.webpush", side_effect=lambda **kw: calls.append(kw)):
        yield calls


def auth_client(user):
    from rest_framework.authtoken.models import Token

    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {Token.objects.get_or_create(user=user)[0].key}")
    return client


def test_push_subscribe_unsubscribe_and_key(vapid):
    from reminders.models import PushSubscription

    user = User.objects.create_user("ali", password="x")
    client = auth_client(user)
    assert APIClient().get("/api/push/key/").data == {"public_key": "pub"}
    assert client.post("/api/push/subscribe/", SUB, format="json").status_code == 201
    assert client.post("/api/push/subscribe/", SUB, format="json").status_code == 200  # idempotent
    assert client.get("/api/reminders/").data["push_devices"] == 1
    bad = {"endpoint": "http://x.test/1", "keys": {"p256dh": "a", "auth": "b"}}
    assert client.post("/api/push/subscribe/", bad, format="json").status_code == 400
    client.post("/api/push/unsubscribe/", {"endpoint": SUB["endpoint"]}, format="json")
    assert not PushSubscription.objects.exists()
    client.post("/api/push/subscribe/", SUB, format="json")
    client.post("/api/auth/logout/")
    assert not PushSubscription.objects.exists()  # logout removes devices


def test_push_reminder_without_telegram(vapid, pushes, sent):
    from reminders.models import PushSubscription

    user = User.objects.create_user("web", password="x")  # no Telegram link
    ReminderSettings.objects.create(user=user, timezone="Asia/Dushanbe")
    Habit.objects.filter(pk=Habit.objects.create(user=user, name="Run", emoji="🏃").pk).update(
        created_at=timezone.now() - timedelta(days=3))
    PushSubscription.objects.create(user=user, endpoint=SUB["endpoint"], p256dh="k", auth="a")
    stats = send_due(at(12, 2), pause=0)
    assert stats["push_sent"] == 1 and stats["sent"] == 0 and sent == []
    import json
    payload = json.loads(pushes[0]["data"])
    assert "1 habit" in payload["title"] and "🏃 Run" in payload["body"] and payload["url"] == "/"
    assert ReminderSettings.objects.get(user=user).sent_count == 1
    assert send_due(at(12, 20), pause=0)["push_sent"] == 0  # once per slot


def test_bot_and_push_together_and_push_off(vapid, pushes, sent):
    from reminders.models import PushSubscription

    user = make_user()
    PushSubscription.objects.create(user=user, endpoint=SUB["endpoint"], p256dh="k", auth="a")
    stats = send_due(at(9, 1), pause=0)
    assert (stats["sent"], stats["push_sent"]) == (1, 1)
    ReminderSettings.objects.filter(user=user).update(push_enabled=False)
    stats = send_due(at(12, 1), pause=0)
    assert (stats["sent"], stats["push_sent"]) == (1, 0)


def test_gone_subscription_is_deleted(vapid, sent):
    from pywebpush import WebPushException
    from reminders.models import PushSubscription

    user = make_user()
    PushSubscription.objects.create(user=user, endpoint=SUB["endpoint"], p256dh="k", auth="a")
    gone = WebPushException("gone", response=mock.Mock(status_code=410))
    with mock.patch("pywebpush.webpush", side_effect=gone):
        send_due(at(9, 1), pause=0)
    assert not PushSubscription.objects.exists()
    assert len(sent) == 1  # the bot message still went out


def test_no_push_without_vapid_keys(pushes, sent):
    from reminders.models import PushSubscription

    user = make_user()
    PushSubscription.objects.create(user=user, endpoint=SUB["endpoint"], p256dh="k", auth="a")
    assert send_due(at(9, 1), pause=0)["push_sent"] == 0 and pushes == []
