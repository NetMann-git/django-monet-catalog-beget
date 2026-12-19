import json
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.template.loader import render_to_string


class Command(BaseCommand):
    help = "Создать страницу выбора полей из уже готового plan.json."
    requires_system_checks = []

    def add_arguments(self, parser):
        parser.add_argument("--plan", type=Path, required=True)
        parser.add_argument("--output", type=Path, required=True)

    def handle(self, *args, **opts):
        try:
            plan = json.loads(opts["plan"].read_text(encoding="utf-8-sig"))
            if (plan["format"] != "mooneta-merge-preview-v1" or not plan["local_snapshot"]
                    or not plan["server_snapshot"] or not isinstance(plan["pairs"], list)):
                raise ValueError
            matches = []
            count = 0
            for pair in plan["pairs"]:
                if not pair["uuid"] or not isinstance(pair["changes"], list):
                    raise ValueError
                for field in pair["changes"]:
                    if not {"field", "local", "server", "label"} <= field.keys():
                        raise ValueError
                    count += 1
                matches.append((pair, {}))
            pending = [(dict(id=row["local_id"]), row["server_ids"]) for row in plan["pending"]]
        except (ValueError, KeyError, TypeError, AttributeError, OSError) as exc:
            raise CommandError(f"Проверьте файл плана {opts['plan']}: {exc}") from exc
        html = render_to_string("coins/merge_preview.html", dict(
            plan=plan, matches=matches, fields_only=True, pending=pending,
            conflicts=sum(bool(pair["changes"]) for pair in plan["pairs"]),
        ))
        if "шаг 264а" not in html:
            raise CommandError("Загружен старый шаблон merge_preview.html. Проверьте установку патча.")
        try:
            with opts["output"].open("x", encoding="utf-8") as file:
                file.write(html)
        except OSError as exc:
            raise CommandError(f"Укажите новое имя HTML: {exc}") from exc
        self.stdout.write(f"Шаг 264а. Пар: {len(matches)}. Спорных полей: {count}. "
                          f"Не проверено: {len(pending)}. Файл: {opts['output']}")
