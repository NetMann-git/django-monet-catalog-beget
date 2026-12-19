from pathlib import Path
from zipfile import BadZipFile

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.products.coin_backup import owner_for, write_archive


class Command(BaseCommand):
    help = "Сохранить и проверить личную коллекцию вместе с фотографиями."

    def add_arguments(self, parser):
        parser.add_argument("--username", required=True)
        parser.add_argument("--output", required=True, type=Path)

    def handle(self, *args, **opts):
        try:
            with transaction.atomic():
                data = write_archive(opts["output"], owner_for(opts["username"]))
        except (OSError, BadZipFile) as exc:
            raise CommandError(f"Не удалось создать новый архив: {exc}") from exc
        self.stdout.write(f"Копия проверена: {opts['output']}. Экземпляров {len(data['specimens'])}, "
                          f"фотографий {len(data['photos'])}.")
