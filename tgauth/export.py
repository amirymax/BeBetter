import csv

from django.http import HttpResponse


def subscribers_csv(queryset):
    """The mailing list as an Excel-friendly UTF-8 CSV download."""
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = 'attachment; filename="bebetter-subscribers.csv"'
    response.write("﻿")
    writer = csv.writer(response)
    writer.writerow(["telegram_id", "username", "first_name", "last_name", "language", "source",
                     "account", "can_message", "first_seen", "last_seen"])
    for s in queryset.select_related("user"):
        writer.writerow([s.telegram_id, s.username, s.first_name, s.last_name, s.language_code, s.source,
                         s.user.username if s.user else "", s.can_message,
                         s.first_seen.isoformat(), s.last_seen.isoformat()])
    return response
