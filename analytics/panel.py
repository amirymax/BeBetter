"""Numbers for the admin panel (/admin/panel/). Everything is computed on request in the active time zone."""
from collections import Counter, defaultdict
from datetime import datetime, time, timedelta

from django.contrib.auth.models import User
from django.db.models import Count, Exists, F, IntegerField, Max, OuterRef, Q, Subquery
from django.db.models.functions import Coalesce, Trunc
from django.utils import timezone

from habits.models import Habit, HabitLog
from tgauth.models import BotSubscriber, TelegramLink

from .models import LoginEvent, PageView, UserActivity, Visitor

PERIODS = ("today", "7d", "30d", "all")
PAGE_SIZE = 50
SIGNUP_METHODS = (LoginEvent.SIGNUP_SITE, LoginEvent.SIGNUP_MINIAPP)


# ---------- time ranges and series ----------

def _midnight(day):
    return timezone.make_aware(datetime.combine(day, time.min))


def _first_day():
    """The earliest day anything happened (for 'all time')."""
    firsts = [qs.order_by(field).values_list(field, flat=True).first() for qs, field in (
        (User.objects, "date_joined"), (BotSubscriber.objects, "first_seen"), (Visitor.objects, "first_seen"))]
    days = [timezone.localtime(f).date() for f in firsts if f]
    return min(days) if days else timezone.localdate()


class Range:
    def __init__(self, period, now=None):
        self.now = now or timezone.now()
        today = timezone.localdate(self.now)
        self.period = period
        if period == "today":
            start_day, self.gran = today, "hour"
        elif period == "7d":
            start_day, self.gran = today - timedelta(days=6), "day"
        elif period == "30d":
            start_day, self.gran = today - timedelta(days=29), "day"
        else:
            start_day = _first_day()
            span = (today - start_day).days + 1
            self.gran = "day" if span <= 92 else "week" if span <= 730 else "month"
        self.start_day, self.today = start_day, today
        self.start, self.end = _midnight(start_day), self.now
        self.days = (today - start_day).days + 1
        if period == "all":
            self.prev_start = self.prev_end = None
        else:  # the same stretch of time just before, e.g. yesterday up to this hour
            shift = timedelta(days=self.days)
            self.prev_start, self.prev_end = self.start - shift, self.end - shift
        self.keys = self._keys()

    def _keys(self):
        if self.gran == "hour":
            hours = timezone.localtime(self.now).hour + 1
            return [f"{self.today.isoformat()}T{h:02d}" for h in range(hours)]
        d = self.start_day
        if self.gran == "week":
            d -= timedelta(days=d.weekday())
        elif self.gran == "month":
            d = d.replace(day=1)
        keys = []
        while d <= self.today:
            keys.append(d.isoformat())
            if self.gran == "day":
                d += timedelta(days=1)
            elif self.gran == "week":
                d += timedelta(days=7)
            else:
                d = (d.replace(day=28) + timedelta(days=4)).replace(day=1)
        return keys


def _is_date(qs, field):
    return qs.model._meta.get_field(field).get_internal_type() == "DateField"


def _in_range(qs, field, start, end):
    if _is_date(qs, field):
        return qs.filter(**{f"{field}__gte": timezone.localtime(start).date(),
                            f"{field}__lte": timezone.localtime(end).date()})
    return qs.filter(**{f"{field}__gte": start, f"{field}__lte": end})


def _count(qs, field, start, end, distinct=None):
    qs = _in_range(qs, field, start, end)
    return qs.aggregate(n=Count(distinct, distinct=True) if distinct else Count("id"))["n"]


def _key(value, gran):
    if isinstance(value, datetime):
        value = timezone.localtime(value)
        return value.strftime("%Y-%m-%dT%H") if gran == "hour" else value.date().isoformat()
    return value.isoformat()


def _series(qs, field, r, distinct=None):
    """Counts per bucket of `r`, zero-filled. None when the data has no time of day (hourly view)."""
    if r.gran == "hour" and _is_date(qs, field):
        return None
    rows = (_in_range(qs, field, r.start, r.end).annotate(b=Trunc(field, r.gran)).values("b")
            .annotate(n=Count(distinct, distinct=True) if distinct else Count("id")))
    counts = {_key(row["b"], r.gran): row["n"] for row in rows}
    return [counts.get(k, 0) for k in r.keys]


def _pct(part, whole):
    return round(100 * part / whole) if whole else 0


def _metric(r, qs, field, distinct=None):
    value = _count(qs, field, r.start, r.end, distinct)
    prev = _count(qs, field, r.prev_start, r.prev_end, distinct) if r.prev_start else None
    return {"value": value, "prev": prev}


def _source(v):
    if v["in_telegram"]:
        return "Telegram Mini App"
    if v["utm_source"]:
        return f"utm: {v['utm_source']}"
    return v["referrer"] or "Direct"


# ---------- Analytics tab ----------

def analytics(period):
    r = Range(period)
    pv, subs, users = PageView.objects, BotSubscriber.objects, User.objects

    new_visitors = _in_range(Visitor.objects, "first_seen", r.start, r.end)
    new_subs = _in_range(subs, "first_seen", r.start, r.end)
    new_users = _in_range(users, "date_joined", r.start, r.end)
    site_converted = new_visitors.filter(user__isnull=False, user__date_joined__gte=F("first_seen")).count()

    kpis = {
        "visitors": _metric(r, pv, "created_at", "visitor"),
        "pageviews": _metric(r, pv, "created_at"),
        "bot_visitors": _metric(r, subs, "first_seen"),
        "signups": _metric(r, users, "date_joined"),
        "active": _metric(r, UserActivity.objects, "date", "user"),
        "logins": _metric(r, LoginEvent.objects, "created_at"),
        "checkins": _metric(r, HabitLog.objects, "created_at"),
    }
    n_new_visitors, n_new_subs = new_visitors.count(), new_subs.count()
    kpis["site_conversion"] = {"value": _pct(site_converted, n_new_visitors), "part": site_converted,
                               "whole": n_new_visitors}
    subs_converted = new_subs.filter(user__isnull=False).count()
    kpis["bot_conversion"] = {"value": _pct(subs_converted, n_new_subs), "part": subs_converted, "whole": n_new_subs}

    # Acquisition funnel for people who arrived in this period.
    n_users = new_users.count()
    with_habit = new_users.filter(Exists(Habit.objects.filter(user=OuterRef("pk")))).count()
    came_back = sum(1 for joined, last in new_users.annotate(last=Max("activity__date"))
                    .values_list("date_joined", "last") if last and last > timezone.localtime(joined).date())
    funnel = [
        {"label": "Visited the website", "hint": "new browsers, Mini App included", "value": n_new_visitors},
        {"label": "Reached the bot", "hint": "new people in the bot or Mini App", "value": n_new_subs},
        {"label": "Created an account", "hint": "new accounts", "value": n_users},
        {"label": "Created a habit", "hint": "of the new accounts", "value": with_habit},
        {"label": "Came back another day", "hint": "of the new accounts", "value": came_back},
    ]

    # Where new accounts signed up.
    signup_of = dict(LoginEvent.objects.filter(method__in=SIGNUP_METHODS, user__in=new_users)
                     .values_list("user", "method"))
    week_ago = r.today - timedelta(days=6)
    active_week = set(UserActivity.objects.filter(user__in=new_users, date__gte=week_ago)
                      .values_list("user", flat=True))
    has_habit = set(Habit.objects.filter(user__in=new_users).values_list("user", flat=True))
    channels = defaultdict(lambda: {"accounts": 0, "habit": 0, "active": 0})
    names = {LoginEvent.SIGNUP_SITE: "Website (Telegram confirmation)", LoginEvent.SIGNUP_MINIAPP: "Telegram Mini App"}
    for uid in new_users.values_list("pk", flat=True):
        row = channels[names.get(signup_of.get(uid), "Before tracking / other")]
        row["accounts"] += 1
        row["habit"] += uid in has_habit
        row["active"] += uid in active_week
    channels = sorted(({"label": k, **v} for k, v in channels.items()), key=lambda x: -x["accounts"])

    # Website traffic.
    visitors = list(new_visitors.values("in_telegram", "utm_source", "referrer", "device", "user_id"))
    sources, devices = defaultdict(lambda: [0, 0]), Counter()
    for v in visitors:
        s = sources[_source(v)]
        s[0] += 1
        s[1] += v["user_id"] is not None
        devices["Telegram" if v["in_telegram"] else (v["device"] or "desktop").capitalize()] += 1
    sources = sorted(({"label": k, "visitors": a, "accounts": b, "conversion": _pct(b, a)}
                      for k, (a, b) in sources.items()), key=lambda x: -x["visitors"])
    pages = list(_in_range(pv, "created_at", r.start, r.end).values("path")
                 .annotate(views=Count("id"), visitors=Count("visitor", distinct=True)).order_by("-views")[:10])

    logins = dict(_in_range(LoginEvent.objects, "created_at", r.start, r.end).values_list("method")
                  .annotate(n=Count("id")))
    login_names = {"password": "Password on the website", "miniapp": "Opened the Mini App",
                   "signup_site": "Signed up on the website", "signup_miniapp": "Signed up in the Mini App",
                   "reset": "After a password reset"}

    frequency = None
    if r.gran != "hour":
        per_user = list(_in_range(UserActivity.objects, "date", r.start, r.end).values("user")
                        .annotate(n=Count("id")).values_list("n", flat=True))
        buckets = [("1 day", 1, 1), ("2–3 days", 2, 3), ("4–7 days", 4, 7), ("8–14 days", 8, 14), ("15+ days", 15, 10**6)]
        frequency = [{"label": label, "value": sum(lo <= n <= hi for n in per_user)} for label, lo, hi in buckets]

    return {
        "period": period, "gran": r.gran, "keys": r.keys, "timezone": timezone.get_current_timezone_name(),
        "kpis": kpis,
        "charts": {
            "growth": [
                {"key": "visitors", "label": "Website visitors", "data": _series(pv, "created_at", r, "visitor")},
                {"key": "bot", "label": "Bot visitors", "data": _series(subs, "first_seen", r)},
                {"key": "signups", "label": "New accounts", "data": _series(users, "date_joined", r)},
            ],
            "engagement": [s for s in (
                {"key": "active", "label": "Active users", "data": _series(UserActivity.objects, "date", r, "user")},
                {"key": "logins", "label": "Logins", "data": _series(LoginEvent.objects, "created_at", r)},
                {"key": "checkins", "label": "Habit check-ins", "data": _series(HabitLog.objects, "created_at", r)},
            ) if s["data"] is not None],
        },
        "funnel": funnel,
        "channels": channels,
        "sources": sources,
        "devices": [{"label": k, "value": v} for k, v in devices.most_common()],
        "pages": pages,
        "logins": [{"label": login_names.get(m, m), "value": n} for m, n in sorted(logins.items(), key=lambda x: -x[1])],
        "frequency": frequency,
        "retention": retention(),
    }


def retention(weeks=8):
    """Weekly cohorts: of the people who signed up in a week, the % active in each following week."""
    today = timezone.localdate()
    this_monday = today - timedelta(days=today.weekday())
    first_monday = this_monday - timedelta(weeks=weeks - 1)
    joined = {}
    for uid, dj in User.objects.filter(date_joined__gte=_midnight(first_monday)).values_list("pk", "date_joined"):
        d = timezone.localtime(dj).date()
        joined[uid] = d - timedelta(days=d.weekday())
    active = defaultdict(set)  # user -> week offsets since their cohort week
    for uid, d in UserActivity.objects.filter(user__in=list(joined), date__gte=first_monday).values_list("user", "date"):
        active[uid].add((d - joined[uid]).days // 7)
    rows = []
    for i in range(weeks):
        monday = first_monday + timedelta(weeks=i)
        cohort = [u for u, m in joined.items() if m == monday]
        n_weeks = (this_monday - monday).days // 7 + 1
        rows.append({"week": monday.isoformat(), "size": len(cohort),
                     "cells": [_pct(sum(k in active[u] for u in cohort), len(cohort)) if cohort else None
                               for k in range(n_weeks)]})
    return rows


# ---------- Summary tab ----------

def summary():
    now = timezone.now()
    today = timezone.localdate()
    r_today, r14 = Range("today", now), Range("7d", now)
    r14.start_day = today - timedelta(days=13)
    r14.start = _midnight(r14.start_day)
    r14.keys = r14._keys()
    d7, d30 = today - timedelta(days=6), today - timedelta(days=29)

    users = User.objects.filter(is_active=True)
    total = users.count()
    act = UserActivity.objects
    dau = act.filter(date=today).count()
    dau_yday = act.filter(date=today - timedelta(days=1)).count()
    wau = act.filter(date__gte=d7).values("user").distinct().count()
    mau = act.filter(date__gte=d30).values("user").distinct().count()
    with_habits = Habit.objects.filter(archived=False, user__is_active=True).values("user").distinct().count()
    subs = BotSubscriber.objects
    subs_total = subs.count()
    subs_account = subs.exclude(user=None).count()
    can_message = subs.filter(Q(started=True) | Q(allows_write=True), blocked=False).count()

    v30 = Visitor.objects.filter(first_seen__gte=_midnight(d30))
    v30_n = v30.count()
    v30_conv = v30.filter(user__isnull=False, user__date_joined__gte=F("first_seen")).count()

    checkins_30 = Coalesce(Subquery(HabitLog.objects.filter(habit__user=OuterRef("pk"), date__gte=d30).order_by()
                                    .values("habit__user").annotate(c=Count("id")).values("c"),
                                    output_field=IntegerField()), 0)
    days_30 = Coalesce(Subquery(act.filter(user=OuterRef("pk"), date__gte=d30).order_by().values("user")
                                .annotate(c=Count("id")).values("c"), output_field=IntegerField()), 0)
    top = (users.annotate(days=days_30, checkins=checkins_30).filter(days__gt=0)
           .order_by("-days", "-checkins")[:6])

    return {
        "today": today.isoformat(), "timezone": timezone.get_current_timezone_name(),
        "users": {"total": total, "week": users.filter(date_joined__gte=_midnight(d7)).count(),
                  "telegram": TelegramLink.objects.count(), "habits": with_habits, "mau": mau},
        "signups": _metric(r_today, User.objects, "date_joined"),
        "logins": {**_metric(r_today, LoginEvent.objects, "created_at"),
                   "people": _count(LoginEvent.objects, "created_at", r_today.start, now, "user")},
        "visitors": {**_metric(r_today, PageView.objects, "created_at", "visitor"),
                     "new": Visitor.objects.filter(first_seen__gte=r_today.start).count()},
        "bot": {"total": subs_total, "today": subs.filter(first_seen__gte=r_today.start).count(),
                "can_message": can_message, "blocked": subs.filter(blocked=True).count()},
        "dau": {"value": dau, "prev": dau_yday},
        "bars": {"keys": r14.keys, "series": [
            {"key": "active", "label": "Active users", "data": _series(act, "date", r14, "user")},
            {"key": "signups", "label": "New accounts", "data": _series(User.objects, "date_joined", r14)},
            {"key": "visitors", "label": "Website visitors", "data": _series(PageView.objects, "created_at", r14, "visitor")},
            {"key": "bot", "label": "Bot visitors", "data": _series(subs, "first_seen", r14)},
        ]},
        "rings": [
            {"label": "Bot → account", "pct": _pct(subs_account, subs_total), "badge": "all time",
             "text": f"{subs_account} of {subs_total} bot visitors", "tab": "bot"},
            {"label": "Website → account", "pct": _pct(v30_conv, v30_n), "badge": "30 days",
             "text": f"{v30_conv} of {v30_n} new visitors", "tab": "analytics"},
            {"label": "Active this week", "pct": _pct(wau, total), "badge": "7 days",
             "text": f"{wau} of {total} users", "tab": "users"},
            {"label": "Stickiness", "pct": _pct(dau, mau), "badge": "today",
             "text": f"{dau} today of {mau} monthly active", "tab": "analytics"},
            {"label": "Have habits", "pct": _pct(with_habits, total), "badge": "now",
             "text": f"{with_habits} of {total} users", "tab": "users"},
            {"label": "Reachable by the bot", "pct": _pct(can_message, subs_total), "badge": "now",
             "text": f"{can_message} of {subs_total} can get messages", "tab": "bot"},
        ],
        "newest_users": [_user_row(u) for u in _users_qs().order_by("-date_joined")[:6]],
        "newest_subs": [_sub_row(s) for s in subs.select_related("user")[:6]],
        "top_users": [{"id": u.pk, "username": u.username, "name": u.first_name, "days": u.days,
                       "checkins": u.checkins} for u in top],
    }


# ---------- Users tab ----------

def _users_qs():
    def count(model, fk, **flt):
        q = model.objects.filter(**{fk: OuterRef("pk")}, **flt).order_by().values(fk).annotate(c=Count("id")).values("c")
        return Coalesce(Subquery(q, output_field=IntegerField()), 0)

    d30 = timezone.localdate() - timedelta(days=29)
    signup = LoginEvent.objects.filter(user=OuterRef("pk"), method__in=SIGNUP_METHODS).values("method")[:1]
    return User.objects.annotate(
        habits_n=count(Habit, "user", archived=False),
        checkins_n=count(HabitLog, "habit__user"),
        days_30=count(UserActivity, "user", date__gte=d30),
        last_active=Subquery(UserActivity.objects.filter(user=OuterRef("pk")).order_by("-date").values("date")[:1]),
        signup_method=Subquery(signup),
        tg_username=F("telegram__telegram_username"),
        tg_id=F("telegram__telegram_id"),
    )


def _iso(v):
    return v.isoformat() if v else None


def _user_row(u):
    return {"id": u.pk, "username": u.username, "name": u.first_name, "joined": _iso(u.date_joined),
            "last_active": _iso(u.last_active), "days_30": u.days_30, "habits": u.habits_n,
            "checkins": u.checkins_n, "telegram": u.tg_username or (str(u.tg_id) if u.tg_id else ""),
            "has_telegram": u.tg_id is not None, "signup": u.signup_method or "",
            "staff": u.is_staff, "active": u.is_active}


USER_SORTS = {"joined": "-date_joined", "active": F("last_active").desc(nulls_last=True),
              "checkins": "-checkins_n", "habits": "-habits_n", "days": "-days_30"}


def _user_filter(name):
    week = timezone.localdate() - timedelta(days=6)
    recent = Exists(UserActivity.objects.filter(user=OuterRef("pk"), date__gte=week))
    return {"all": Q(), "active7": Q(recent), "inactive": ~Q(recent), "no_habits": Q(habits_n=0),
            "no_telegram": Q(tg_id__isnull=True), "staff": Q(is_staff=True)}.get(name, Q())


def users_page(q="", flt="all", sort="joined", page=1):
    qs = _users_qs()
    if q:
        cond = Q(username__icontains=q) | Q(first_name__icontains=q) | Q(telegram__telegram_username__icontains=q)
        if q.isdigit():
            cond |= Q(telegram__telegram_id=int(q)) | Q(pk=int(q))
        qs = qs.filter(cond)
    counts = {name: qs.filter(_user_filter(name)).count()
              for name in ("all", "active7", "inactive", "no_habits", "no_telegram", "staff")}
    qs = qs.filter(_user_filter(flt)).order_by(USER_SORTS.get(sort, "-date_joined"), "-pk")
    return _paged(qs, page, _user_row, counts)


def _paged(qs, page, row, counts):
    total = qs.count()
    pages = max(1, -(-total // PAGE_SIZE))
    page = min(max(1, page), pages)
    items = qs[(page - 1) * PAGE_SIZE: page * PAGE_SIZE]
    return {"items": [row(x) for x in items], "page": page, "pages": pages, "total": total, "counts": counts}


# ---------- Bot tab ----------

SUB_FILTERS = {
    "all": Q(),
    "no_account": Q(user__isnull=True),
    "with_account": Q(user__isnull=False),
    "can_message": (Q(started=True) | Q(allows_write=True)) & Q(blocked=False),
    "blocked": Q(blocked=True),
    "bot": Q(source=BotSubscriber.SOURCE_BOT),
    "miniapp": Q(source=BotSubscriber.SOURCE_MINIAPP),
}


def _sub_row(s):
    return {"id": s.pk, "telegram_id": s.telegram_id, "username": s.username,
            "name": " ".join(x for x in (s.first_name, s.last_name) if x), "language": s.language_code,
            "premium": s.is_premium, "source": s.source, "account": s.user.username if s.user else "",
            "account_id": s.user_id, "can_message": s.can_message, "blocked": s.blocked,
            "first_seen": _iso(s.first_seen), "last_seen": _iso(s.last_seen)}


def subscribers_qs(q="", flt="all"):
    qs = BotSubscriber.objects.select_related("user")
    if q:
        cond = (Q(username__icontains=q) | Q(first_name__icontains=q) | Q(last_name__icontains=q)
                | Q(user__username__icontains=q))
        if q.isdigit():
            cond |= Q(telegram_id=int(q))
        qs = qs.filter(cond)
    return qs, qs.filter(SUB_FILTERS.get(flt, Q()))


def subscribers_page(q="", flt="all", page=1):
    base, qs = subscribers_qs(q, flt)
    counts = {name: base.filter(cond).count() for name, cond in SUB_FILTERS.items()}
    langs = Counter(l or "?" for l in base.values_list("language_code", flat=True))
    data = _paged(qs.order_by("-first_seen"), page, _sub_row, counts)
    data["languages"] = [{"label": k, "value": v} for k, v in langs.most_common(6)]
    return data
