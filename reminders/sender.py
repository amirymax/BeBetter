"""Builds and sends habit reminders. Run every ~10 minutes by `manage.py send_reminders`."""
import logging
import time

from django.db.models import Q
from django.utils import timezone, translation
from django.utils.translation import gettext as _
from django.utils.translation import ngettext

from habits.models import Habit, HabitLog
from tgauth.models import BotSubscriber, TelegramLink
from tgauth.telegram import open_app_button, send_message

from .models import ReminderSettings
from .push import push_available, send_push

log = logging.getLogger(__name__)
MAX_LISTED = 8


def toggle_button(enabled: bool) -> list:
    if enabled:
        return [{"text": _("🔕 Turn off reminders"), "callback_data": "rem:off"}]
    return [{"text": _("🔔 Turn reminders on"), "callback_data": "rem:on"}]


def reminder_markup(enabled=True) -> dict:
    markup = open_app_button(_("Open BeBetter"))
    markup["inline_keyboard"].append(toggle_button(enabled))
    return markup


def pending_habits(user, day, tz):
    """Habits scheduled on `day` (the user's local date, `tz`) that are not done yet."""
    done = set(HabitLog.objects.filter(habit__user=user, date=day).values_list("habit_id", flat=True))
    return [
        h for h in Habit.objects.filter(user=user, archived=False)
        if h.id not in done and h.is_due(day) and timezone.localtime(h.created_at, tz).date() <= day
    ]


def reminder_text(habits, last: bool) -> str:
    n = len(habits)
    if last:
        head = ngettext("🌙 The day is almost over — {n} habit is still waiting:",
                        "🌙 The day is almost over — {n} habits are still waiting:", n)
    else:
        head = ngettext("⏰ Reminder: {n} habit left for today:",
                        "⏰ Reminder: {n} habits left for today:", n)
    lines = [head.format(n=n), ""]
    lines += [f"{h.emoji} {h.name}" for h in habits[:MAX_LISTED]]
    if n > MAX_LISTED:
        lines.append(_("…and {n} more").format(n=n - MAX_LISTED))
    return "\n".join(lines)


def push_text(habits, last: bool) -> tuple[str, str]:
    """Title and body for a browser notification (short: one line of habits)."""
    head = reminder_text(habits, last).split("\n")[0].rstrip(":")
    names = ", ".join(f"{h.emoji} {h.name}" for h in habits[:MAX_LISTED])
    if len(habits) > MAX_LISTED:
        names += " " + _("…and {n} more").format(n=len(habits) - MAX_LISTED)
    return head, names


def send_due(now=None, dry_run=False, pause=0.05) -> dict:
    """Sends every reminder that is due at `now` (bot and/or browser). Returns counters."""
    now = now or timezone.now()
    stats = {"sent": 0, "push_sent": 0, "nothing_pending": 0, "failed": 0}
    blocked = set(BotSubscriber.objects.filter(blocked=True).values_list("telegram_id", flat=True))
    links = dict(TelegramLink.objects.values_list("user_id", "telegram_id"))
    use_push = push_available()

    qs = (ReminderSettings.objects.filter(user__is_active=True).filter(Q(enabled=True) | Q(push_enabled=True))
          .exclude(timezone="").select_related("user").prefetch_related("user__push_subscriptions"))
    for rs in qs.iterator(chunk_size=200):
        tg_id = links.get(rs.user_id)
        bot = rs.enabled and tg_id is not None and tg_id not in blocked
        subs = list(rs.user.push_subscriptions.all()) if rs.push_enabled and use_push else []
        if not bot and not subs:
            continue
        slot = rs.current_slot(now)
        if slot is None or rs.last_slot == slot:
            continue
        local_day = slot.date()
        habits = pending_habits(rs.user, local_day, rs.tz)
        if dry_run:
            log.info("dry run: %s slot %s pending=%d bot=%s push=%d", rs.user, slot, len(habits), bot, len(subs))
            stats["sent" if habits else "nothing_pending"] += 1
            continue

        rs.last_slot = slot  # handled, even if sending fails: never retry the same slot
        if not habits:
            rs.save(update_fields=["last_slot", "updated_at"])
            stats["nothing_pending"] += 1
            continue
        delivered = False
        last = rs.is_last_slot(slot)
        with translation.override(rs.language):
            if bot:
                res = send_message(tg_id, reminder_text(habits, last), reminder_markup())
                if res and res.get("ok"):
                    stats["sent"] += 1
                    delivered = True
                else:
                    stats["failed"] += 1
                    log.warning("reminder to %s failed: %s", rs.user, res)
            if subs:
                title, body = push_text(habits, last)
                for sub in subs:
                    if send_push(sub, title, body):
                        stats["push_sent"] += 1
                        delivered = True
                    else:
                        stats["failed"] += 1
        fields = ["last_slot", "updated_at"]
        if delivered:
            rs.last_sent_at, rs.sent_count = now, rs.sent_count + 1
            fields += ["last_sent_at", "sent_count"]
        rs.save(update_fields=fields)
        if pause:
            time.sleep(pause)  # stay well under Telegram's ~30 messages/second
    return stats
