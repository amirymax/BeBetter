from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.response import Response
from django.utils.translation import gettext as _

from .capture import _valid_tz
from .models import INTERVALS, ReminderSettings


class ReminderSettingsSerializer(serializers.ModelSerializer):
    interval_hours = serializers.ChoiceField(choices=INTERVALS, required=False)
    start_hour = serializers.IntegerField(min_value=0, max_value=23, required=False)
    end_hour = serializers.IntegerField(min_value=0, max_value=23, required=False)
    timezone = serializers.CharField(max_length=64, required=False, allow_blank=True)
    telegram_connected = serializers.SerializerMethodField()

    class Meta:
        model = ReminderSettings
        fields = ["enabled", "interval_hours", "start_hour", "end_hour", "timezone", "telegram_connected"]

    def get_telegram_connected(self, rs):
        return hasattr(rs.user, "telegram")

    def validate_timezone(self, value):
        if value and not _valid_tz(value):
            raise serializers.ValidationError(_("Unknown time zone."))
        return value

    def validate(self, attrs):
        start = attrs.get("start_hour", self.instance.start_hour)
        end = attrs.get("end_hour", self.instance.end_hour)
        if start > end:
            raise serializers.ValidationError({"end_hour": [_("Must not be earlier than the start hour.")]})
        return attrs


@api_view(["GET", "PATCH"])
def reminder_settings(request):
    rs, _created = ReminderSettings.objects.get_or_create(user=request.user)
    if request.method == "PATCH":
        data = ReminderSettingsSerializer(rs, data=request.data, partial=True)
        data.is_valid(raise_exception=True)
        data.save()
    return Response(ReminderSettingsSerializer(rs).data)
