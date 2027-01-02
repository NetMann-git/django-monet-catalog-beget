"""Remove two unsupported Israeli set labels, retaining specimen identity and finish."""
import json
import os
from pathlib import Path

from django.core import signing
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.products.plan457 import PLAN, INDEX
from .merge_issues449 import locate as find, require, restore, snapshot, transfer


def locate():
    return find(PLAN, INDEX, 2)


class Command(BaseCommand):
    help = 'Шаг 457 · без --apply только проверка.'

    def add_arguments(self, parser):
        parser.add_argument('--apply',action='store_true')
        parser.add_argument('--backup',type=Path)
        parser.add_argument('--restore',type=Path)

    @transaction.atomic
    def handle(self,*args,**opts):
        apply = opts['apply']
        log = self.stdout.write
        groups = locate()
        before = snapshot(groups)
        if opts['restore']:
            try:
                data = json.loads(opts['restore'].read_text(encoding='utf-8'))
                data = signing.Signer(salt='mooneta.457').unsign_object(data['snapshot'])
            except (OSError,ValueError,TypeError,KeyError,AttributeError,signing.BadSignature) as e:
                raise CommandError(str(e)) from e
            require(data.get('step')==457 and data.get('after')==before,'Копия не соответствует текущим данным.')
            if apply:
                restore(data,before,find_groups=locate)
                log('Откат проверен.')
            else:
                log('Копия соответствует состоянию после шага 457. Без записи.')
            return
        todo = [(g,rows) for g,state,rows in groups if state=='before']
        if not todo:
            log('Проверено 2 группы. К изменению 0. Без записи.')
            return
        require(not apply or opts['backup'],'Укажите новый файл --backup вне сайта.')
        if apply:
            require(not opts['backup'].exists(),'Файл резервной копии уже существует.')
        for g,rows in todo:
            log(f"{g['key'][-1]} · {g['year']} · {g['mint']} · UNC {rows[0].mintage_unc}")
            transfer(rows[0].pk,rows[1].pk,apply,log,assign_bu=False)
        merges = len(todo)
        log(f'Израиль · проверено 2 группы. К удалению наборных строк {merges}.')
        if not apply:
            log('Без записи.')
            return
        verified = locate()
        require(all(state=='after' for g,state,rows in verified),'Проверка результата не пройдена.')
        after = snapshot(verified)
        require(len(before['issues'])-len(after['issues'])==merges,'Расхождение количества выпусков.')
        targets = {rows[1].pk:rows[0].pk for g,rows in todo}
        expected = [dict(x,issue_id=targets.get(x['issue_id'],x['issue_id'])) for x in before['CoinSpecimen']]
        require(expected==after['CoinSpecimen'], 'Изменились экземпляры или их связи.')
        require([x for x in before['issues'] if x['id'] not in targets]==after['issues'],
                'Изменились основные выпуски.')
        # Persist the original values and reversal guard before committing the transaction.
        try:
            with os.fdopen(os.open(opts['backup'],os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600),'w',encoding='utf-8') as f:
                token = signing.Signer(salt='mooneta.457').sign_object(
                    dict(step=457,before=before,after=after),compress=True)
                json.dump({'step':457,'snapshot':token},f)
                f.flush()
                os.fsync(f.fileno())
        except OSError as e:
            raise CommandError(str(e)) from e
        log(f"Проверено 2 группы. Копия {opts['backup']}")
