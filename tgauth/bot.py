"""Handles updates from Telegram (via webhook)."""
from django.conf import settings
from django.db import transaction
from django.utils import timezone, translation
from django.utils.translation import gettext_lazy as _

from .models import BotSubscriber, TelegramLink, Verification
from .telegram import open_app_button, send_message

MSG = {
    "welcome": _("👋 Hi! I'm the BeBetter bot — your habit tracker.\n"
                 "Tap “Open BeBetter” to use the app right here in Telegram, or go to {site}."),
    "open_app": _("Open BeBetter"),
    "invalid": _("⚠️ This link is invalid or was already used. Please start again on {site}."),
    "expired": _("⌛ This link has expired. Please start again on {site}."),
    "signup_ok": _("✅ Telegram confirmed! Go back to {site} — your account is being created."),
    "already_linked": _("⚠️ This Telegram account is already linked to a BeBetter account (@{username}). "
                        "One Telegram account can have only one BeBetter account. "
                        "Forgot the password? Use “Forgot password” on {site}."),
    "reset_ok": _("✅ Confirmed! Go back to {site} and set your new password."),
    "reset_wrong": _("⛔ This Telegram account isn't linked to that BeBetter account, so the reset was refused."),
    "reset_alert": _("⚠️ Someone tried to reset the password of your BeBetter account (@{username}) "
                     "from another Telegram account. It was blocked. If it was you, use the Telegram "
                     "account linked to BeBetter."),
}


def _lang(code: str | None) -> str:
    code = (code or "").lower()
    return "ru" if code.startswith("ru") else "en"


def _say(chat_id, name, lang, with_app_button=False, **kw):
    with translation.override(_lang(lang)):
        text = str(MSG[name]).format(site=settings.SITE_URL.removeprefix("https://"), **kw)
        markup = open_app_button(str(MSG["open_app"])) if with_app_button else None
    send_message(chat_id, text, markup)


def handle_update(update: dict):
    member = update.get("my_chat_member")
    if member:  # user blocked / unblocked the bot
        handle_member_change(member)
        return

    message = update.get("message") or {}
    text = (message.get("text") or "").strip()
    sender = message.get("from") or {}
    chat = message.get("chat") or {}
    if not text or chat.get("type") != "private" or sender.get("is_bot"):
        return

    chat_id = chat["id"]
    BotSubscriber.touch(sender, source=BotSubscriber.SOURCE_BOT, started=True)  # mailing list
    parts = text.split(maxsplit=1)
    if parts[0].split("@")[0] != "/start" or len(parts) == 1:
        _say(chat_id, "welcome", sender.get("language_code"), with_app_button=True)
        return

    handle_start(chat_id, sender, parts[1].strip())


def handle_start(chat_id: int, sender: dict, key: str):
    tg_id = sender.get("id")
    tg_username = sender.get("username") or ""

    with transaction.atomic():
        v = Verification.objects.select_for_update().filter(key=key).first()
        if v is None or v.status != Verification.PENDING:
            _say(chat_id, "invalid", sender.get("language_code"))
            return
        lang = v.language
        if v.is_expired():
            _say(chat_id, "expired", lang)
            return

        v.telegram_id = tg_id
        v.telegram_username = tg_username

        if v.purpose == Verification.SIGNUP:
            existing = TelegramLink.objects.filter(telegram_id=tg_id).select_related("user").first()
            if existing:
                v.status, v.reason = Verification.REJECTED, "telegram_already_linked"
                v.save()
                _say(chat_id, "already_linked", lang, username=existing.user.username)
                return
            v.status, v.verified_at = Verification.VERIFIED, timezone.now()
            v.save()
            _say(chat_id, "signup_ok", lang)
            return

        # password reset
        link = TelegramLink.objects.filter(user=v.user).first() if v.user_id else None
        if link is None or link.telegram_id != tg_id:
            v.status, v.reason = Verification.REJECTED, "telegram_mismatch"
            v.save()
            _say(chat_id, "reset_wrong", lang)
            if link is not None:
                _say(link.telegram_id, "reset_alert", lang, username=v.user.username)
            return
        v.status, v.verified_at = Verification.VERIFIED, timezone.now()
        v.save()
        _say(chat_id, "reset_ok", lang)


def handle_member_change(member: dict):
    if (member.get("chat") or {}).get("type") != "private":
        return
    tg_user = member.get("from") or {}
    status = (member.get("new_chat_member") or {}).get("status")
    if status == "kicked":
        BotSubscriber.touch(tg_user, source=BotSubscriber.SOURCE_BOT, started=False)
        BotSubscriber.objects.filter(telegram_id=tg_user.get("id")).update(blocked=True)
    elif status == "member":
        BotSubscriber.touch(tg_user, source=BotSubscriber.SOURCE_BOT, started=True)
