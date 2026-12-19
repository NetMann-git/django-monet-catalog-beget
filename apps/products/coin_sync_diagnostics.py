"""Short-lived, server-authorized transport test. Never uses the device token."""
import json
import secrets
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core import signing
from django.db import DatabaseError
from django.utils.crypto import salted_hmac

SALT = "mooneta.sync.diagnostics.v1"


def marker(nonce, name, value):
    return salted_hmac(f"{SALT}.{nonce}.{name}", value, algorithm="sha256").hexdigest()


def inspect_device(directory):
    try:
        path = Path(directory) / "device.json"
        record = json.loads(path.read_text(encoding="utf-8"))
        if (type(record["user"]) is not int or not isinstance(record["username"], str)
                or not isinstance(record["hash"], str) or len(record["hash"]) != 64
                or any(c not in "0123456789abcdef" for c in record["hash"])):
            return "invalid", None
        return "ok", record
    except FileNotFoundError:
        return "missing", None
    except PermissionError:
        return "denied", None
    except OSError:
        return "unreadable", None
    except (ValueError, KeyError, TypeError):
        return "invalid", None


def account(record):
    if not record:
        return "unchecked"
    try:
        model = get_user_model()
        user = model.objects.filter(pk=record["user"]).first()
    except DatabaseError:
        return "database_error"
    if user is None:
        return "missing"
    if not user.is_active:
        return "inactive"
    if user.get_username() != record["username"]:
        return "login_changed"
    return "ok"


def markers(nonce, directory, record):
    return {
        "path": marker(nonce, "path", str(directory)),
        "device": marker(nonce, "device", json.dumps(record, sort_keys=True)) if record else None,
    }


def challenge(directory, record, probe):
    nonce = secrets.token_hex(16)
    return signing.dumps(dict(nonce=nonce, header=marker(nonce, "header", probe),
                              **markers(nonce, directory, record)), salt=SALT)


def diagnose(request, get_directory):
    # Only a management command with this installation's signing key can
    # request detailed checks. A probe cannot authorize any sync operation.
    if not request.body or len(request.body) > 4096:
        return None
    try:
        body = json.loads(request.body)
        if body["action"] != "diagnose":
            return None
        data = signing.loads(body["challenge"], salt=SALT, max_age=90)
        nonce = data["nonce"]
    except (signing.BadSignature, KeyError, ValueError, TypeError, AttributeError, RecursionError):
        return None
    token = request.headers.get("X-Mooneta-Key", "")
    header = "missing" if not token else "changed"
    if token and secrets.compare_digest(marker(nonce, "header", token), data["header"]):
        header = "ok"
    try:
        directory = get_directory()
    except (RuntimeError, OSError):
        return dict(header=header, path="unknown", file="unchecked", device="unchecked", user="unchecked")
    status, record = inspect_device(directory)
    actual = markers(nonce, directory, record)
    same = "unchecked"
    if record and data["device"]:
        same = "ok" if secrets.compare_digest(actual["device"], data["device"]) else "different"
    return dict(header=header, path="ok" if actual["path"] == data["path"] else "different",
                file=status, device=same, user=account(record))
