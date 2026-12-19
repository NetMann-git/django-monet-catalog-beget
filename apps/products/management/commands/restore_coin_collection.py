from pathlib import Path
from zipfile import BadZipFile, ZipFile

from django.core.signing import BadSignature
from django.core.management.base import BaseCommand, CommandError
from django.db import IntegrityError, transaction

from apps.products.coin_backup import MODELS, owner_for, read_archive, restore, scoped, validate, write_archive


class Command(BaseCommand):
    help = "Проверить копию. Только с --apply и --backup-before заменить коллекцию владельца."

    def add_arguments(self, parser):
        parser.add_argument("--username", required=True)
        parser.add_argument("--archive", required=True, type=Path)
        parser.add_argument("--apply", action="store_true")
        parser.add_argument("--backup-before", type=Path)

    def handle(self, *args, **opts):
        if opts["apply"] and not opts["backup_before"]:
            raise CommandError("Для восстановления укажите новый файл --backup-before.")
        try:
            with ZipFile(opts["archive"]) as archive, transaction.atomic():
                user = owner_for(opts["username"])
                data = read_archive(archive, user)
                validate(data, user)
                self.stdout.write("Сейчас → в копии")
                for key, model in MODELS.items():
                    self.stdout.write(f"{model._meta.verbose_name_plural}: {scoped(model, user).count()} → {len(data[key])}")
                if opts["apply"]:
                    write_archive(opts["backup_before"], user)
                    validate(data, user)
                    restore(archive, data, user)
        except (BadSignature, BadZipFile, KeyError, ValueError, IntegrityError, OSError, EOFError) as exc:
            raise CommandError(f"Восстановление отменено. Проверьте файл, ключ и связи ({type(exc).__name__}).") from exc
        self.stdout.write("Коллекция восстановлена и проверена." if opts["apply"] else
                          "Проверка пройдена. База не изменена.")
