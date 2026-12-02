from datetime import timedelta
from unittest import mock

import pytest
from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import UserProfile
from tgauth.models import TelegramLink, Verification

pytestmark = pytest.mark.django_db
PASSWORD = "Str0ng-pass-123"
SECRET = "test-webhook-secret"


@pytest.fixture(autouse=True)
def setup(settings):
    settings.TELEGRAM_WEBHOOK_SECRET = SECRET
    settings.TELEGRAM_BOT_USERNAME = "BeBetterYou_bot"
    cache.clear()  # throttle counters


@pytest.fixture
def sent():
    """Captures bot messages instead of calling Telegram."""
    messages = []
    with mock.patch("tgauth.bot.send_message", side_effect=lambda chat, text, markup=None: messages.append((chat, text))):
        yield messages


def start_in_bot(client, key, tg_id=111, tg_username="ali_tg", secret=SECRET):
    update = {"message": {"text": f"/start {key}", "chat": {"id": tg_id, "type": "private"},
                          "from": {"id": tg_id, "is_bot": False, "username": tg_username}}}
    return client.post("/api/telegram/webhook/", update, format="json", HTTP_X_TELEGRAM_BOT_API_SECRET_TOKEN=secret)


def begin_signup(client, username="ali"):
    res = client.post("/api/auth/register/", {"first_name": "Ali", "username": username, "password": PASSWORD}, format="json")
    assert res.status_code == 202, res.data
    return res.data["key"]


# --- sign up ----------------------------------------------------------------

def test_signup_full_flow(sent):
    client = APIClient()
    res = client.post("/api/auth/register/", {"first_name": "Ali", "username": "ali", "password": PASSWORD}, format="json")
    assert res.status_code == 202
    key = res.data["key"]
    assert res.data["telegram_url"] == f"https://t.me/BeBetterYou_bot?start={key}"
    assert not User.objects.filter(username="ali").exists()  # not before Telegram

    assert client.get(f"/api/auth/telegram/{key}/").data["status"] == "pending"
    assert start_in_bot(client, key).status_code == 200
    assert "confirmed" in sent[-1][1]

    res = client.get(f"/api/auth/telegram/{key}/")
    assert res.data["status"] == "verified"
    assert res.data["user"]["username"] == "ali"
    assert res.data["user"]["telegram_username"] == "ali_tg"
    user = User.objects.get(username="ali")
    assert user.check_password(PASSWORD)
    assert UserProfile.objects.filter(user=user).exists()
    assert TelegramLink.objects.get(user=user).telegram_id == 111

    # token works; the key can't be reused
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {res.data['token']}")
    assert client.get("/api/auth/me/").status_code == 200
    assert client.get(f"/api/auth/telegram/{key}/").data["status"] == "used"
    start_in_bot(APIClient(), key)
    assert "invalid" in sent[-1][1]


def test_signup_validation_errors():
    User.objects.create_user(username="ali", password=PASSWORD)
    res = APIClient().post("/api/auth/register/", {"username": "ALI", "password": PASSWORD}, format="json")
    assert res.status_code == 400 and "username" in res.data
    res = APIClient().post("/api/auth/register/", {"username": "new", "password": "123"}, format="json")
    assert res.status_code == 400 and "password" in res.data


def test_one_account_per_telegram(sent):
    client = APIClient()
    key = begin_signup(client, "ali")
    start_in_bot(client, key, tg_id=111)
    client.get(f"/api/auth/telegram/{key}/")

    key2 = begin_signup(client, "ali2")
    start_in_bot(client, key2, tg_id=111)
    assert "already linked" in sent[-1][1] and "@ali" in sent[-1][1]
    res = client.get(f"/api/auth/telegram/{key2}/")
    assert res.data["status"] == "rejected" and res.data["reason"] == "telegram_already_linked"
    assert not User.objects.filter(username="ali2").exists()


def test_username_taken_while_pending(sent):
    client = APIClient()
    key = begin_signup(client, "ali")
    User.objects.create_user(username="ali", password=PASSWORD)  # someone else finished first
    start_in_bot(client, key)
    res = client.get(f"/api/auth/telegram/{key}/")
    assert res.data["status"] == "rejected" and res.data["reason"] == "username_taken"


def test_expired_key(sent):
    client = APIClient()
    key = begin_signup(client)
    Verification.objects.filter(key=key).update(created_at=timezone.now() - timedelta(minutes=11))
    assert client.get(f"/api/auth/telegram/{key}/").data["status"] == "expired"
    start_in_bot(client, key)
    assert "expired" in sent[-1][1]
    assert not User.objects.exists()


def test_unknown_key_404():
    assert APIClient().get("/api/auth/telegram/nope/").status_code == 404


# --- webhook ----------------------------------------------------------------

def test_webhook_rejects_wrong_secret(sent):
    client = APIClient()
    key = begin_signup(client)
    assert start_in_bot(client, key, secret="wrong").status_code == 403
    assert client.get(f"/api/auth/telegram/{key}/").data["status"] == "pending"


def test_plain_start_gets_welcome(sent):
    client = APIClient()
    update = {"message": {"text": "/start", "chat": {"id": 5, "type": "private"}, "from": {"id": 5, "is_bot": False}}}
    assert client.post("/api/telegram/webhook/", update, format="json", HTTP_X_TELEGRAM_BOT_API_SECRET_TOKEN=SECRET).status_code == 200
    assert "Hi" in sent[-1][1]


# --- password reset ---------------------------------------------------------

def make_linked_user(username="ali", tg_id=111):
    user = User.objects.create_user(username=username, password=PASSWORD)
    TelegramLink.objects.create(user=user, telegram_id=tg_id, telegram_username="ali_tg")
    return user


def test_password_reset_flow(sent):
    user = make_linked_user()
    client = APIClient()
    res = client.post("/api/auth/password-reset/", {"username": "ALI"}, format="json")
    assert res.status_code == 202
    key = res.data["key"]

    # not confirmed yet
    assert client.post("/api/auth/password-reset/confirm/", {"key": key, "password": "N3w-pass-456"}, format="json").status_code == 400

    start_in_bot(client, key, tg_id=111)
    assert client.get(f"/api/auth/telegram/{key}/").data["status"] == "verified"

    assert client.post("/api/auth/password-reset/confirm/", {"key": key, "password": "123"}, format="json").status_code == 400
    res = client.post("/api/auth/password-reset/confirm/", {"key": key, "password": "N3w-pass-456"}, format="json")
    assert res.status_code == 200 and res.data["token"]
    user.refresh_from_db()
    assert user.check_password("N3w-pass-456")
    # single use
    assert client.post("/api/auth/password-reset/confirm/", {"key": key, "password": "An0ther-789"}, format="json").status_code == 400


def test_password_reset_from_other_telegram_is_refused_and_owner_alerted(sent):
    make_linked_user(tg_id=111)
    client = APIClient()
    key = client.post("/api/auth/password-reset/", {"username": "ali"}, format="json").data["key"]
    start_in_bot(client, key, tg_id=999)
    assert client.get(f"/api/auth/telegram/{key}/").data["reason"] == "telegram_mismatch"
    assert any(chat == 999 and "refused" in text for chat, text in sent)
    assert any(chat == 111 and "tried to reset" in text for chat, text in sent)
    assert client.post("/api/auth/password-reset/confirm/", {"key": key, "password": "N3w-pass-456"}, format="json").status_code == 400


def test_password_reset_unknown_user_looks_the_same(sent):
    client = APIClient()
    res = client.post("/api/auth/password-reset/", {"username": "ghost"}, format="json")
    assert res.status_code == 202  # no hint whether the account exists
    start_in_bot(client, res.data["key"], tg_id=5)
    assert client.get(f"/api/auth/telegram/{res.data['key']}/").data["reason"] == "telegram_mismatch"


def test_reset_window_expires(sent):
    make_linked_user()
    client = APIClient()
    key = client.post("/api/auth/password-reset/", {"username": "ali"}, format="json").data["key"]
    start_in_bot(client, key)
    Verification.objects.filter(key=key).update(verified_at=timezone.now() - timedelta(minutes=16))
    assert client.post("/api/auth/password-reset/confirm/", {"key": key, "password": "N3w-pass-456"}, format="json").status_code == 400


# --- throttling -------------------------------------------------------------

@override_settings(REST_FRAMEWORK={
    "DEFAULT_AUTHENTICATION_CLASSES": ["accounts.authentication.BearerTokenAuthentication"],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_THROTTLE_RATES": {"tg_start": "2/hour"},
})
def test_starts_are_throttled_per_ip():
    from rest_framework.settings import api_settings
    from tgauth.throttles import RealIPScopedThrottle
    original = RealIPScopedThrottle.THROTTLE_RATES
    api_settings.reload()
    RealIPScopedThrottle.THROTTLE_RATES = api_settings.DEFAULT_THROTTLE_RATES
    try:
        client = APIClient()
        for _ in range(2):
            assert client.post("/api/auth/password-reset/", {"username": "x"}, format="json", HTTP_X_REAL_IP="1.1.1.1").status_code == 202
        assert client.post("/api/auth/password-reset/", {"username": "x"}, format="json", HTTP_X_REAL_IP="1.1.1.1").status_code == 429
        assert client.post("/api/auth/password-reset/", {"username": "x"}, format="json", HTTP_X_REAL_IP="2.2.2.2").status_code == 202
    finally:
        RealIPScopedThrottle.THROTTLE_RATES = original  # still inside override_settings here
        api_settings.reload()


# --- usernames are case-insensitive -----------------------------------------

def test_usernames_are_stored_lowercase_and_case_insensitive(sent):
    client = APIClient()
    key = begin_signup(client, "  Amiri ")
    start_in_bot(client, key)
    res = client.get(f"/api/auth/telegram/{key}/")
    assert res.data["user"]["username"] == "amiri"
    assert User.objects.get().username == "amiri"

    # same name in another case is taken
    res = client.post("/api/auth/register/", {"username": "AMIRI", "password": PASSWORD}, format="json")
    assert res.status_code == 400 and "username" in res.data

    # login works with any case
    for name in ("amiri", "Amiri", "AMIRI"):
        assert APIClient().post("/api/auth/login/", {"username": name, "password": PASSWORD}, format="json").status_code == 200

    # renaming is lowercased too
    c = APIClient()
    c.credentials(HTTP_AUTHORIZATION=f"Bearer {res_token(client=c)}")
    assert c.patch("/api/auth/me/", {"username": "Zikrullo"}, format="json").data["username"] == "zikrullo"


def res_token(client):
    res = client.post("/api/auth/login/", {"username": "Amiri", "password": PASSWORD}, format="json")
    return res.data["token"]


def test_password_reset_username_any_case(sent):
    make_linked_user("amiri")
    client = APIClient()
    key = client.post("/api/auth/password-reset/", {"username": "AmIrI"}, format="json").data["key"]
    start_in_bot(client, key, tg_id=111)
    assert client.get(f"/api/auth/telegram/{key}/").data["status"] == "verified"


# --- /admin -------------------------------------------------------------------

def _admin_cmd(client, tg_id):
    update = {"message": {"text": "/admin", "chat": {"id": tg_id, "type": "private"},
                          "from": {"id": tg_id, "is_bot": False}}}
    return client.post("/api/telegram/webhook/", update, format="json", HTTP_X_TELEGRAM_BOT_API_SECRET_TOKEN=SECRET)


def test_admin_command_only_for_staff():
    staff = User.objects.create_user("boss", password=PASSWORD, is_staff=True)
    TelegramLink.objects.create(user=staff, telegram_id=500)
    plain = User.objects.create_user("joe", password=PASSWORD)
    TelegramLink.objects.create(user=plain, telegram_id=600)
    calls = []
    with mock.patch("tgauth.bot.send_message", side_effect=lambda c, t, m=None: calls.append((c, t, m))):
        client = APIClient()
        _admin_cmd(client, 500)
        url = calls[-1][2]["inline_keyboard"][0][0]["url"]
        assert "/admin/telegram-login/" in url
        for tg_id in (600, 700):  # linked non-staff, unknown user: the normal welcome, no link
            _admin_cmd(client, tg_id)
            assert "admin" not in str(calls[-1][2])


def test_admin_login_link():
    from tgauth.models import AdminLoginToken

    staff = User.objects.create_user("boss", password=PASSWORD, is_staff=True)
    TelegramLink.objects.create(user=staff, telegram_id=500)
    with mock.patch("tgauth.bot.send_message", side_effect=lambda c, t, m=None: None):
        _admin_cmd(APIClient(), 500)
    key = AdminLoginToken.objects.get().key

    browser = APIClient()
    assert browser.get("/admin/panel/").status_code == 302  # not logged in
    res = browser.get(f"/admin/telegram-login/{key}/")
    assert res.status_code == 302 and res["Location"] == "/admin/panel/"
    assert browser.get("/admin/panel/").status_code == 200  # logged in, no password
    assert APIClient().get(f"/admin/telegram-login/{key}/").status_code == 403  # one time only
    assert APIClient().get("/admin/telegram-login/nope/").status_code == 403

    expired = AdminLoginToken.objects.create(user=staff)
    AdminLoginToken.objects.filter(pk=expired.pk).update(created_at=timezone.now() - timedelta(minutes=6))
    assert APIClient().get(f"/admin/telegram-login/{expired.key}/").status_code == 403

    demoted = AdminLoginToken.objects.create(user=staff)
    User.objects.filter(pk=staff.pk).update(is_staff=False)
    assert APIClient().get(f"/admin/telegram-login/{demoted.key}/").status_code == 403
