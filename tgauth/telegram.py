"""Minimal Telegram Bot API client (no extra dependencies)."""
import json
import logging
import urllib.error
import urllib.request

from django.conf import settings

log = logging.getLogger(__name__)


def call(method: str, **params):
    token = settings.TELEGRAM_BOT_TOKEN
    if not token:
        log.warning("TELEGRAM_BOT_TOKEN not set; skipping %s", method)
        return None
    req = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/{method}",
        data=json.dumps(params).encode(),
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return json.load(resp)
    except urllib.error.HTTPError as exc:  # Telegram answered with an error (e.g. 403: bot blocked)
        try:
            return json.load(exc)
        except Exception:
            return {"ok": False, "error_code": exc.code}
    except Exception:  # never let a Telegram hiccup break our request
        log.exception("Telegram %s failed", method)
        return None


def send_message(chat_id: int, text: str, reply_markup: dict | None = None):
    params = {"chat_id": chat_id, "text": text, "disable_web_page_preview": True}
    if reply_markup:
        params["reply_markup"] = reply_markup
    res = call("sendMessage", **params)
    if res and res.get("error_code") == 403:  # user blocked the bot or deleted their account
        from .models import BotSubscriber

        BotSubscriber.objects.filter(telegram_id=chat_id).update(blocked=True)
    return res


def answer_callback(callback_id: str, text: str = ""):
    return call("answerCallbackQuery", callback_query_id=callback_id, text=text)


def edit_markup(chat_id: int, message_id: int, reply_markup: dict):
    return call("editMessageReplyMarkup", chat_id=chat_id, message_id=message_id, reply_markup=reply_markup)


def open_app_button(text: str) -> dict:
    """Inline button that opens the site as a Mini App inside Telegram."""
    return {"inline_keyboard": [[{"text": text, "web_app": {"url": f"{settings.SITE_URL}/"}}]]}


def deep_link(key: str) -> str:
    return f"https://t.me/{settings.TELEGRAM_BOT_USERNAME}?start={key}"
