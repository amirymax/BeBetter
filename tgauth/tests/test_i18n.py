from unittest import mock

import pytest
from django.contrib.auth.models import User
from django.core.cache import cache
from rest_framework.test import APIClient

from tgauth.tests.test_flow import PASSWORD, SECRET, start_in_bot

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def setup(settings):
    settings.TELEGRAM_WEBHOOK_SECRET = SECRET
    cache.clear()


def test_api_errors_follow_accept_language():
    User.objects.create_user(username="ali", password=PASSWORD)
    client = APIClient()
    body = {"username": "ali", "password": "wrong"}
    assert client.post("/api/auth/login/", body, format="json").data["detail"] == "Wrong username or password."
    res = client.post("/api/auth/login/", body, format="json", HTTP_ACCEPT_LANGUAGE="ru")
    assert res.data["detail"] == "Неверное имя пользователя или пароль."
    res = client.post("/api/auth/register/", {"username": "ali", "password": PASSWORD}, format="json", HTTP_ACCEPT_LANGUAGE="ru-RU,ru;q=0.9")
    assert res.data["username"] == ["Это имя пользователя уже занято."]
    # Django's own password validators are translated too
    res = client.post("/api/auth/register/", {"username": "new", "password": "123"}, format="json", HTTP_ACCEPT_LANGUAGE="ru")
    assert any("парол" in m.lower() for m in res.data["password"])


def test_bot_answers_in_site_language():
    sent = []
    with mock.patch("tgauth.bot.send_message", side_effect=lambda chat, text, markup=None: sent.append(text)):
        client = APIClient()
        key = client.post("/api/auth/register/", {"username": "ali", "password": PASSWORD}, format="json",
                          HTTP_ACCEPT_LANGUAGE="ru").data["key"]
        start_in_bot(client, key)
        assert sent[-1].startswith("✅ Telegram подтверждён!")
        assert "bebetter.site" in sent[-1]

        # plain /start uses the Telegram app language
        update = {"message": {"text": "/start", "chat": {"id": 5, "type": "private"},
                              "from": {"id": 5, "is_bot": False, "language_code": "ru"}}}
        client.post("/api/telegram/webhook/", update, format="json", HTTP_X_TELEGRAM_BOT_API_SECRET_TOKEN=SECRET)
        assert sent[-1].startswith("👋 Привет!")
        update["message"]["from"]["language_code"] = "de"
        client.post("/api/telegram/webhook/", update, format="json", HTTP_X_TELEGRAM_BOT_API_SECRET_TOKEN=SECRET)
        assert sent[-1].startswith("👋 Hi!")
