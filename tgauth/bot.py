"""Handles updates from Telegram (via webhook)."""
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone, translation
from django.utils.translation import gettext_lazy as _

from .models import BotSubscriber, TelegramLink, Verification
from .telegram import answer_callback, edit_markup, open_app_button, send_message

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
    "rem_on": _("🔔 Reminders are on. I'll remind you about unfinished habits every {interval} h "
                "between {start}:00 and {end}:00 your time. You can change this in the app settings."),
    "rem_off": _("🔕 Reminders are off. Send /reminders to turn them back on."),
    "rem_no_account": _("Reminders are for BeBetter accounts. Create one on {site} first."),
    "rem_turned_on": _("Reminders turned on"),
    "rem_turned_off": _("Reminders turned off"),
    "admin": _("🛠 BeBetter admin panel: users, logins, activity, sign-up funnel and the bot mailing list.\n"
               "The button logs you in. It works once, for 5 minutes — don't forward it."),
    "admin_button": _("Open admin panel"),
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
    callback = update.get("callback_query")
    if callback:  # inline buttons under reminders
        handle_callback(callback)
        return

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
    if parts[0].split("@")[0] == "/admin" and handle_admin_command(chat_id, sender):
        return
    if parts[0].split("@")[0] == "/reminders":
        handle_reminders_command(chat_id, sender)
        return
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


# --- reminders ------------------------------------------------------------------

def _reminder_settings(tg_id):
    from reminders.models import ReminderSettings

    link = TelegramLink.objects.filter(telegram_id=tg_id).first()
    if link is None:
        return None
    rs, _created = ReminderSettings.objects.get_or_create(user_id=link.user_id)
    return rs


def _reminder_status(chat_id, rs):
    from reminders.sender import toggle_button

    with translation.override(rs.language):
        if rs.enabled:
            hours = rs.slot_hours()
            text = str(MSG["rem_on"]).format(interval=rs.interval_hours, start=hours[0], end=hours[-1])
        else:
            text = str(MSG["rem_off"])
        send_message(chat_id, text, {"inline_keyboard": [toggle_button(rs.enabled)]})


def handle_reminders_command(chat_id, sender):
    rs = _reminder_settings(sender.get("id"))
    if rs is None:
        _say(chat_id, "rem_no_account", sender.get("language_code"))
        return
    _reminder_status(chat_id, rs)


def handle_callback(callback: dict):
    from reminders.sender import reminder_markup, toggle_button

    data = callback.get("data") or ""
    sender = callback.get("from") or {}
    message = callback.get("message") or {}
    if data not in ("rem:on", "rem:off"):
        answer_callback(callback.get("id", ""))
        return
    rs = _reminder_settings(sender.get("id"))
    if rs is None:
        with translation.override(_lang(sender.get("language_code"))):
            answer_callback(callback.get("id", ""), str(MSG["rem_no_account"]).format(
                site=settings.SITE_URL.removeprefix("https://")))
        return
    rs.enabled = data == "rem:on"
    rs.save(update_fields=["enabled", "updated_at"])
    with translation.override(rs.language):
        answer_callback(callback.get("id", ""), str(MSG["rem_turned_on" if rs.enabled else "rem_turned_off"]))
        chat_id, message_id = (message.get("chat") or {}).get("id"), message.get("message_id")
        if chat_id and message_id:
            # Swap the toggle button on the message that was tapped (keep "Open BeBetter" if it had one).
            had_app = any("web_app" in b for row in (message.get("reply_markup") or {}).get("inline_keyboard", [])
                          for b in row)
            markup = reminder_markup(rs.enabled) if had_app else {"inline_keyboard": [toggle_button(rs.enabled)]}
            edit_markup(chat_id, message_id, markup)


# --- admin ----------------------------------------------------------------------

def staff_link(tg_id):
    """The Telegram link of an active staff account, or None."""
    return (TelegramLink.objects.filter(telegram_id=tg_id, user__is_staff=True, user__is_active=True)
            .select_related("user").first())


def handle_admin_command(chat_id, sender) -> bool:
    """Sends staff a button to the admin panel. For everyone else returns False (treated like any text)."""
    from .models import AdminLoginToken

    link = staff_link(sender.get("id"))
    if link is None:
        return False
    AdminLoginToken.objects.filter(created_at__lt=timezone.now() - timedelta(days=1)).delete()
    token = AdminLoginToken.objects.create(user=link.user)
    url = f"{settings.SITE_URL}/admin/telegram-login/{token.key}/"  # one-time, 5 minutes
    with translation.override(_lang(sender.get("language_code"))):
        markup = {"inline_keyboard": [[{"text": str(MSG["admin_button"]), "url": url}]]}
        send_message(chat_id, str(MSG["admin"]), markup)
    return True
