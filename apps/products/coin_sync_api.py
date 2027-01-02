"""Private, explicitly paired collection API. No browser/session authentication."""
import hashlib
import json
import secrets
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core import signing
from django.core.exceptions import RequestDataTooBig
from django.core.management import call_command, CommandError
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.debug import sensitive_variables

from .coin_backup import require
from .coin_sync_diagnostics import diagnose
from .management.commands.apply_coin_sync import validate
from .management.commands.export_coin_collection import export_rows
from .management.commands.prepare_coin_uuids import digest
from .management.commands.preview_coin_merge import unique_keys
from .models import CoinSpecimen

SALT = "mooneta.sync.preview.v1"
LIMIT = 2_000_000


def private_dir():
    configured = getattr(settings, "MOONETA_SYNC_HOME", "")
    return Path(configured) if configured else Path.home() / ".mooneta-sync"


def token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def snapshot(user):
    return dict(format="mooneta-specimen-snapshot-v1", snapshot_id=str(uuid4()),
                created_at=timezone.now(), specimens=list(export_rows(CoinSpecimen.objects.filter(owner=user))))


def execute(user, side, package, apply=False, root=None):
    options = dict(username=user.get_username(), side=side)
    validate(package, options)
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "package.json"
        path.write_text(json.dumps(package), encoding="utf-8")
        output = StringIO()
        if apply:
            backups = root / "backups"
            backups.mkdir(mode=0o700, parents=True, exist_ok=True)
            backup = backups / f"before-{side}-{uuid4()}.zip"
            options.update(apply=True, confirm=digest(package), backup_before=backup)
        call_command("apply_coin_sync", package=path, stdout=output, **options)
        return dict(updated=len(package["updates"]), added=len(package["incoming"]),
                    deferred=len(package["deferred"]), checksum=digest(package),
                    repeated="Пакет уже применён" in output.getvalue(),
                    backup=backup.name if apply and backup.exists() else None)


def reply(**data):
    return JsonResponse(dict(protocol=1, **data))


@csrf_exempt
@never_cache
@sensitive_variables()
def endpoint(request):
    if request.method != "POST" or not request.is_secure() or request.content_type != "application/json":
        return JsonResponse({"error": "Требуется POST JSON по HTTPS."}, status=400)
    try:
        if len(request.body) > LIMIT:
            raise RequestDataTooBig
        result = diagnose(request, private_dir)
        if result is not None:
            return reply(diagnostic=result)
    except RequestDataTooBig:
        return JsonResponse({"error": "Пакет больше 2 МБ."}, status=413)
    try:
        auth = json.loads((private_dir() / "device.json").read_text(encoding="utf-8"))
        token = request.headers.get("X-Mooneta-Key", "")
        if len(token) != 64 or not secrets.compare_digest(auth["hash"], token_hash(token)):
            raise ValueError
        user = get_user_model().objects.get(pk=auth["user"], is_active=True, username=auth["username"])
    except (RuntimeError, OSError, KeyError, ValueError, TypeError, get_user_model().DoesNotExist):
        return JsonResponse({"error": "Проверьте ключ устройства."}, status=403)
    try:
        data = json.loads(request.body, object_pairs_hook=unique_keys)
        action = data["action"]
        if action in ("training_index", "training_batch"):
            from .euro_training_sync import api
            return reply(**api(user, data))
        if action.startswith("mirror_"):
            from .coin_mirror import api
            return reply(**api(user, private_dir(), data, auth["hash"]))
        if action == "quality465":
            require(user.is_superuser and data["username"] == user.get_username(), "Нужен ключ администратора Beget.")
            from .quality_compare import page
            return reply(batch=page(data["section"], data["cursor"]))
        if action == "catalog_check":
            from .coin_sync_catalog import inspect
            require(data["username"] == user.get_username(), "Другой владелец коллекции.")
            return reply(problems=inspect(data["issues"], data["scopes"]))
        if action == "helper_index":
            from .coin_sync_helpers import index
            require(data["username"] == user.get_username(), "Другой владелец помощников.")
            return reply(helpers=index(user))
        if action.startswith("wish_"):
            from .coin_sync_wishes import api
            return reply(**api(user, private_dir(), data, auth["hash"]))
        if action.startswith("photo_"):
            from .coin_sync_photos import api
            return reply(**api(user, private_dir(), data, auth["hash"]))
        if action == "snapshot":
            return reply(username=user.get_username(), snapshot=snapshot(user))
        require(action in ("check", "apply"), "Неизвестная операция.")
        package = data["package"]
        binding = [user.pk, auth["hash"], digest(package)]
        if action == "check":
            result = execute(user, "server", package)
            return reply(result=result, ticket=signing.dumps(binding, salt=SALT))
        require(signing.loads(data["ticket"], salt=SALT, max_age=600) == binding,
                "Пакет изменился после проверки.")
        return reply(result=execute(user, "server", package, True, private_dir()))
    except signing.BadSignature:
        return JsonResponse({"error": "Повторите проверку пакета."}, status=409)
    except CommandError as error:
        return JsonResponse({"error": str(error)[:500]}, status=409)
    except (KeyError, TypeError, ValueError, AttributeError, RecursionError):
        return JsonResponse({"error": "Некорректный запрос."}, status=400)
    except OSError:
        return JsonResponse({"error": "Проверьте доступ к каталогу резервных копий."}, status=503)
