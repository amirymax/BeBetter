from django.contrib.auth.models import User
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.response import Response

from habits.timezones import user_today

from . import scoring
from .models import RankingProfile

TOP = 50


def _name(user) -> str:
    return (user.first_name or "").strip()[:30] or f"#{user.pk}"


@api_view(["GET", "PATCH"])
def ranking(request):
    """
    GET ?period=week|month|all → {period, top[{rank, name, username, points, is_me}], me{rank, points, visible}, participants}.
    Joining makes the first name and username public (the app warns before joining); habits stay private.
    PATCH {visible} → opt in/out, then the same answer.
    Only people who opted in and have points in the period are ranked.
    """
    profile, _ = RankingProfile.objects.get_or_create(user=request.user)
    if request.method == "PATCH":
        visible = serializers.BooleanField().to_internal_value(request.data.get("visible"))
        profile.visible = visible
        profile.save(update_fields=["visible", "updated_at"])

    period = request.query_params.get("period", "week")
    if period not in scoring.PERIODS:
        period = "week"
    today = user_today(request)
    start = scoring.period_start(period, today)

    ids = set(RankingProfile.objects.filter(visible=True, user__is_active=True).values_list("user_id", flat=True))
    scores = {uid: pts for uid, pts in scoring.points(ids, start, today).items() if pts > 0}
    rows = scoring.ranked(scores)
    users = {u.pk: u for u in User.objects.filter(pk__in=[uid for _, uid, _ in rows[:TOP]])}

    me = request.user.pk
    my_points = scores.get(me) if me in scores else scoring.points([me], start, today).get(me, 0)
    my_rank = next((r for r, uid, _ in rows if uid == me), None)
    return Response({
        "period": period,
        "top": [{"rank": r, "name": _name(users[uid]), "username": users[uid].username, "points": pts, "is_me": uid == me}
                for r, uid, pts in rows[:TOP] if uid in users],
        "me": {"rank": my_rank, "points": my_points, "visible": profile.visible},
        "participants": len(rows),
    })
