"""One Windows generic credential per local installation and owner pair."""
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
                                     CredentialBlob=key.encode("ascii"),
                                     Persist=win32cred.CRED_PERSIST_LOCAL_MACHINE), 0)
        else:
            return win32cred.CredRead(name, kind, 0)["CredentialBlob"].decode("ascii")
    except Exception as exc:
        if getattr(exc, "winerror", None) == 1168 and action != "write":
            return None
        raise CommandError("Ошибка диспетчера учётных данных Windows. Проверьте доступ.") from None


def last_check():
    try:
        stamp = (settings.MOONETA_SYNC_CLIENT_DIR / "baseline.json").stat().st_mtime
        return datetime.fromtimestamp(stamp, timezone.get_default_timezone()).strftime("%d.%m.%Y %H:%M")
    except OSError:
        return ""
