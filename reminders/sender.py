"""Builds and sends habit reminders. Run every ~10 minutes by `manage.py send_reminders`."""
import logging
import time

from django.utils import timezone, translation
from django.utils.translation import gettext as _
from django.utils.translation import ngettext

from habits.models import Habit, HabitLog
from tgauth.models import BotSubscriber, TelegramLink
from tgauth.telegram import open_app_button, send_message

from .models import ReminderSettings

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


def send_due(now=None, dry_run=False, pause=0.05) -> dict:
    """Sends every reminder that is due at `now`. Returns counters."""
    now = now or timezone.now()
    stats = {"sent": 0, "nothing_pending": 0, "failed": 0}
    blocked = set(BotSubscriber.objects.filter(blocked=True).values_list("telegram_id", flat=True))
    links = dict(TelegramLink.objects.values_list("user_id", "telegram_id"))

    qs = ReminderSettings.objects.filter(enabled=True, user__is_active=True).exclude(timezone="").select_related("user")
    for rs in qs.iterator():
        tg_id = links.get(rs.user_id)
        if tg_id is None or tg_id in blocked:
            continue
        slot = rs.current_slot(now)
        if slot is None or rs.last_slot == slot:
            continue
        local_day = slot.date()
        habits = pending_habits(rs.user, local_day, rs.tz)
        if dry_run:
            log.info("dry run: %s slot %s pending=%d", rs.user, slot, len(habits))
            stats["sent" if habits else "nothing_pending"] += 1
            continue

        rs.last_slot = slot  # handled, even if the send fails: never retry the same slot
        if not habits:
            rs.save(update_fields=["last_slot", "updated_at"])
            stats["nothing_pending"] += 1
            continue
        with translation.override(rs.language):
            res = send_message(tg_id, reminder_text(habits, rs.is_last_slot(slot)), reminder_markup())
        if res and res.get("ok"):
            rs.last_sent_at, rs.sent_count = now, rs.sent_count + 1
            rs.save(update_fields=["last_slot", "last_sent_at", "sent_count", "updated_at"])
            stats["sent"] += 1
        else:
            rs.save(update_fields=["last_slot", "updated_at"])
            stats["failed"] += 1
            log.warning("reminder to %s failed: %s", rs.user, res)
        if pause:
            time.sleep(pause)  # stay well under Telegram's ~30 messages/second
    return stats
