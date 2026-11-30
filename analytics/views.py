from django.contrib import admin
from django.contrib.admin.views.decorators import staff_member_required
from django.shortcuts import render

from .stats import dashboard


@staff_member_required
def stats_view(request):
    context = {**admin.site.each_context(request), "title": "Statistics", **dashboard()}
    return render(request, "analytics/stats.html", context)
