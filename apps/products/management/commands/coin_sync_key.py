import json
import os
import secrets
import tempfile

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from apps.products.coin_sync_api import private_dir, token_hash


class Command(BaseCommand):
    help = "Привязать одно устройство к одному владельцу. Повторный выпуск заменяет ключ."

    def add_arguments(self, parser):
        mode = parser.add_mutually_exclusive_group(required=True)
        mode.add_argument("--username")
        mode.add_argument("--revoke", action="store_true")

    def handle(self, *args, **opts):
        home = private_dir()
        path = home / "device.json"
        if opts["revoke"]:
            path.unlink(missing_ok=True)
            self.stdout.write("Доступ отключён.")
            return
        user = get_user_model().objects.filter(username=opts["username"], is_active=True).first()
        if not user:
            raise CommandError("Активный пользователь не найден.")
        home.mkdir(mode=0o700, parents=True, exist_ok=True)
        token = secrets.token_hex(32)
        with tempfile.NamedTemporaryFile(mode="w", dir=home, delete=False, encoding="utf-8") as file:
            json.dump(dict(user=user.pk, username=user.get_username(), hash=token_hash(token)), file)
        os.replace(file.name, path)
        self.stdout.write("Ключ для ПК. Сохраните в менеджере паролей. Не отправляйте в чат.")
        self.stdout.write(token)
