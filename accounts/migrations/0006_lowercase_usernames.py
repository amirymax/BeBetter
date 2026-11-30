from django.db import migrations


def lowercase_usernames(apps, schema_editor):
    """Usernames are case-insensitive from now on; store existing ones in lowercase.
    If two accounts differ only by case, both are left unchanged (resolve manually in admin)."""
    User = apps.get_model("auth", "User")
    taken = {}
    for user in User.objects.all():
        taken.setdefault(user.username.lower(), []).append(user)
    for lower, users in taken.items():
        if len(users) == 1 and users[0].username != lower:
            users[0].username = lower
            users[0].save(update_fields=["username"])
        elif len(users) > 1:
            print(f"\n  WARNING: usernames differing only by case, not changed: {[u.username for u in users]}")


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0005_remove_userprofile_current_task_and_more"),
        ("auth", "0012_alter_user_first_name_max_length"),
    ]

    operations = [migrations.RunPython(lowercase_usernames, migrations.RunPython.noop)]
