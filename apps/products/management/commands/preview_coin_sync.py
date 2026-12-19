import json
from collections import defaultdict
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.template.loader import render_to_string

from .compare_coin_collections import issue_key, read_snapshot
from .compare_coin_uuids import compare
from .export_sync_catalog import catalog_rows

BASE = ("issuer", "denomination", "title", "catalog_number", "year", "mint", "variety")
TYPE = ("country", "period", "system", "denomination_slug", "category", "type_title", "type_number")


def signature(issue):
    fields = BASE + TYPE if "country" in issue else BASE
    return tuple(" ".join(str(issue.get(k) or "").casefold().split()) for k in fields)


def complete(issue):
    fields = BASE + TYPE if "country" in issue else BASE
    if not set(fields).issubset(issue) or type(issue["year"]) is not int:
        return False
    if not all(isinstance(issue[k], str) for k in fields if k != "year"):
        return False
    if "country" in issue:
        return all(issue[k].strip() for k in TYPE[:5]) and bool(
            issue["type_title"].strip() or issue["type_number"].strip())
    return all(issue[k].strip() for k in ("issuer", "denomination", "title"))


class Catalog:
    def __init__(self, rows):
        self.by_key = defaultdict(list)
        self.ids = set()
        for row in rows:
            pk, issue = row["id"], row["issue"]
            if type(pk) is not int or pk <= 0 or pk in self.ids or not isinstance(issue, dict):
                raise CommandError("Ошибка номера или описания выпуска в каталоге.")
            self.ids.add(pk)
            self.by_key[issue_key(issue)].append((pk, signature(issue)))

    def find(self, issue):
        if not complete(issue):
            return dict(status="incomplete", ids=[])
        candidates = self.by_key.get(issue_key(issue), [])
        key = signature(issue)
        exact = [pk for pk, value in candidates if value == key]
        if len(exact) == 1:
            return dict(status="ok", ids=exact)
        if exact:
            return dict(status="ambiguous", ids=exact)
        return dict(status="mismatch" if candidates else "missing", ids=[pk for pk, _ in candidates])


def read_catalog(path):
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        if data["format"] != "mooneta-catalog-v1" or not isinstance(data["issues"], list):
            raise ValueError
        return Catalog(data["issues"]), data["created_at"]
    except (OSError, KeyError, TypeError, ValueError, AttributeError) as exc:
        raise CommandError(f"Некорректный файл каталога: {path}") from exc


LABELS = dict(ok="Одно соответствие", incomplete="Недостаточно данных", ambiguous="Несколько выпусков",
              mismatch="Описание отличается", missing="Выпуск не найден")


def inspect_issue(catalog, issue):
    result = catalog.find(issue)
    result["label"] = LABELS[result["status"]]
    return result


def build(local, server, pc, remote):
    ctx = compare(local, server)
    actions = []
    for side, records, source, target in (
        ("server", ctx["only_local"], pc, remote), ("local", ctx["only_server"], remote, pc)
    ):
        for row in records:
            issue = row["issue"]
            origin = inspect_issue(source, issue)
            destination = inspect_issue(target, issue)
            ok = origin["status"] == destination["status"] == "ok"
            actions.append(dict(to=side, uuid=row["sync_uuid"], specimen_id=row["id"], issue=issue,
                                source=origin, target=destination, matched=ok,
                                target_issue_id=destination["ids"][0] if ok else None))
    right = {row["id"]: row for row in server["specimens"]}
    shared = []
    for pair, row in ctx["matches"]:
        other = right[pair["server_id"]]
        a = inspect_issue(pc, row["issue"])
        b = inspect_issue(remote, other["issue"])
        aligned = a["status"] == b["status"] == "ok" and signature(row["issue"]) == signature(other["issue"])
        shared.append(dict(**pair, local_issue=a, server_issue=b, aligned=aligned))
    stats = dict(ctx["stats"])
    for side in ("server", "local"):
        stats["to_" + side] = sum(r["matched"] and r["to"] == side for r in actions)
    stats["blocked"] = sum(not r["matched"] for r in actions)
    stats["shared_review"] = sum(not r["aligned"] or bool(r["changes"]) for r in shared)
    return dict(format="mooneta-sync-preview-v1", local_snapshot=local["snapshot_id"],
                server_snapshot=server["snapshot_id"], stats=stats, actions=actions, shared=shared,
                local_catalog=len(pc.ids), server_catalog=len(remote.ids))


class Command(BaseCommand):
    help = "Предпросмотр направлений переноса с проверкой двух каталогов без записи в базы."
    requires_system_checks = []

    def add_arguments(self, parser):
        for name in ("local", "server", "server-catalog", "local-catalog", "output"):
            parser.add_argument("--" + name, type=Path, required=name != "local-catalog")

    def handle(self, *args, **opts):
        remote, created = read_catalog(opts["server_catalog"])
        pc = read_catalog(opts["local_catalog"])[0] if opts["local_catalog"] else Catalog(catalog_rows())
        plan = build(read_snapshot(opts["local"]), read_snapshot(opts["server"]), pc, remote)
        plan["server_catalog_at"] = created
        html = render_to_string("coins/sync_preview.html", {"p": plan})
        folder = opts["output"]
        try:
            folder.mkdir()
            (folder / "sync.json").write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
            (folder / "preview.html").write_text(html, encoding="utf-8")
        except OSError as error:
            raise CommandError(f"Укажите новую папку: {error}") from error
        self.stdout.write("По каталогу на сервер: {to_server}, на ПК: {to_local}. "
                          "Заблокировано: {blocked}. Общих на проверку: {shared_review}.".format(**plan["stats"]))
        self.stdout.write(f"Базы не изменены. Отчёт: {folder / 'preview.html'}")
