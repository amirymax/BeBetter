from django.core.management.base import BaseCommand

from reminders.sender import send_due


class Command(BaseCommand):
    help = "Send the habit reminders that are due now (run every ~10 minutes by a systemd timer)."

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true", help="Only report who would get a reminder.")

    def handle(self, *args, dry_run, **opts):
        stats = send_due(dry_run=dry_run)
        if any(stats.values()):
            self.stdout.write(" ".join(f"{k}={v}" for k, v in stats.items()))
