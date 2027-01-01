import json
import os
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.products.models import CoinIssue, Denomination
from apps.products.varieties447 import PLAN, ALIASES
from apps.products.plan449 import current_label


def locate(row):
    country, period, currency, denomination, number = row['key']
    # Same parent lock and natural key as import_coin_catalog.
    parents = Denomination.objects.select_for_update().filter(
        currency_system__period__country__slug=country, currency_system__period__slug=period,
        currency_system__slug=currency, slug=denomination,
    )
    if len(parents) != 1:
        raise CommandError(f'{country} {number}: номинал не найден или неоднозначен.')
    labels = (row["old"], row["new"], current_label(tuple(row["key"]), dict(row, variety=row["new"])))
    matches = CoinIssue.objects.select_for_update().filter(
        coin_type__denomination=parents[0], coin_type__catalog_number=number,
        year=row['year'], mint=row['mint'], variety__in=labels,
    )
    if len(matches) != 1:
        raise CommandError(f"{country} {number} {row['year']} {row['old']}: найдено {len(matches)}. Остановлено.")
    issue = matches[0]
    amounts = {f'mintage_{kind}': None for kind in ('unc', 'bu', 'proof')}
    amounts.update({k + '_unknown': False for k in amounts})
    amounts.update(row['amounts'])
    if (issue.mint != row['mint'] or issue.variety not in labels
            or any(getattr(issue, k) != v for k, v in amounts.items())):
        raise CommandError(f'ID {issue.pk}: расходятся двор, разновидность или тираж.')
    return issue


class Command(BaseCommand):
    help = 'Шаг 447. Без --apply выполняется только проверка.'

    def add_arguments(self, parser):
        parser.add_argument('--apply', action='store_true')
        parser.add_argument('--backup', type=Path)
        parser.add_argument('--restore', type=Path)

    @transaction.atomic
    def handle(self, *args, **opts):
        if len(PLAN) != 41 or len(ALIASES) != 82:
            raise CommandError('Нарушена целостность плана.')
        undo = opts['restore']
        saved = {}
        if undo:
            try:
                saved = json.loads(undo.read_text(encoding='utf-8'))
            except (OSError, ValueError) as exc:
                raise CommandError(str(exc)) from exc
            if not isinstance(saved, dict) or not saved:
                raise CommandError('Пустая или неверная копия.')
        changes = {}
        seen = set()
        for row in PLAN:
            issue = locate(row)
            pk = str(issue.pk)
            if pk in seen:
                raise CommandError('Повтор ID в плане.')
            seen.add(pk)
            if undo and pk not in saved:
                continue
            before = [issue.variety, issue.mintage_note]
            if undo:
                after = saved[pk]
                if (after not in ([row['old'], row['note']], [row['old'], ''])
                        or before != [row['new'], '']):
                    raise CommandError(f'ID {pk}: копия не подходит или запись изменена.')
            else:
                if issue.variety != row["old"]:
                    continue
                if issue.mintage_note not in ('', row['note']):
                    raise CommandError(f'ID {pk}: нестандартное примечание, сохранено без изменений.')
                after = [row['new'], '']
            changes[pk] = (before, after)
            self.stdout.write(f"ID {pk} · {row['key'][0]} {row['key'][-1]} {issue.year} · {before[0]} → {after[0]}")
        if undo and set(saved) != set(changes):
            raise CommandError('Копия содержит посторонние ID.')
        self.stdout.write(f'Проверено 41. К изменению {len(changes)}.')
        if not opts['apply'] or not changes:
            self.stdout.write('Без записи.')
            return
        path = opts['backup']
        if not path:
            raise CommandError('Задайте новый файл --backup вне сайта.')
        try:
            with os.fdopen(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), 'w', encoding='utf-8') as f:
                json.dump({pk: pair[0] for pk, pair in changes.items()}, f, ensure_ascii=False, indent=2)
                f.flush()
                os.fsync(f.fileno())
        except OSError as exc:
            raise CommandError(str(exc)) from exc
        for pk, (before, after) in changes.items():
            changed = CoinIssue.objects.filter(pk=pk, variety=before[0], mintage_note=before[1]).update(
                variety=after[0], mintage_note=after[1])
            if changed != 1:
                raise CommandError(f'ID {pk}: данные изменились, операция отменена.')
        self.stdout.write(f'Обновлено {len(changes)}. Копия полей {path}')
