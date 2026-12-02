from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.contrib.admin.views.decorators import staff_member_required
from django.http import Http404, JsonResponse
from django.shortcuts import render
from django.utils import timezone

from tgauth.export import subscribers_csv

from . import panel


def _activate_tz(request):
    """Count days in the admin's own time zone (sent by the panel page)."""
    try:
        timezone.activate(ZoneInfo(request.GET.get("tz") or "UTC"))
    except (ZoneInfoNotFoundError, ValueError):
        timezone.activate(ZoneInfo("UTC"))


def _int(value, default=1):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


@staff_member_required
def panel_page(request):
    return render(request, "analytics/panel.html", {"name": request.user.first_name or request.user.username})


@staff_member_required
def panel_api(request, section):
    _activate_tz(request)
    try:
        return _panel_data(request, section)
    finally:
        timezone.deactivate()  # don't leak the admin's zone into later requests on this worker


def _panel_data(request, section):
    g = request.GET
    q = (g.get("q") or "").strip()[:100]
    if section == "summary":
        data = panel.summary()
    elif section == "analytics":
        period = g.get("period")
        data = panel.analytics(period if period in panel.PERIODS else "30d")
    elif section == "users":
        data = panel.users_page(q, g.get("filter", "all"), g.get("sort", "joined"), _int(g.get("page")))
    elif section == "subscribers":
        data = panel.subscribers_page(q, g.get("filter", "all"), _int(g.get("page")))
    else:
        raise Http404
    return JsonResponse(data, json_dumps_params={"ensure_ascii": False})


@staff_member_required
def subscribers_export(request):
    _, qs = panel.subscribers_qs((request.GET.get("q") or "").strip()[:100], request.GET.get("filter", "all"))
    return subscribers_csv(qs.order_by("-first_seen"))
