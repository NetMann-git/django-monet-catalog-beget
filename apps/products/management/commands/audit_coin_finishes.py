from collections import defaultdict
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db.models import Count
from django.template.loader import render_to_string

from apps.products.finish_audit import analyse, files_rows
from apps.products.models import CoinIssue
from apps.products.models.coin_helper import HelperHold, HelperGoal
from apps.products.models.coin import CoinSpecimen, CoinIssueWish


def database_rows():
    links = defaultdict(list)
    for model, label in [(CoinSpecimen,'экз.'),(CoinIssueWish,'желаний'),
                         (HelperHold,'резервов'),(HelperGoal,'целей')]:
        for pk, count in model.objects.order_by().values_list('issue_id').annotate(n=Count('pk')):
            links[pk].append(f'{label} {count}')
    issues = CoinIssue.objects.select_related(
        'coin_type__denomination__currency_system__period__country').order_by('pk')
    for obj in issues.iterator(chunk_size=1000):
        if not obj.coin_type_id:
            yield dict(type_id=None)
            continue
        coin = obj.coin_type
        system = coin.denomination.currency_system
        country = system.period.country
        yield dict(vars(obj), type_id=coin.pk, country=country.name, country_slug=country.slug,
                   period=system.period.name, currency=system.slug, type_title=coin.title,
                   number=coin.catalog_number, links=', '.join(links[obj.pk]))


class Command(BaseCommand):
    help = 'Шаг 448. Аудит по всей базе либо каталогу JSON. Только чтение.'
    requires_system_checks = []

    def add_arguments(self, parser):
        parser.add_argument('--output', type=Path, required=True)
        parser.add_argument('--catalog-dir', type=Path)

    def handle(self, *args, **opts):
        folder = opts['catalog_dir']
        try:
            rows = files_rows(sorted(folder.glob('*.json'))) if folder else database_rows()
            ctx = analyse(rows)
            if not ctx['total']:
                raise CommandError('Нет выпусков для аудита.')
            ctx['archive'] = bool(folder)
            report = render_to_string('coins/audit_finishes448.html', ctx)
            with opts['output'].open('x', encoding='utf-8') as f:
                f.write(report)
        except (OSError, ValueError, KeyError) as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(f"Выпусков {ctx['total']}. Групп с несколькими строками {len(ctx['groups'])}.")
        for label, count, size in ctx['stats']:
            self.stdout.write(f'{label} · групп {count}, строк {size}')
        self.stdout.write(f"База не изменена. Отчёт {opts['output']}")
