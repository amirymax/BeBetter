"""Validate Telegram Mini App initData (https://core.telegram.org/bots/webapps#validating-data-received-via-the-mini-app)."""
import hashlib
import hmac
import json
import time
from urllib.parse import parse_qsl

MAX_AGE_SECONDS = 24 * 3600


class InvalidInitData(Exception):
    pass


def validate(init_data: str, bot_token: str, max_age: int = MAX_AGE_SECONDS, now: float | None = None) -> dict:
    """Returns the parsed fields (with "user" decoded) or raises InvalidInitData."""
    if not init_data or not bot_token:
        raise InvalidInitData("missing")
    try:
        fields = dict(parse_qsl(init_data, keep_blank_values=True, strict_parsing=True))
    except ValueError:
        raise InvalidInitData("malformed")
    received = fields.pop("hash", None)
    if not received:
        raise InvalidInitData("no hash")

    check_string = "\n".join(f"{k}={v}" for k, v in sorted(fields.items()))
    secret = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
    expected = hmac.new(secret, check_string.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, received):
        raise InvalidInitData("bad signature")

    try:
        auth_date = int(fields.get("auth_date", "0"))
    except ValueError:
        raise InvalidInitData("bad auth_date")
    if (now or time.time()) - auth_date > max_age:
        raise InvalidInitData("expired")

    try:
        fields["user"] = json.loads(fields.get("user", ""))
    except ValueError:
        raise InvalidInitData("no user")
    if not isinstance(fields["user"], dict) or not isinstance(fields["user"].get("id"), int):
        raise InvalidInitData("no user")
    return fields


def sign(fields: dict, bot_token: str) -> str:
    """Builds a valid initData string (used by tests)."""
    from urllib.parse import urlencode

    fields = {k: (json.dumps(v) if isinstance(v, dict) else str(v)) for k, v in fields.items()}
    check_string = "\n".join(f"{k}={v}" for k, v in sorted(fields.items()))
    secret = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
    fields["hash"] = hmac.new(secret, check_string.encode(), hashlib.sha256).hexdigest()
    return urlencode(fields)
