import secrets

from django.core.management.base import BaseCommand, CommandError

from apps.products.coin_sync_api import private_dir
from apps.products.coin_sync_diagnostics import account, challenge, inspect_device
from .sync_coin_collection import remote


class Command(BaseCommand):
    help = "Сравнить SSH и веб-процесс без передачи ключа устройства и данных монет."
    requires_system_checks = []

    def handle(self, *args, **opts):
        home = private_dir()
        status, device = inspect_device(home)
        user = account(device)
        self.stdout.write(f"SSH   file={status} user={user}")
        probe = secrets.token_hex(32)
        try:
            response = remote(probe, action="diagnose", challenge=challenge(home, device, probe))
        except CommandError as exc:
            raise CommandError(f"{exc} Диагностика не подтверждена. Проверьте обновление и перезапуск "
                               "Passenger, одинаковые настройки SECRET_KEY и часы сервера.") from exc
        result = response.get("diagnostic")
        if not result:
            raise CommandError("Сайт не вернул результат шага 273а.")
        self.stdout.write("HTTPS header={header} path={path} file={file} device={device} user={user}".format(**result))
        if result["header"] != "ok":
            self.stdout.write("Проверьте передачу X-Mooneta-Key в Passenger.")
        if result["path"] != "ok":
            self.stdout.write("Укажите общий MOONETA_SYNC_HOME в .env и перезапустите приложение.")
        if status != "ok" or result["file"] != "ok":
            self.stdout.write("Проверьте наличие device.json и права пользователя веб-процесса.")
        if result["device"] == "different":
            self.stdout.write("Процессы читают разные данные привязки.")
        if user != "ok" or result["user"] != "ok":
            self.stdout.write("Проверьте привязку активного владельца и настройки БД.")
        if status == user == "ok" and all(v == "ok" for v in result.values()):
            self.stdout.write("Тестовый заголовок и привязка совпадают. Настоящий ключ не проверялся.")
