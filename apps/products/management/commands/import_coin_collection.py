from pathlib import Path
from uuid import UUID
from zipfile import BadZipFile

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.products.coin_backup import owner_for, require, write_archive
from apps.products.models import CoinIssue, CoinSpecimen
from apps.products.models.coin import CoinImportReceipt
from .check_coin_merge import load
from .export_coin_collection import export_rows, issue_snapshot
from .export_sync_catalog import catalog_rows
from .prepare_coin_import import FORMAT, check_values
from .prepare_coin_uuids import digest
from .preview_coin_sync import Catalog, signature


def identity(data, opts):
    require(data["format"] == FORMAT and data["side"] == opts["side"]
            and data["username"] == opts["username"], "Не совпадает формат, сторона или логин.")
    a, b = UUID(data["local_snapshot"]), UUID(data["server_snapshot"])
    require(a != b, "Указан один снимок дважды.")
    require(isinstance(data["baseline"], dict) and isinstance(data["incoming"], list),
            "Неверная структура пакета.")
    ids = list(data["baseline"]) + [r["sync_uuid"] for r in data["incoming"]]
    require(len(ids) == len(set(ids)) == data["total"] and
            all(UUID(uid).int and str(UUID(uid)) == uid for uid in ids), "Неверный или повторный UUID.")
    return digest([FORMAT, str(a), str(b), data["side"]])


def current(user):
    qs = CoinSpecimen.objects.select_for_update().filter(owner=user)
    result = {}
    for row in export_rows(qs):
        require(row["sync_uuid"] is not None, "Есть экземпляр без UUID.")
        result[str(row["sync_uuid"])] = digest(row)
    return result


def candidates(data, user):
    require(current(user) == data["baseline"], "Коллекция изменилась. Обновите выгрузки и план.")
    catalog = Catalog(catalog_rows())
    result = []
    for row in data["incoming"]:
        check_values(row)
        uid = UUID(row["sync_uuid"])
        require(not CoinSpecimen.objects.filter(sync_uuid=uid).exists(), f"UUID уже занят: {uid}.")
        pk = row["target_issue_id"]
        match = catalog.find(row["issue"])
        require(match["status"] == "ok" and match["ids"] == [pk], f"Изменился выпуск №{pk}.")
        issue = CoinIssue.objects.select_for_update().get(pk=pk)
        require(signature(issue_snapshot(issue)) == signature(row["issue"]), "Описание выпуска изменилось.")
        obj = CoinSpecimen(owner=user, issue=issue, sync_uuid=uid, **row["values"])
        obj.full_clean()
        for name in ("created_at", "updated_at"):
            stamp = getattr(obj, name)
            require(stamp is not None and timezone.is_aware(stamp), "Неверная дата выгрузки.")
        result.append(obj)
    return result


class Command(BaseCommand):
    help = "Первичное добавление экземпляров. По умолчанию только проверка."
    requires_system_checks = []

    def add_arguments(self, parser):
        parser.add_argument("--username", required=True)
        parser.add_argument("--side", required=True, choices=["local", "server"])
        parser.add_argument("--package", type=Path, required=True)
        parser.add_argument("--apply", action="store_true")
        parser.add_argument("--confirm")
        parser.add_argument("--backup-before", type=Path)

    def handle(self, *args, **opts):
        data = load(opts["package"])
        checksum = digest(data)
        if opts["apply"]:
            require(checksum == opts["confirm"] and opts["backup_before"],
                    "Нужны код подготовки пакета --confirm и новый архив --backup-before.")
        try:
            operation = identity(data, opts)
            with transaction.atomic():
                user = owner_for(opts["username"])
                receipt = CoinImportReceipt.objects.filter(operation=operation).first()
                if receipt:
                    require(receipt.owner_id == user.pk and receipt.checksum == checksum,
                            "Эта операция уже выполнена с другим содержимым или владельцем.")
                    self.stdout.write(f"Пакет уже применён. Ранее добавлено: {receipt.added}. Сейчас добавлено: 0.")
                    return
                rows = candidates(data, user)
                self.stdout.write(f"Код: {checksum}\nСейчас: {len(data['baseline'])}. "
                                  f"Добавить: {len(rows)}. После: {data['total']}.")
                if not opts["apply"] or not rows:
                    self.stdout.write("Без записи.")
                    return
                write_archive(opts["backup_before"], user)
                for obj in rows:
                    # Preserve original technical dates without calling auto_now.
                    obj.save_base(raw=True, force_insert=True)
                expected = dict(data["baseline"])
                for obj, row in zip(rows, data["incoming"]):
                    expected[row["sync_uuid"]] = digest(dict(
                        id=obj.pk, sync_uuid=row["sync_uuid"], issue=issue_snapshot(obj.issue),
                        values=row["values"], photos=[]))
                require(current(user) == expected, "Итог не совпал с пакетом. Отмена изменений.")
                CoinImportReceipt.objects.create(owner=user, operation=operation,
                                                 checksum=checksum, added=len(rows))
        except (KeyError, ValueError, TypeError, AttributeError, ValidationError, IntegrityError,
                CoinIssue.DoesNotExist, OSError, BadZipFile) as exc:
            raise CommandError(f"Импорт отменён: {exc}") from exc
        self.stdout.write(f"Добавлено: {len(rows)}. Всего: {data['total']}. Копия: {opts['backup_before']}")
