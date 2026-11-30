from django.db import migrations


def backfill(apps, schema_editor):
    """Everyone who already pressed Start (linked accounts and past verifications) joins the mailing list."""
    BotSubscriber = apps.get_model("tgauth", "BotSubscriber")
    TelegramLink = apps.get_model("tgauth", "TelegramLink")
    Verification = apps.get_model("tgauth", "Verification")

    for link in TelegramLink.objects.all():
        BotSubscriber.objects.get_or_create(
            telegram_id=link.telegram_id,
            defaults={"username": link.telegram_username, "source": "bot", "started": True, "user_id": link.user_id},
        )
    for v in Verification.objects.exclude(telegram_id=None):
        BotSubscriber.objects.get_or_create(
            telegram_id=v.telegram_id,
            defaults={"username": v.telegram_username, "source": "bot", "started": True},
        )


class Migration(migrations.Migration):
    dependencies = [("tgauth", "0003_botsubscriber")]
    operations = [migrations.RunPython(backfill, migrations.RunPython.noop)]
