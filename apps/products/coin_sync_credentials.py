"""One Windows generic credential per local installation and owner pair."""
import re
from datetime import datetime

from django.conf import settings
from django.core.management import CommandError
from django.utils import timezone

from .management.commands.prepare_coin_uuids import digest

try:
    import win32cred
except ImportError:
    win32cred = None


def target(user, users):
    identity = [str(settings.MOONETA_SYNC_CLIENT_DIR.resolve()), user.pk, users]
    return "MOONeta:mooneta.ru:sync:" + digest(identity)


def credential(name, action="read", key=None):
    if win32cred is None:
        raise CommandError("Хранилище Windows недоступно. Введите ключ без сохранения.")
    kind = win32cred.CRED_TYPE_GENERIC
    try:
        if action == "forget":
            win32cred.CredDelete(name, kind, 0)
        elif action == "write":
            win32cred.CredWrite(dict(Type=kind, TargetName=name, UserName="mooneta.ru",
                                     CredentialBlob=key,
                                     Persist=win32cred.CRED_PERSIST_LOCAL_MACHINE), 0)
        else:
            # pywin32 accepts Unicode on write but returns raw WCHAR bytes on read.
            blob = win32cred.CredRead(name, kind, 0)["CredentialBlob"]
            if isinstance(blob, bytes):
                blob = blob.decode("ascii" if len(blob) == 64 else "utf-16-le")
            if not isinstance(blob, str) or not re.fullmatch("[0-9a-f]{64}", blob):
                raise ValueError()
            return blob
    except Exception as exc:
        if getattr(exc, "winerror", None) == 1168 and action != "write":
            return None
        operation = {"write": "CredWrite", "forget": "CredDelete"}.get(action, "CredRead")
        code = getattr(exc, "winerror", None)
        detail = f"WinError {code}" if isinstance(code, int) else type(exc).__name__
        raise CommandError(f"Диспетчер учётных данных Windows · {operation} · {detail}") from None


def last_check():
    try:
        stamp = (settings.MOONETA_SYNC_CLIENT_DIR / "baseline.json").stat().st_mtime
        return datetime.fromtimestamp(stamp, timezone.get_default_timezone()).strftime("%d.%m.%Y %H:%M")
    except OSError:
        return ""
