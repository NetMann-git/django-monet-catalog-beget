import getpass
import json
import os
import ssl
import tempfile
from http.client import HTTPSConnection, HTTPException
from pathlib import Path
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.core.serializers.json import DjangoJSONEncoder
from django.template.loader import render_to_string

from apps.products.coin_backup import require
from apps.products.coin_sync import make_packages, review
from apps.products.coin_sync_api import execute, snapshot, LIMIT
from .compare_coin_changes import reconcile
from .compare_coin_collections import read_snapshot
from .compare_coin_uuids import compare
from .check_coin_merge import load
from .prepare_coin_uuids import digest


def remote(key, **data):
    body = json.dumps(data, ensure_ascii=False).encode()
    require(len(body) <= LIMIT, "Пакет больше 2 МБ.")
    conn = HTTPSConnection("mooneta.ru", timeout=90, context=ssl.create_default_context())
    try:
        conn.request("POST", "/api/v1/collection/sync/", body,
                     {"Content-Type": "application/json", "X-Mooneta-Key": key})
        response = conn.getresponse()
        require(response.getheader("Content-Type", "").startswith("application/json"),
                f"Beget: HTTP {response.status}. Проверьте обновление сайта и HTTPS.")
        payload = json.loads(response.read(16 * 1024 * 1024 + 1))
        require(response.status == 200 and payload.get("protocol") == 1,
                payload.get("error", "Неизвестный ответ API."))
        return payload
    except (OSError, ValueError, HTTPException) as exc:
        raise CommandError("Нет подтверждения от Beget. Повторите тот же запуск для проверки.") from exc
    finally:
        conn.close()


def save(path, data):
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False, encoding="utf-8") as file:
        json.dump(data, file, ensure_ascii=False)
    os.replace(file.name, path)


def identical(pair):
    stats = compare(pair["local"], pair["server"])["stats"]
    return stats["total"] == stats["common"] and not stats["conflicts"]


def fetch(user, server_user, key):
    response = remote(key, action="snapshot")
    require(response["username"] == server_user, "Ключ привязан к другому пользователю.")
    local = json.loads(json.dumps(snapshot(user), cls=DjangoJSONEncoder))
    return dict(local=local, server=response["snapshot"])


def choose(report):
    result = {}
    for row in report["rows"]:
        for item in row["choices"]:
            print(f"ПК №{row['local_id']} / сервер №{row['server_id']} · {item['label']}")
            for change in row["changes"]:
                print(f"{change['label']}: ПК {change['local']!r}, сервер {change['server']!r}")
            options = ["restore", "skip"] if item["field"] == "restore" else ["local", "server", "skip"]
            prompt = ("1 восстановить, 2 отложить" if len(options) == 2 else "1 ПК, 2 сервер, 3 отложить")
            answer = input(prompt + " (Enter — отмена): ").strip()
            require(answer in [str(i + 1) for i in range(len(options))], "Выбор отменён.")
            result[item["key"]] = options[int(answer) - 1]
    return dict(format="mooneta-sync-choices-v1", review_id=report["review_id"], choices=result)


def apply_run(user, home, run, key, reply, write):
    pending = home / "pending.json"
    base = home / "baseline.json"
    packages, users = run["packages"], run["users"]
    if pending.exists():
        require(load(pending) == run, "Есть другая незавершённая операция.")
    else:
        save(pending, run)
    (home / "preview.json").unlink(missing_ok=True)
    server = remote(key, action="apply", package=packages["server"], ticket=reply["ticket"])["result"]
    local = execute(user, "local", packages["local"], True, home)
    write(f"Копии: ПК {local['backup'] or '—'}, Beget {server['backup'] or '—'}.")
    final = fetch(user, users["server"], key)
    if identical(final):
        save(base, dict(users=users, pair=final, completed=digest(run)))
        write(f"Сверка пройдена. Общих UUID: {len(final['local']['specimens'])}. Точка обновлена.")
    else:
        write("Остались различия. Предыдущая точка сохранена. Повторите просмотр.")
    os.replace(pending, home / f"completed-{uuid4()}.json")
    (home / "preview.json").unlink(missing_ok=True)


class Command(BaseCommand):
    help = "Синхронизация с mooneta.ru по HTTPS. По умолчанию только просмотр."
    requires_system_checks = []

    def add_arguments(self, parser):
        parser.add_argument("--username", required=True)
        parser.add_argument("--server-user")
        parser.add_argument("--directory", type=Path, default=Path.home() / ".mooneta-client")
        mode = parser.add_mutually_exclusive_group()
        mode.add_argument("--init", action="store_true")
        mode.add_argument("--apply", action="store_true")
        parser.add_argument("--base-local", type=Path)
        parser.add_argument("--base-server", type=Path)

    def handle(self, *args, **opts):
        user = get_user_model().objects.filter(username=opts["username"], is_active=True).first()
        require(user is not None, "Проверьте локальный логин.")
        users = dict(local=user.get_username(), server=opts["server_user"] or user.get_username())
        home = opts["directory"]
        home.mkdir(mode=0o700, parents=True, exist_ok=True)
        base = home / "baseline.json"
        pending = home / "pending.json"
        require(not opts["init"] or not base.exists(), "Контрольная точка уже создана.")
        require(opts["init"] or base.exists(), "Сначала выполните --init.")
        supplied = opts["base_local"] or opts["base_server"]
        require(not supplied or (opts["init"] and opts["base_local"] and opts["base_server"]),
                "Исходную пару можно указать только вместе с --init.")
        key = getpass.getpass("Ключ синхронизации Beget: ").strip()
        require(len(key) == 64 and all(c in "0123456789abcdef" for c in key), "Проверьте ключ.")
        if opts["init"]:
            pair = fetch(user, users["server"], key)
            if supplied:
                pair = {k: read_snapshot(opts["base_" + k]) for k in users}
            require(identical(pair), "Нет общей точки. Укажите проверенную пару --base-local и --base-server.")
            save(base, dict(users=users, pair=pair))
            self.stdout.write(f"Контрольная точка: {len(pair['local']['specimens'])} общих UUID. Без записи в БД.")
            return
        state = load(base)
        require(state["users"] == users, "Для другой пары пользователей укажите отдельный каталог.")
        if pending.exists():
            run = load(pending)
            require(run["users"] == users, "Другой владелец незавершённого запуска.")
            if state.get("completed") == digest(run):
                os.replace(pending, home / f"completed-{uuid4()}.json")
                (home / "preview.json").unlink(missing_ok=True)
                self.stdout.write("Сверка уже завершена. Повторите просмотр.")
                return
            self.stdout.write("Незавершённая операция. Повторная проверка тех же пакетов.")
        elif opts["apply"]:
            require((home / "preview.json").exists(), "Сначала выполните просмотр без --apply.")
            run = load(home / "preview.json")
            require(run["users"] == users, "Другой владелец просмотра.")
        else:
            (home / "preview.json").unlink(missing_ok=True)
            pair = fetch(user, users["server"], key)
            snaps = dict(base_local=state["pair"]["local"], base_server=state["pair"]["server"], **pair)
            report = review(reconcile(snaps), snaps)
            path = home / "review.html"
            path.write_text(render_to_string("coins/three_way.html", {"r": report}), encoding="utf-8")
            self.stdout.write(f"Отчёт: {path}. Конфликтов: {report['conflicts']}.")
            if identical(pair):
                save(base, dict(users=users, pair=pair))
                self.stdout.write("Стороны совпадают. Локальная контрольная точка обновлена. Базы не изменены.")
                return
            choices = choose(report)
            packages = make_packages(report, snaps, choices, users)
            run = dict(users=users, packages=packages, base=digest(state))
        packages = run["packages"]
        require(run["base"] == digest(state), "Контрольная точка изменилась. Проверьте pending.json.")
        check = execute(user, "local", packages["local"])
        reply = remote(key, action="check", package=packages["server"])
        for side, result in (("ПК", check), ("Beget", reply["result"])):
            self.stdout.write(f"{side}: обновить {result['updated']}, добавить {result['added']}, "
                              f"отложено {result['deferred']}, уже применён: {result['repeated']}.")
        if not any(p["updates"] or p["incoming"] for p in packages.values()):
            self.stdout.write("Доступных изменений нет. Контрольная точка сохранена без изменений.")
            return
        if not opts["apply"]:
            save(home / "preview.json", run)
            self.stdout.write("Базы не изменены. Для записи повторите с --apply.")
            return
        apply_run(user, home, run, key, reply, self.stdout.write)
