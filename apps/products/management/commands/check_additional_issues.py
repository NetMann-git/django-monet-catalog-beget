from django.core.management.base import BaseCommand, CommandError
from apps.products.models import CoinType
from apps.products.templatetags.additional_issues import INDEX, RULES, additional_groups


class Command(BaseCommand):
    help = 'Проверить привязки дополнительных выпусков без изменения базы'

    def handle(self, **options):
        total = 0
        for key,rules in INDEX.items():
            country,period,system,nominal,number = key
            coins = list(CoinType.objects.select_related('denomination__currency_system__period__country').filter(
                denomination__currency_system__period__country__slug=country,
                denomination__currency_system__period__slug=period,
                denomination__currency_system__slug=system,
                denomination__slug=nominal,catalog_number=number))
            if len(coins)!=1:
                self.stderr.write(f'{number} · найдено типов {len(coins)}')
                continue
            rows = additional_groups(coins[0],list(coins[0].issues.all()))['rows']
            for parent,extra in rows:
                for child,r in extra:
                    total += 1
                    self.stdout.write(f"{number} · {parent.year} · ID {parent.pk} → {child.pk} · {r['name']} · {r['finish']}")
            if sum(len(extra) for _,extra in rows)!=len(rules):
                self.stderr.write(f'{number} · проверьте год, двор и разновидность')
        if not total or total!=len(RULES):
            raise CommandError(f'Подтверждено {total} из {len(RULES)}. Без записи.')
        self.stdout.write(f'Подтверждено {total} из {len(RULES)}. Без записи.')
