import time
from unittest import mock

import pytest
from django.contrib.auth.models import User
from django.core.cache import cache
from rest_framework.test import APIClient

from accounts.models import UserProfile
from tgauth import initdata
from tgauth.models import TelegramLink

pytestmark = pytest.mark.django_db
TOKEN = "123456:TEST-TOKEN"
PASSWORD = "Str0ng-pass-123"


@pytest.fixture(autouse=True)
def setup(settings):
    settings.TELEGRAM_BOT_TOKEN = TOKEN
    cache.clear()


def init_data(tg_id=111, username="ali_tg", age=0, token=TOKEN):
    return initdata.sign({
        "query_id": "AAH",
        "user": {"id": tg_id, "first_name": "Ali", "username": username, "language_code": "ru"},
        "auth_date": int(time.time()) - age,
    }, token)


def post(data, **extra):
    return APIClient().post("/api/auth/telegram/miniapp/", data, format="json", **extra)


def test_validate_accepts_good_and_rejects_tampered():
    good = init_data()
    assert initdata.validate(good, TOKEN)["user"]["id"] == 111
    with pytest.raises(initdata.InvalidInitData):
        initdata.validate(good.replace("111", "222"), TOKEN)
    with pytest.raises(initdata.InvalidInitData):
        initdata.validate(init_data(token="999:OTHER"), TOKEN)
    with pytest.raises(initdata.InvalidInitData):
        initdata.validate(init_data(age=25 * 3600), TOKEN)
    with pytest.raises(initdata.InvalidInitData):
        initdata.validate("", TOKEN)


def test_known_telegram_logs_in():
    user = User.objects.create_user(username="ali", password=PASSWORD)
    TelegramLink.objects.create(user=user, telegram_id=111, telegram_username="old")
    res = post({"init_data": init_data()})
    assert res.status_code == 200 and res.data["status"] == "ok"
    assert res.data["user"]["username"] == "ali"
    assert res.data["user"]["telegram_username"] == "ali_tg"  # refreshed


def test_unknown_telegram_needs_signup_then_signs_up():
    res = post({"init_data": init_data()})
    assert res.data == {"status": "needs_signup", "telegram": {"first_name": "Ali", "username": "ali_tg"}}

    bad = post({"init_data": init_data(), "signup": {"username": "Ali", "password": "123"}})
    assert bad.status_code == 400 and "password" in bad.data

    res = post({"init_data": init_data(), "signup": {"first_name": "Ali", "username": "Ali", "password": PASSWORD}})
    assert res.status_code == 201 and res.data["status"] == "ok"
    user = User.objects.get(username="ali")
    assert user.check_password(PASSWORD)
    assert UserProfile.objects.filter(user=user).exists()
    assert TelegramLink.objects.get(user=user).telegram_id == 111

    # next open: logs in directly
    assert post({"init_data": init_data()}).data["user"]["username"] == "ali"


def test_invalid_init_data_401_translated():
    res = post({"init_data": "user=%7B%7D&hash=abc"}, HTTP_ACCEPT_LANGUAGE="ru")
    assert res.status_code == 401
    assert "Telegram" in res.data["detail"]


def test_welcome_has_open_app_button(settings):
    settings.TELEGRAM_WEBHOOK_SECRET = "s"
    calls = []
    with mock.patch("tgauth.bot.send_message", side_effect=lambda chat, text, markup=None: calls.append(markup)):
        update = {"message": {"text": "/start", "chat": {"id": 5, "type": "private"}, "from": {"id": 5, "is_bot": False}}}
        APIClient().post("/api/telegram/webhook/", update, format="json", HTTP_X_TELEGRAM_BOT_API_SECRET_TOKEN="s")
    button = calls[-1]["inline_keyboard"][0][0]
    assert button["web_app"]["url"] == "https://bebetter.site/"
