"""Offline recovery of the portable helper state on the SQLite client."""
import sqlite3
from contextlib import closing
from pathlib import Path
from uuid import uuid4

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction

from apps.products import coin_sync_helpers as helpers
from apps.products.coin_backup import require
from apps.products.coin_sync_wishes import identity
from apps.products.models import CoinHelper, CoinQuestion
from .check_coin_merge import load
from .export_sync_catalog import catalog_rows
from .prepare_coin_uuids import digest


def checkpoint(home, login):
    require(not (home / "pending.json").exists(), "Есть незавершённая синхронизация. Откат остановлен.")
    path = home / "helpers318.json"
    last = home / "last-complete.json"
    users = load(home / "baseline.json")["users"]
    stamp = load(last)
    state = load(path)
    require(users["local"] == login and users["server"] and users == stamp["users"] == state["users"],
            "Не совпадают владельцы контрольных точек.")
    require(isinstance(state["common"], dict) and stamp["time"], "Нет контрольной точки помощников.")
    require(path.stat().st_mtime_ns <= last.stat().st_mtime_ns,
            "Данные помощников новее последней полной сверки. Возможна частичная запись. Откат остановлен.")
    return stamp, state["common"]


def target_for(user, values, before):
    codes = {k.split(":")[-1] for k in values if not k.startswith("p:")}
    issues = {k: v for k, v in before["issues"].items() if k in codes}
    missing = codes - issues.keys()
    if missing:
        for row in catalog_rows():
            code = identity(row["issue"])
            if code in missing:
                issues[code] = row["issue"]
    require(codes == issues.keys(), helpers.CATALOG)
    target = dict(values=values, issues=issues)
    helpers.resolve(user, target)
    return target


def describe_changes(before, target):
    old, new = before["values"], target["values"]
    issues = {**before["issues"], **target["issues"]}
    keys = sorted(k for k in old.keys() | new.keys() if old.get(k) != new.get(k))
    bundles = {k[2:] for k in keys if k.startswith("p:") and (k not in old or k not in new)}
    names = helpers.scope_names() if any(k.startswith("p:") for k in keys) else {}
    count = 0
    lines = []
    for key in keys:
        kind, *parts = key.split(":")
        if kind != "h" or parts[0] not in bundles:
            count += 1
        if kind == "p":
            label = "Помощник " + parts[0][:8]
        else:
            issue = issues[parts[-1]]
            label = "Цель" if kind == "g" else "Отложил · " + (old.get("p:"+parts[0]) or new["p:"+parts[0]])["name"]
            label += " · " + " ".join(str(issue.get(f) or "") for f in
                                     ("issuer", "title", "year", "mint", "variety", "catalog_number"))
        def show(data):
            if key not in data:
                return "по умолчанию 1 шт." if kind == "g" else "нет записи"
            return helpers.describe(data[key], kind == "p", names)
        lines.append(f"{label.strip()} | {show(old)} → {show(new)}")
    return count, lines


def backup_database(source, home):
    folder = home / "backups"
    folder.mkdir(exist_ok=True, mode=0o700)
    path = folder / f"before-rollback-helpers-{uuid4()}.sqlite3"
    path.touch(mode=0o600, exist_ok=False)
    with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as src:
        with closing(sqlite3.connect(path)) as dst:
            src.backup(dst)
            require(dst.execute("PRAGMA quick_check").fetchall() == [("ok",)], "Ошибка проверки копии SQLite.")
    return path


class Command(BaseCommand):
    help = "Вернуть помощников к локальной контрольной точке без подключения к Beget."

    def add_arguments(self, parser):
        parser.add_argument("--username", required=True)
        parser.add_argument("--apply", action="store_true")
        parser.add_argument("--confirm")
        parser.add_argument("--expect", type=int)

    def handle(self, *args, **opts):
        home = getattr(settings, "MOONETA_SYNC_CLIENT_DIR", None)
        require(home and connection.vendor == "sqlite", "Только локальный клиент SQLite.")
        try:
            self.run(Path(home), opts)
        except (KeyError, TypeError, IndexError, AttributeError, ValueError, OSError, sqlite3.Error) as exc:
            raise CommandError("Проверьте файлы контрольной точки и резервной копии. Запись отменена.") from exc

    @transaction.atomic
    def run(self, home, opts):
        login = opts["username"]
        source = Path(connection.settings_dict["NAME"]).resolve()
        if opts["apply"]:
            require(source.is_file(), "Для копии нужна файловая база SQLite.")
            # Reserve the SQLite writer before reading, without modifying rows.
            with connection.cursor() as cursor:
                table = connection.ops.quote_name(CoinHelper._meta.db_table)
                cursor.execute(f"UPDATE {table} SET name=name WHERE 0")
        user = get_user_model().objects.filter(username=login, is_active=True).first()
        require(user is not None, "Проверьте локальный логин.")
        stamp, values = checkpoint(home, login)
        before = helpers.index(user)
        target = target_for(user, values, before)
        count, lines = describe_changes(before, target)
        self.stdout.write(f"ПК · {login} · {source}\nПоследняя полная сверка · {stamp['time']}\nСейчас → после отката")
        for line in lines:
            self.stdout.write(line)
        self.stdout.write(f"Изменений · {count}. Строк · {len(lines)}.")
        if not count:
            self.stdout.write("Откат не требуется. Без записи.")
            return
        removed = [k[2:] for k in before["values"] if k.startswith("p:") and k not in values]
        if removed:
            self.stdout.write("Удаление локальных помощников отключит их локальные ссылки.")
            require(not CoinQuestion.objects.filter(helper__public_id__in=removed).exists(),
                    "С удаляемым помощником связаны вопросы. Откат остановлен.")
        code = digest([str(source), user.pk, stamp, before, target])
        if not opts["apply"]:
            self.stdout.write(f"Без записи. Код подтверждения · {code}")
            return
        require(count == opts["expect"], "Число изменений не совпало. Повторите просмотр.")
        require(opts["confirm"] == code, "Код не совпал или план устарел. Повторите просмотр.")
        backup = backup_database(source, home)
        self.stdout.write(f"Проверенная копия SQLite · {backup}")
        require(checkpoint(home, login) == (stamp, values), "Контрольная точка изменилась.")
        name = helpers.write(user, home, dict(target=target), before)
        require(checkpoint(home, login) == (stamp, values), "Контрольная точка изменилась.")
        self.stdout.write(f"Копия помощников · {home / 'backups' / name}\nИзменения проверены. Расхождений с точкой · 0.")
