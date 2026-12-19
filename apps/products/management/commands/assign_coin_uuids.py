from pathlib import Path
from uuid import UUID

from django.core.management.base import BaseCommand, CommandError
from django.db import IntegrityError, transaction

from apps.products.coin_backup import owner_for, require, write_archive
from apps.products.models import CoinSpecimen
from .check_coin_merge import load
from .export_coin_collection import export_rows
from .prepare_coin_uuids import FORMAT, digest, fingerprint


def targets(data, side):
    try:
        if data["format"] != FORMAT or data["side"] != side or not isinstance(data["rows"], list):
            raise ValueError
        if UUID(data["local_snapshot"]) == UUID(data["server_snapshot"]):
            raise ValueError
        result = {}
        seen = set()
        for row in data["rows"]:
            pk, uid = row["id"], UUID(row["uuid"])
            if (type(pk) is not int or pk < 1 or pk in result or not uid.int or uid in seen
                    or type(row["paired"]) is not bool or not isinstance(row["fingerprint"], str)):
                raise ValueError
            result[pk] = (uid, row["fingerprint"])
            seen.add(uid)
        return result
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        raise CommandError("Неверная сторона, формат файла или повтор ID/UUID.") from error


def inspect(user, expected):
    pending = {}
    seen = set()
    qs = CoinSpecimen.objects.filter(owner=user).select_for_update()
    for row in export_rows(qs):
        pk = row["id"]
        seen.add(pk)
        require(pk in expected, f"Новый экземпляр №{pk}. Обновите сверку.")
        uid, checksum = expected[pk]
        require(row["sync_uuid"] in (None, uid), f"№{pk} уже имеет другой UUID. Замена запрещена.")
        require(fingerprint(row) == checksum, f"№{pk} изменён или выбран неверный владелец. Обновите сверку.")
        if row["sync_uuid"] is None:
            pending[pk] = uid
    require(seen == expected.keys(), "Состав коллекции изменён или выбран неверный владелец.")
    ids = list(pending.values())
    for start in range(0, len(ids), 500):
        require(not CoinSpecimen.objects.filter(sync_uuid__in=ids[start:start + 500]).exists(),
                "UUID занят другим экземпляром.")
    return pending


class Command(BaseCommand):
    help = "Проверка UUID. Запись только с --apply, --confirm и новым --backup-before."

    def add_arguments(self, parser):
        parser.add_argument("--username", required=True)
        parser.add_argument("--side", required=True, choices=["local", "server"])
        parser.add_argument("--mapping", required=True, type=Path)
        parser.add_argument("--apply", action="store_true")
        parser.add_argument("--confirm")
        parser.add_argument("--backup-before", type=Path)

    def handle(self, *args, **opts):
        data = load(opts["mapping"])
        expected = targets(data, opts["side"])
        checksum = digest(data)
        if opts["apply"]:
            require(opts["confirm"] == checksum and opts["backup_before"],
                    "Нужны код файла из prepare_coin_uuids (--confirm) и новый --backup-before.")
        try:
            with transaction.atomic():
                user = owner_for(opts["username"])
                pending = inspect(user, expected)
                self.stdout.write(f"Код файла: {checksum}\nПар: {sum(r['paired'] for r in data['rows'])}. "
                                  f"Назначить: {len(pending)}. Уже совпадают: {len(expected) - len(pending)}.")
                if not opts["apply"]:
                    self.stdout.write("Проверка завершена без записи.")
                    return
                if not pending:
                    self.stdout.write("Назначения уже выполнены.")
                    return
                write_archive(opts["backup_before"], user)
                for pk, uid in pending.items():
                    count = CoinSpecimen.objects.filter(pk=pk, owner=user, sync_uuid__isnull=True).update(sync_uuid=uid)
                    require(count == 1, f"Конкурентное изменение №{pk}. Назначения отменены.")
                require(not inspect(user, expected), "Не все назначения сохранены.")
        except (IntegrityError, OSError) as exc:
            raise CommandError(f"Назначения отменены: {exc}") from exc
        self.stdout.write(f"Записано UUID: {len(pending)}. Резервная копия: {opts['backup_before']}")
