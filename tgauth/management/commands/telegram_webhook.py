from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from tgauth.telegram import call


class Command(BaseCommand):
    help = "Point the bot's webhook and menu button (Mini App) at this site (idempotent)."

    def add_arguments(self, parser):
        parser.add_argument("--url", default=f"{settings.SITE_URL}/api/telegram/webhook/")

    def handle(self, *args, url, **opts):
        if not settings.TELEGRAM_BOT_TOKEN or not settings.TELEGRAM_WEBHOOK_SECRET:
            raise CommandError("TELEGRAM_BOT_TOKEN and TELEGRAM_WEBHOOK_SECRET must be set.")
        res = call(
            "setWebhook",
            url=url,
            secret_token=settings.TELEGRAM_WEBHOOK_SECRET,
            allowed_updates=["message", "my_chat_member", "callback_query"],
            drop_pending_updates=False,
        )
        if not res or not res.get("ok"):
            raise CommandError(f"setWebhook failed: {res}")
        self.stdout.write(self.style.SUCCESS(f"Webhook set to {url}"))

        # Menu button next to the message field opens the site as a Mini App.
        res = call(
            "setChatMenuButton",
            menu_button={"type": "web_app", "text": "BeBetter", "web_app": {"url": f"{settings.SITE_URL}/"}},
        )
        if not res or not res.get("ok"):
            raise CommandError(f"setChatMenuButton failed: {res}")
        self.stdout.write(self.style.SUCCESS("Menu button set"))

        # Commands shown in the bot's "/" menu.
        for lang, desc in ((None, "Reminder settings"), ("ru", "Настройки напоминаний")):
            params = {"commands": [{"command": "reminders", "description": desc}]}
            if lang:
                params["language_code"] = lang
            res = call("setMyCommands", **params)
            if not res or not res.get("ok"):
                raise CommandError(f"setMyCommands failed: {res}")
        # Staff also see /admin in their own chat's menu (others don't; for them /admin does nothing special).
        from tgauth.models import TelegramLink

        staff = TelegramLink.objects.filter(user__is_staff=True, user__is_active=True).values_list("telegram_id", flat=True)
        for tg_id in staff:
            for lang, rem, adm in ((None, "Reminder settings", "Admin panel"),
                                   ("ru", "Настройки напоминаний", "Админ-панель")):
                params = {"commands": [{"command": "reminders", "description": rem},
                                       {"command": "admin", "description": adm}],
                          "scope": {"type": "chat", "chat_id": tg_id}}
                if lang:
                    params["language_code"] = lang
                res = call("setMyCommands", **params)
                if not res or not res.get("ok"):
                    self.stderr.write(f"setMyCommands for staff chat {tg_id} failed: {res}")
        self.stdout.write(self.style.SUCCESS(f"Bot commands set ({len(staff)} staff chats with /admin)"))
