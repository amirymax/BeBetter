from rest_framework import serializers
from django.conf import settings
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from django.utils.translation import gettext as _

from .capture import _valid_tz
from .models import INTERVALS, PushSubscription, ReminderSettings
from .push import push_available, send_push


class ReminderSettingsSerializer(serializers.ModelSerializer):
    interval_hours = serializers.ChoiceField(choices=INTERVALS, required=False)
    start_hour = serializers.IntegerField(min_value=0, max_value=23, required=False)
    end_hour = serializers.IntegerField(min_value=0, max_value=23, required=False)
    timezone = serializers.CharField(max_length=64, required=False, allow_blank=True)
    telegram_connected = serializers.SerializerMethodField()
    push_available = serializers.SerializerMethodField()
    push_devices = serializers.SerializerMethodField()

    class Meta:
        model = ReminderSettings
        fields = ["enabled", "push_enabled", "interval_hours", "start_hour", "end_hour", "timezone",
                  "telegram_connected", "push_available", "push_devices"]

    def get_telegram_connected(self, rs):
        return hasattr(rs.user, "telegram")

    def get_push_available(self, rs):
        return push_available()

    def get_push_devices(self, rs):
        return rs.user.push_subscriptions.count()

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


# --- Web Push ---------------------------------------------------------------------

@api_view(["GET"])
@permission_classes([AllowAny])
def push_key(request):
    """The VAPID public key for PushManager.subscribe({applicationServerKey})."""
    return Response({"public_key": settings.VAPID_PUBLIC_KEY or None})


class SubscribeSerializer(serializers.Serializer):
    endpoint = serializers.URLField(max_length=1000)
    keys = serializers.DictField(child=serializers.CharField(max_length=200))

    def validate_endpoint(self, value):
        if not value.startswith("https://"):
            raise serializers.ValidationError("https endpoint required")
        return value

    def validate_keys(self, value):
        if not value.get("p256dh") or not value.get("auth"):
            raise serializers.ValidationError("p256dh and auth are required")
        return value


@api_view(["POST"])
def push_subscribe(request):
    """Body: PushSubscription.toJSON() → {endpoint, keys: {p256dh, auth}}. Idempotent; re-assigns the device."""
    data = SubscribeSerializer(data=request.data)
    data.is_valid(raise_exception=True)
    v = data.validated_data
    sub, created = PushSubscription.objects.update_or_create(
        endpoint=v["endpoint"],
        defaults={"user": request.user, "p256dh": v["keys"]["p256dh"], "auth": v["keys"]["auth"],
                  "user_agent": request.headers.get("User-Agent", "")[:300]},
    )
    if created and PushSubscription.objects.filter(user=request.user).count() > 10:
        # keep the 10 newest devices
        old = PushSubscription.objects.filter(user=request.user).order_by("-created_at")[10:]
        PushSubscription.objects.filter(pk__in=[s.pk for s in old]).delete()
    return Response(status=status.HTTP_201_CREATED if created else status.HTTP_200_OK)


@api_view(["POST"])
def push_unsubscribe(request):
    """Body: {endpoint}. Call on logout and when the user turns notifications off on this device."""
    PushSubscription.objects.filter(user=request.user, endpoint=request.data.get("endpoint", "")).delete()
    return Response(status=status.HTTP_204_NO_CONTENT)


@api_view(["POST"])
def push_test(request):
    """Sends a test notification to all of the user's devices. Returns {sent}."""
    sent = sum(send_push(sub, "BeBetter", _("Notifications are working 🎉"), tag="bebetter-test")
               for sub in PushSubscription.objects.filter(user=request.user))
    return Response({"sent": sent})
