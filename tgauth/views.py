import hmac
import json
import logging
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.hashers import make_password
from django.contrib.auth.models import User
from django.db import IntegrityError, transaction
from django.http import HttpResponse, HttpResponseForbidden
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST
from rest_framework import serializers, status
from rest_framework.authtoken.models import Token
from rest_framework.decorators import api_view, permission_classes, throttle_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from accounts.api import RegisterSerializer, UserSerializer, _check_password, normalize_username
from accounts.models import UserProfile
from analytics.models import LoginEvent
from analytics.tracking import record_login

from . import initdata
from .bot import handle_update
from .models import BotSubscriber, TelegramLink, Verification
from .telegram import deep_link
from .throttles import RealIPScopedThrottle
from django.utils.translation import get_language_from_request
from django.utils.translation import gettext as _

log = logging.getLogger(__name__)


def _lang(request):
    return get_language_from_request(request) or settings.LANGUAGE_CODE


def _cleanup():
    Verification.objects.filter(created_at__lt=timezone.now() - timedelta(days=1)).delete()


def _start_response(v: Verification):
    return Response(
        {
            "key": v.key,
            "telegram_url": deep_link(v.key),
            "bot_username": settings.TELEGRAM_BOT_USERNAME,
            "expires_at": v.expires_at,
        },
        status=status.HTTP_202_ACCEPTED,
    )


def _auth_payload(user):
    token, _ = Token.objects.get_or_create(user=user)
    return {"token": token.key, "user": UserSerializer(user).data}


# --- sign up ----------------------------------------------------------------

@api_view(["POST"])
@permission_classes([AllowAny])
@throttle_classes([RealIPScopedThrottle])
def register(request):
    """Step 1 of sign-up: validate the form and hand out a Telegram deep link."""
    data = RegisterSerializer(data=request.data)
    data.is_valid(raise_exception=True)
    _cleanup()
    v = Verification.objects.create(
        purpose=Verification.SIGNUP,
        first_name=data.validated_data["first_name"],
        username=data.validated_data["username"],
        password_hash=make_password(data.validated_data["password"]),
        language=_lang(request),
    )
    return _start_response(v)


register.cls.throttle_scope = "tg_start"


# --- password reset ---------------------------------------------------------

@api_view(["POST"])
@permission_classes([AllowAny])
@throttle_classes([RealIPScopedThrottle])
def password_reset(request):
    """Step 1 of reset: always answers the same way, so it doesn't reveal which usernames exist."""
    username = normalize_username(request.data.get("username", ""))
    if not username:
        return Response({"username": [_("This field is required.")]}, status=status.HTTP_400_BAD_REQUEST)
    _cleanup()
    user = User.objects.filter(username__iexact=username).first()
    v = Verification.objects.create(purpose=Verification.RESET, username=username, user=user, language=_lang(request))
    return _start_response(v)


password_reset.cls.throttle_scope = "tg_start"


class ResetConfirmSerializer(serializers.Serializer):
    key = serializers.CharField()
    password = serializers.CharField(write_only=True)


@api_view(["POST"])
@permission_classes([AllowAny])
def password_reset_confirm(request):
    data = ResetConfirmSerializer(data=request.data)
    data.is_valid(raise_exception=True)
    with transaction.atomic():
        v = (
            Verification.objects.select_for_update()
            .filter(key=data.validated_data["key"], purpose=Verification.RESET)
            .select_related("user")
            .first()
        )
        if v is None or v.status != Verification.VERIFIED or v.user is None:
            return Response({"detail": _("This reset link is not confirmed in Telegram.")}, status=status.HTTP_400_BAD_REQUEST)
        if v.is_expired():
            return Response({"detail": _("This reset link has expired. Please start again.")}, status=status.HTTP_400_BAD_REQUEST)
        user = v.user
        try:
            _check_password(data.validated_data["password"], user)
        except serializers.ValidationError as exc:
            return Response({"password": exc.detail}, status=status.HTTP_400_BAD_REQUEST)
        user.set_password(data.validated_data["password"])
        user.save()
        Token.objects.filter(user=user).delete()  # log out everywhere
        v.status = Verification.USED
        v.save()
    record_login(user, LoginEvent.RESET)
    return Response(_auth_payload(user))


# --- status polling ---------------------------------------------------------

@api_view(["GET"])
@permission_classes([AllowAny])
def verification_status(request, key):
    """
    The site polls this every ~2s after opening the bot link.
    status: pending | verified | rejected | expired | used
    For a verified sign-up this call creates the account and returns {token, user} (once).
    """
    with transaction.atomic():
        v = Verification.objects.select_for_update().filter(key=key).first()
        if v is None:
            return Response({"detail": _("Not found.")}, status=status.HTTP_404_NOT_FOUND)

        body = {"purpose": v.purpose, "status": v.status, "reason": v.reason or None, "expires_at": v.expires_at}
        if v.is_expired():
            body["status"] = "expired"
            return Response(body)

        if v.purpose == Verification.SIGNUP and v.status == Verification.VERIFIED:
            body.update(_complete_signup(v))
        return Response(body)


def _complete_signup(v: Verification) -> dict:
    if User.objects.filter(username__iexact=v.username).exists():
        v.status, v.reason = Verification.REJECTED, "username_taken"
        v.save()
        return {"status": v.status, "reason": v.reason}
    if TelegramLink.objects.filter(telegram_id=v.telegram_id).exists():
        v.status, v.reason = Verification.REJECTED, "telegram_already_linked"
        v.save()
        return {"status": v.status, "reason": v.reason}
    try:
        with transaction.atomic():
            user = User.objects.create(username=v.username, first_name=v.first_name, password=v.password_hash)
            UserProfile.objects.create(user=user)  # keeps the old pages (rankings, profile) working
            TelegramLink.objects.create(user=user, telegram_id=v.telegram_id, telegram_username=v.telegram_username)
    except IntegrityError:
        v.status, v.reason = Verification.REJECTED, "conflict"
        v.save()
        return {"status": v.status, "reason": v.reason}
    v.status, v.user, v.password_hash = Verification.USED, user, ""
    v.save()
    BotSubscriber.objects.filter(telegram_id=v.telegram_id).update(user=user)
    record_login(user, LoginEvent.SIGNUP_SITE)
    return {"status": "verified", **_auth_payload(user)}


# --- Telegram webhook -------------------------------------------------------

@csrf_exempt
@require_POST
def webhook(request):
    secret = settings.TELEGRAM_WEBHOOK_SECRET
    given = request.headers.get("X-Telegram-Bot-Api-Secret-Token", "")
    if not secret or not hmac.compare_digest(given, secret):
        return HttpResponseForbidden()
    try:
        update = json.loads(request.body)
    except ValueError:
        return HttpResponse(status=400)
    try:
        handle_update(update)
    except Exception:
        log.exception("Telegram update failed")  # answer 200 anyway, or Telegram retries forever
    return HttpResponse("ok")


# --- Telegram Mini App ------------------------------------------------------

@api_view(["POST"])
@permission_classes([AllowAny])
@throttle_classes([RealIPScopedThrottle])
def miniapp_auth(request):
    """
    Called by the frontend when it runs inside Telegram, with Telegram.WebApp.initData.
    - Telegram linked to an account  -> {status: "ok", token, user}
    - not linked, no `signup` given   -> {status: "needs_signup", telegram: {first_name, username}}
    - not linked, `signup` given      -> creates the account (Telegram already proven) -> 201 {status: "ok", token, user}
    """
    try:
        data = initdata.validate(str(request.data.get("init_data", "")), settings.TELEGRAM_BOT_TOKEN)
    except initdata.InvalidInitData:
        return Response({"detail": _("Telegram login data is invalid or expired. Reopen the app.")},
                        status=status.HTTP_401_UNAUTHORIZED)

    tg = data["user"]
    subscriber = BotSubscriber.touch(tg, source=BotSubscriber.SOURCE_MINIAPP, started=False)
    link = TelegramLink.objects.filter(telegram_id=tg["id"]).select_related("user").first()
    if link:
        if tg.get("username", "") != link.telegram_username:
            link.telegram_username = tg.get("username", "")
            link.save(update_fields=["telegram_username"])
        if subscriber and subscriber.user_id != link.user_id:
            BotSubscriber.objects.filter(pk=subscriber.pk).update(user=link.user)
        record_login(link.user, LoginEvent.MINIAPP)
        return Response({"status": "ok", **_auth_payload(link.user)})

    signup = request.data.get("signup")
    if not signup:
        return Response({
            "status": "needs_signup",
            "telegram": {"first_name": tg.get("first_name", ""), "username": tg.get("username", "")},
        })

    form = RegisterSerializer(data=signup)
    form.is_valid(raise_exception=True)
    try:
        with transaction.atomic():
            user = User.objects.create_user(
                username=form.validated_data["username"],
                first_name=form.validated_data["first_name"],
                password=form.validated_data["password"],
            )
            UserProfile.objects.create(user=user)
            TelegramLink.objects.create(user=user, telegram_id=tg["id"], telegram_username=tg.get("username", ""))
    except IntegrityError:
        return Response({"detail": _("This Telegram account or username is already in use.")},
                        status=status.HTTP_400_BAD_REQUEST)
    BotSubscriber.objects.filter(telegram_id=tg["id"]).update(user=user)
    record_login(user, LoginEvent.SIGNUP_MINIAPP)
    return Response({"status": "ok", **_auth_payload(user)}, status=status.HTTP_201_CREATED)


miniapp_auth.cls.throttle_scope = "miniapp"


# --- admin login from the bot (/admin) ------------------------------------------

@never_cache
def admin_telegram_login(request, key):
    """Opens the admin panel for staff using the one-time link the bot sent; no password needed."""
    from django.contrib.auth import login
    from django.shortcuts import redirect

    from .models import AdminLoginToken

    with transaction.atomic():
        token = AdminLoginToken.objects.select_for_update().select_related("user").filter(key=key).first()
        if token is None or not token.is_valid() or not (token.user.is_staff and token.user.is_active):
            return HttpResponse("This login link is invalid, expired or already used. Send /admin to the bot again.",
                                status=403, content_type="text/plain; charset=utf-8")
        token.used_at = timezone.now()
        token.save(update_fields=["used_at"])
    login(request, token.user, backend="django.contrib.auth.backends.ModelBackend")
    return redirect("admin-panel")
