"""JSON API for authentication and the current user (used by the new frontend)."""
from django.contrib.auth import authenticate
from django.contrib.auth.models import User
from django.db import transaction
from django.db.models import Q
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers, status
from rest_framework.authtoken.models import Token
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from analytics.models import LoginEvent
from analytics.tracking import record_login
from django.utils.translation import gettext as _

def normalize_username(value) -> str:
    """Usernames are case-insensitive: always stored and looked up in lowercase ("Amiri" == "amiri")."""
    return str(value or "").strip().lower()


class UserSerializer(serializers.ModelSerializer):
    telegram_username = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = ["id", "username", "first_name", "telegram_username"]

    def get_telegram_username(self, user):
        link = getattr(user, "telegram", None)
        return link.telegram_username if link else None


def _check_password(password, user=None):
    try:
        validate_password(password, user=user)
    except DjangoValidationError as exc:
        raise serializers.ValidationError(list(exc.messages))
    return password


class RegisterSerializer(serializers.Serializer):
    first_name = serializers.CharField(max_length=150, required=False, allow_blank=True, default="")
    username = serializers.CharField(max_length=150)
    password = serializers.CharField(write_only=True)

    def validate_username(self, value):
        value = normalize_username(value)
        User.username_validator(value)
        if User.objects.filter(username__iexact=value).exists():
            raise serializers.ValidationError(_("This username is already taken."))
        return value

    def validate(self, attrs):
        user = User(username=attrs["username"], first_name=attrs.get("first_name", ""))
        try:
            _check_password(attrs["password"], user)
        except serializers.ValidationError as exc:
            raise serializers.ValidationError({"password": exc.detail})
        return attrs


class UpdateMeSerializer(serializers.Serializer):
    first_name = serializers.CharField(max_length=150, required=False, allow_blank=True)
    username = serializers.CharField(max_length=150, required=False)
    password = serializers.CharField(write_only=True, required=False)

    def validate_username(self, value):
        value = normalize_username(value)
        User.username_validator(value)
        if User.objects.filter(username__iexact=value).exclude(pk=self.instance.pk).exists():
            raise serializers.ValidationError(_("This username is already taken."))
        return value

    def validate_password(self, value):
        return _check_password(value, self.instance)


def _auth_response(user, status_code=status.HTTP_200_OK):
    token, _ = Token.objects.get_or_create(user=user)
    return Response({"token": token.key, "user": UserSerializer(user).data}, status=status_code)


@api_view(["POST"])
@permission_classes([AllowAny])
def login(request):
    user = authenticate(
        request,
        username=normalize_username(request.data.get("username", "")),
        password=request.data.get("password", ""),
    )
    if user is None:
        return Response({"detail": _("Wrong username or password.")}, status=status.HTTP_400_BAD_REQUEST)
    record_login(user, LoginEvent.PASSWORD)
    return _auth_response(user)


@api_view(["POST"])
def logout(request):
    Token.objects.filter(user=request.user).delete()  # one token per user: this logs out every device
    request.user.push_subscriptions.all().delete()      # so no device keeps getting notifications
    return Response(status=status.HTTP_204_NO_CONTENT)


def _delete_account(user, unsubscribe):
    """Deletes the account and everything linked to it (habits, logs, logins, Telegram link...).
    The bot mailing-list entry stays unless `unsubscribe`; website visit records are always removed."""
    from analytics.models import Visitor
    from tgauth.models import BotSubscriber

    with transaction.atomic():
        if unsubscribe:
            tg_id = getattr(getattr(user, "telegram", None), "telegram_id", None)
            BotSubscriber.objects.filter(Q(user=user) | Q(telegram_id=tg_id)).delete()
        Visitor.objects.filter(user=user).delete()
        user.delete()


@api_view(["GET", "PATCH", "DELETE"])
def me(request):
    user = request.user

    if request.method == "PATCH":
        data = UpdateMeSerializer(user, data=request.data, partial=True)
        data.is_valid(raise_exception=True)
        for field in ("first_name", "username"):
            if field in data.validated_data:
                setattr(user, field, data.validated_data[field])
        if "password" in data.validated_data:
            user.set_password(data.validated_data["password"])
        user.save()

    elif request.method == "DELETE":
        if not user.check_password(request.data.get("password", "")):
            return Response({"password": [_("Wrong password.")]}, status=status.HTTP_400_BAD_REQUEST)
        _delete_account(user, unsubscribe=request.data.get("unsubscribe") is True)
        return Response(status=status.HTTP_204_NO_CONTENT)

    return Response(UserSerializer(user).data)
