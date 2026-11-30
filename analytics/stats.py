"""Numbers for the admin dashboard. Dates are in settings.TIME_ZONE (UTC)."""
from datetime import timedelta

from django.contrib.auth.models import User
from django.db.models import Count
from django.db.models.functions import TruncDate
from django.utils import timezone

from habits.models import Habit, HabitLog
from tgauth.models import BotSubscriber, Verification

from .models import LoginEvent, UserActivity

DAYS = 30


def _pct(part, whole):
    return round(100 * part / whole) if whole else 0


def _daily(qs, field, days, today):
    """{date: count} for the last `days` days, zero-filled, oldest first."""
    start = today - timedelta(days=days - 1)
    if field == "date":
        rows = qs.filter(date__gte=start).values("date").annotate(n=Count("id"))
        counts = {r["date"]: r["n"] for r in rows}
    else:
        rows = (qs.filter(**{f"{field}__date__gte": start})
                .annotate(d=TruncDate(field)).values("d").annotate(n=Count("id")))
        counts = {r["d"]: r["n"] for r in rows}
    return [{"date": start + timedelta(days=i), "value": counts.get(start + timedelta(days=i), 0)} for i in range(days)]


def _series(points, title, unit):
    peak = max((p["value"] for p in points), default=0)
    return {"title": title, "unit": unit, "points": points, "max": peak or 1,
            "total": sum(p["value"] for p in points)}


def dashboard():
    now = timezone.now()
    today = timezone.localdate()
    d7, d30 = today - timedelta(days=6), today - timedelta(days=29)

    users = User.objects.filter(is_active=True)
    total_users = users.count()

    act = UserActivity.objects
    dau = act.filter(date=today).count()
    wau = act.filter(date__gte=d7).values("user").distinct().count()
    mau = act.filter(date__gte=d30).values("user").distinct().count()

    logins_today = LoginEvent.objects.filter(created_at__date=today)
    by_method = dict(logins_today.values_list("method").annotate(n=Count("id")))

    subs = BotSubscriber.objects
    subs_total = subs.count()
    subs_with_account = subs.exclude(user=None).count()

    # how often people use it: active days per user in the last 30 days
    per_user = list(act.filter(date__gte=d30).values("user").annotate(n=Count("id")).values_list("n", flat=True))
    buckets = [("1 day", 1, 1), ("2–3 days", 2, 3), ("4–7 days", 4, 7), ("8–14 days", 8, 14), ("15+ days", 15, 31)]
    frequency = [{"label": label, "value": sum(lo <= n <= hi for n in per_user)} for label, lo, hi in buckets]
    freq_max = max((b["value"] for b in frequency), default=0) or 1

    signups_started = Verification.objects.filter(purpose=Verification.SIGNUP, created_at__date__gte=d30).count()
    signups_done_site = LoginEvent.objects.filter(method=LoginEvent.SIGNUP_SITE, created_at__date__gte=d30).count()

    habit_users = Habit.objects.filter(archived=False).values("user").distinct().count()
    funnel = [
        ("Reached the bot", subs_total),
        ("Created an account", subs_with_account),
        ("Has at least one habit", habit_users),
        ("Active in the last 7 days", wau),
    ]
    funnel_top = funnel[0][1] or max(v for _, v in funnel) or 1

    return {
        "generated_at": now,
        "today": today,
        "tiles": {
            "users": total_users,
            "users_today": users.filter(date_joined__date=today).count(),
            "users_7d": users.filter(date_joined__date__gte=d7).count(),
            "dau": dau, "wau": wau, "mau": mau,
            "stickiness": _pct(dau, mau),
            "logins_today": logins_today.count(),
            "login_users_today": logins_today.values("user").distinct().count(),
            "by_method": by_method,
            "subs": subs_total,
            "subs_today": subs.filter(first_seen__date=today).count(),
            "subs_7d": subs.filter(first_seen__date__gte=d7).count(),
            "subs_with_account": subs_with_account,
            "conversion": _pct(subs_with_account, subs_total),
            "can_message": sum(1 for s in subs.only("started", "allows_write", "blocked") if s.can_message),
            "blocked": subs.filter(blocked=True).count(),
            "habits": Habit.objects.filter(archived=False).count(),
            "habit_users": habit_users,
            "checkins_today": HabitLog.objects.filter(date=today).count(),
            "signups_started_30d": signups_started,
            "signups_done_site_30d": signups_done_site,
            "signup_completion": _pct(signups_done_site, signups_started),
        },
        "charts": [
            _series(_daily(UserActivity.objects.all(), "date", DAYS, today), "Daily active users", "users"),
            _series(_daily(LoginEvent.objects.all(), "created_at", DAYS, today), "Logins per day", "logins"),
            _series(_daily(User.objects.all(), "date_joined", DAYS, today), "New accounts per day", "accounts"),
            _series(_daily(BotSubscriber.objects.all(), "first_seen", DAYS, today), "New bot visitors per day", "visitors"),
            _series(_daily(HabitLog.objects.all(), "date", DAYS, today), "Habit check-ins per day", "check-ins"),
        ],
        "frequency": frequency, "freq_max": freq_max, "freq_users": len(per_user),
        "funnel": [{"label": l, "value": v, "pct": _pct(v, funnel_top)} for l, v in funnel],
        "recent_users": (User.objects.order_by("-date_joined")
                         .select_related("telegram")[:10]),
        "recent_subs": subs.select_related("user")[:10],
    }
