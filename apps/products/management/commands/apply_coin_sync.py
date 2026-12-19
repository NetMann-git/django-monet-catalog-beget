from pathlib import Path
from uuid import UUID
from zipfile import BadZipFile

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import IntegrityError, transaction

from apps.products.coin_backup import owner_for, require, write_archive
from apps.products.coin_sync import EDITABLE, FORMAT
from apps.products.models import CoinSpecimen
from apps.products.models.coin import CoinImportReceipt
from .check_coin_merge import load, problems
from .compare_coin_changes import SIDES
from .export_coin_collection import export_rows, issue_snapshot
from .export_sync_catalog import catalog_rows
from .import_coin_collection import candidates, current
from .prepare_coin_uuids import digest
from .preview_coin_sync import Catalog


def validate(data, opts):
    require(data["format"] == FORMAT and data["username"] == opts["username"]
            and data["side"] == opts["side"], "Проверьте версию, сторону и владельца пакета.")
    ids = [str(UUID(data["snapshots"][k])) for k in SIDES]
    require(len(set(ids)) == 4, "Повтор выгрузки.")
    existing = set(data["baseline"].keys())
    incoming = [r["sync_uuid"] for r in data["incoming"]]
    require(set(data["updates"].keys()) <= existing and len(incoming) == len(set(incoming))
            and not existing.intersection(incoming), "Неверный список UUID.")
    require(not set(data["deferred"]).intersection(list(data["updates"]) + incoming),
            "Отложенные экземпляры включены в изменения.")
    for uid in existing.union(incoming):
        require(UUID(uid).int and str(UUID(uid)) == uid, "Недопустимый UUID.")
    for values in data["updates"].values():
        require(values and set(values.keys()) <= EDITABLE, "Запрещённое поле в пакете.")
    return digest([FORMAT, ids, opts["side"]])


def prepare(data, user):
    incoming = []
    if data["incoming"]:
        catalog = Catalog(catalog_rows())
        for row in data["incoming"]:
            match = catalog.find(row["issue"])
            require(match["status"] == "ok" and not row["values"]["sold_on"],
                    f"Проверьте выпуск или статус №{row['id']}.")
            incoming.append(dict(row, target_issue_id=match["ids"][0]))
        additions = candidates(dict(data, incoming=incoming), user)
    else:
        require(current(user) == data["baseline"], "Коллекция изменилась. Повторите сверку.")
        additions = []
    updates = []
    for uid, values in data["updates"].items():
        obj = CoinSpecimen.objects.select_for_update().get(owner=user, sync_uuid=uid)
        for key, value in values.items():
            setattr(obj, key, value)
        obj.full_clean()
        require(not problems(vars(obj), set()), f"Несогласованные данные №{obj.pk}.")
        updates.append((obj, values))
    return updates, additions


def commit_changes(user, data, updates, additions):
    for obj, values in updates:
        obj.save(update_fields=[*values, "updated_at"])
    for obj in additions:
        obj.save_base(raw=True, force_insert=True)
    expected = dict(data["baseline"])
    for obj, row in zip(additions, data["incoming"]):
        expected[row["sync_uuid"]] = digest(dict(id=obj.pk, sync_uuid=row["sync_uuid"],
            issue=issue_snapshot(obj.issue), values=row["values"], photos=[]))
    for obj, values in updates:
        actual = next(export_rows(CoinSpecimen.objects.filter(pk=obj.pk, owner=user)))
        require(all(digest(actual["values"][k]) == digest(v) for k, v in values.items()),
                f"Проверка полей №{obj.pk} не пройдена.")
        expected[str(obj.sync_uuid)] = digest(actual)
    require(current(user) == expected, "Итоговое состояние не совпало. Изменения отменены.")


class Command(BaseCommand):
    help = "Проверка пакета. Для записи нужны --apply, --confirm и --backup-before."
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
            require(opts["confirm"] == checksum and opts["backup_before"],
                    "Нужны код подготовки и новый путь резервной копии.")
        try:
            operation = validate(data, opts)
            with transaction.atomic():
                user = owner_for(opts["username"])
                receipt = CoinImportReceipt.objects.filter(operation=operation).first()
                if receipt:
                    require(receipt.owner_id == user.pk and receipt.checksum == checksum,
                            "Для этих выгрузок уже применено другое решение.")
                    self.stdout.write("Пакет уже применён. Повторной записи нет.")
                    return
                edits, additions = prepare(data, user)
                self.stdout.write(f"Код: {checksum}\nОбновить: {len(edits)}. Добавить: {len(additions)}. "
                                  f"Отложено: {len(data['deferred'])}.")
                if not opts["apply"] or not (edits or additions):
                    self.stdout.write("Без записи.")
                    return
                write_archive(opts["backup_before"], user)
                commit_changes(user, data, edits, additions)
                CoinImportReceipt.objects.create(owner=user, operation=operation,
                                                 checksum=checksum, added=len(additions))
        except (KeyError, ValueError, TypeError, AttributeError, ValidationError, IntegrityError,
                CoinSpecimen.DoesNotExist, OSError, BadZipFile) as exc:
            raise CommandError(f"Синхронизация отменена: {exc}") from exc
        self.stdout.write(f"Запись проверена. Копия: {opts['backup_before']}")
