import time
from unittest import mock

import pytest
from django.contrib.auth.models import User
from django.core.cache import cache
from django.utils import timezone
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from analytics.models import LoginEvent, UserActivity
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


def test_stats_page_staff_only_and_renders(client):
    assert client.get("/admin/stats/").status_code == 302  # to login
    User.objects.create_user(username="plain", password=PASSWORD)
    client.login(username="plain", password=PASSWORD)
    assert client.get("/admin/stats/").status_code == 302

    admin = User.objects.create_superuser(username="boss", password=PASSWORD)
    h = Habit.objects.create(user=admin, name="Read")
    HabitLog.objects.create(habit=h, date=timezone.localdate())
    UserActivity.objects.create(user=admin, date=timezone.localdate())
    BotSubscriber.objects.create(telegram_id=1, source="bot", started=True, user=admin)
    BotSubscriber.objects.create(telegram_id=2, source="bot", started=True)
    client.login(username="boss", password=PASSWORD)
    res = client.get("/admin/stats/")
    assert res.status_code == 200
    html = res.content.decode()
    for text in ("Daily active users", "Reached the bot", "conversion 50%", "Check-ins today", "How often people use it"):
        assert text in html
    assert "Statistics dashboard" in client.get("/admin/").content.decode()


def test_subscriber_csv_export(client):
    User.objects.create_superuser(username="boss", password=PASSWORD)
    BotSubscriber.objects.create(telegram_id=1, username="a", first_name="Ая", source="bot", started=True)
    client.login(username="boss", password=PASSWORD)
    res = client.post("/admin/tgauth/botsubscriber/", {"action": "export_csv", "_selected_action": [BotSubscriber.objects.get().pk]})
    assert res["Content-Type"].startswith("text/csv")
    assert "Ая" in res.content.decode("utf-8-sig")
