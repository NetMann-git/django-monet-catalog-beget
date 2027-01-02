"""Reviewed issue merge. The default mode never writes."""
import json
import os
from django.core import signing
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.core.serializers.json import DjangoJSONEncoder
from django.db import transaction

from apps.products.models import CoinIssue, CoinType, CoinSpecimen, CoinIssueWish
from apps.products.models.coin_helper import HelperGoal, HelperHold
from apps.products.plan449 import INDEX, PLAN

LINKS = (CoinSpecimen, CoinIssueWish, HelperGoal, HelperHold)
FIELDS = ('title', 'variety', 'mintage_note', 'mintage_unc','mintage_bu','mintage_proof',
          'mintage_unc_unknown','mintage_bu_unknown','mintage_proof_unknown')
PHYSICAL = ('issuer','denomination','catalog_number','mintage','metal','weight_g',
            'diameter_mm','thickness_mm','shape','edge','composition')


def require(ok, message):
    if not ok:
        raise CommandError(message)


def expected(item):
    obj = CoinIssue(variety=item['variety'], **item['fields'])
    return {f:getattr(obj,f) for f in FIELDS}


def locate(plan=PLAN, index=INDEX, total=50):
    require(len(plan)==len(index)==total, 'Неверный план.')
    found = []
    for g in plan:
        country, period, currency, nominal, number = g['key']
        label = f"{country} {number} {g['year']}"
        coins = list(CoinType.objects.select_for_update().filter(
            denomination__currency_system__period__country__slug=country,
            denomination__currency_system__period__slug=period,
            denomination__currency_system__slug=currency, denomination__slug=nominal,
            catalog_number=number))
        require(len(coins)==1, label+' · тип отсутствует или неоднозначен.')
        rows = list(CoinIssue.objects.select_for_update().filter(
            coin_type=coins[0],year=g['year'],mint=g['mint']).order_by('pk'))
        by_name = {r.variety:r for r in rows}
        require(len(rows)==len(by_name), label+' · повтор разновидности.')
        for state in ('before','after'):
            if set(by_name)=={i['variety'] for i in g[state]}:
                break
        else:
            raise CommandError(label+' · проверьте исходные данные, двор и разновидности.')
        ordered = []
        for item in g[state]:
            row = by_name[item['variety']]
            for field,value in expected(item).items():
                require(getattr(row,field)==value, f'{label} ID {row.pk} · отличается {field}.')
            require(row.mint==g['mint'],label+' · отличается двор.')
            ordered.append(row)
        if country in ('slovenia','israel') and state=='before':
            for field in PHYSICAL:
                require(getattr(ordered[0],field)==getattr(ordered[1],field), label+' · отличается '+field)
            require(ordered[0].mintage is None, label+' · указан общий тираж.')
        found.append((g, state, ordered))
    return found


def snapshot(groups):
    ids = [r.pk for g,state,rows in groups for r in rows]
    require(len(ids)==len(set(ids)), 'Повтор ID.')
    result = {'issues': list(CoinIssue.objects.filter(pk__in=ids).order_by('pk').values())}
    si = [r.pk for g,state,rows in groups if g['key'][0] in ('slovenia','israel') for r in rows]
    for model in LINKS:
        query = model.objects.select_for_update().filter(issue_id__in=si).order_by('pk')
        if model==CoinSpecimen:
            query = query.values('id','issue_id','owner_id','sync_uuid','finish')
        else:
            query = query.values()
        result[model.__name__] = list(query)
    return json.loads(json.dumps(result,cls=DjangoJSONEncoder))


def single_delete(model,pk):
    count,_ = model.objects.filter(pk=pk).delete()
    require(count==1, f'Неожиданная зависимость {model.__name__} {pk}.')


def transfer(main, extra, apply, log, *, assign_bu=True):
    ids = (main,extra)
    def records(model,key):
        return {(getattr(x,key),x.issue_id):x for x in model.objects.select_for_update().filter(issue_id__in=ids)}
    wishes = records(CoinIssueWish,'owner_id')
    goals = records(HelperGoal,'owner_id')
    holds = records(HelperHold,'helper_id')
    specs = CoinSpecimen.objects.filter(issue_id__in=ids)
    log(f'ID {extra} → {main} · экземпляры {specs.count()}, желания {len(wishes)}, цели {len(goals)}, резервы {len(holds)}')
    for owner in sorted({k for k,i in wishes}|{k for k,i in goals}):
        left,right = [wishes.get((owner,i)) for i in ids]
        a,b = [goals.get((owner,i)) for i in ids]
        if left and right:
            require(not (a and a.quantity<0 or b and b.quantity<0),'Некорректная цель.')
            log('Две отметки «Хочу» · сохранить больший приоритет и объединить цели.')
            if apply:
                CoinIssueWish.objects.filter(pk=left.pk).update(priority=max(left.priority,right.priority))
                single_delete(CoinIssueWish,right.pk)
        elif right and apply:
            CoinIssueWish.objects.filter(pk=right.pk).update(issue_id=main)
        if (left and right) or (a and b):
            x,y = a.quantity if a else 1, b.quantity if b else 1
            q = x+y if x and y else 0
            require(q<=2147483647,'Слишком большая суммарная цель.')
            if apply:
                if a and b:
                    single_delete(HelperGoal,b.pk)
                if a or b:
                    HelperGoal.objects.filter(pk=(a or b).pk).update(issue_id=main,quantity=q)
                else:
                    HelperGoal.objects.create(owner_id=owner,issue_id=main,quantity=q)
        elif b and apply:
            HelperGoal.objects.filter(pk=b.pk).update(issue_id=main)
    for (helper,i),b in holds.items():
        if i!=extra:
            continue
        a = holds.get((helper,main))
        if a:
            require(not (a.trip and b.trip and a.packed!=b.packed),
                    f'ID {main} и {extra}: разная упаковка. Согласуйте статусы поездки.')
            require(a.quantity+b.quantity<=2147483647 and a.trip+b.trip<=a.quantity+b.quantity,
                    'Проверьте количество у помощника.')
            log('Совпали резервы · сложить количества и число монет в поездке.')
            if apply:
                HelperHold.objects.filter(pk=a.pk).update(quantity=a.quantity+b.quantity,
                    trip=a.trip+b.trip, packed=a.packed if a.trip else b.packed)
                single_delete(HelperHold,b.pk)
        elif apply:
            HelperHold.objects.filter(pk=b.pk).update(issue_id=main)
    if apply:
        if assign_bu:
            specs.filter(issue_id=extra, finish='').update(finish='BU')
        specs.filter(issue_id=extra).update(issue_id=main)
        require(not any(m.objects.filter(issue_id=extra).exists() for m in LINKS),'Остались связи.')
        single_delete(CoinIssue,extra)


def restore(data, current, *, find_groups=locate):
    require(data['after']==current,'После обновления данные изменились или копия от другой базы.')
    before = data['before']
    keep = {x['id'] for x in current['issues']}
    for row in before['issues']:
        if row['id'] not in keep:
            CoinIssue.objects.create(**row)
        else:
            CoinIssue.objects.filter(pk=row['id']).update(**{k:row[k] for k in FIELDS})
    for model in LINKS:
        old = {x['id']:x for x in before[model.__name__]}
        now = {x['id']:x for x in current[model.__name__]}
        for pk in now.keys()-old.keys():
            require(model==HelperGoal,'Посторонняя запись в копии.')
            single_delete(model,pk)
        for pk,row in old.items():
            if pk not in now:
                require(model!=CoinSpecimen,'Отсутствует экземпляр.')
                model.objects.create(**row)
            elif row!=now[pk]:
                if model==CoinSpecimen:
                    model.objects.filter(pk=pk).update(issue_id=row['issue_id'],finish=row['finish'])
                else:
                    model.objects.filter(pk=pk).update(**{k:v for k,v in row.items() if k!='id'})
    require(snapshot(find_groups())==before,'Проверка отката не пройдена.')


class Command(BaseCommand):
    help = 'Шаг 449 · без --apply только проверка.'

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
                data = signing.Signer(salt='mooneta.449').unsign_object(data['snapshot'])
            except (OSError,ValueError,TypeError,KeyError,AttributeError,signing.BadSignature) as e:
                raise CommandError(str(e)) from e
            require(data.get('step')==449 and data.get('after')==before,'Копия не соответствует текущим данным.')
            if apply:
                restore(data,before)
                log('Откат проверен.')
            else:
                log('Копия соответствует состоянию после шага 449. Без записи.')
            return
        todo = [(g,rows) for g,state,rows in groups if state=='before']
        if not todo:
            log('Проверено 50 групп. К изменению 0. Без записи.')
            return
        require(not apply or opts['backup'],'Укажите новый файл --backup вне сайта.')
        if apply:
            require(not opts['backup'].exists(),'Файл резервной копии уже существует.')
        merges = renamed = 0
        for g,rows in todo:
            if len(g['after'])==1:
                merges+=1
                transfer(rows[0].pk,rows[1].pk,apply,log)
            else:
                renamed+=len(rows)
            for row,item in zip(rows,g['after']):
                log(f"{g['key'][0]} {g['key'][-1]} {row.year} ID {row.pk} · {row.variety} → {item['variety'] or 'UNC + BU'}")
                if apply:
                    CoinIssue.objects.filter(pk=row.pk).update(**expected(item))
        log(f'Словения · объединений {merges}. Переименований {renamed}.')
        if not apply:
            log('Без записи.')
            return
        verified = locate()
        require(all(state=='after' for g,state,rows in verified),'Проверка результата не пройдена.')
        after = snapshot(verified)
        require(len(before['issues'])-len(after['issues'])==merges,'Расхождение количества выпусков.')
        require([x['id'] for x in before['CoinSpecimen']]==[x['id'] for x in after['CoinSpecimen']],
                'Изменился состав коллекций.')
        # Persist the original values and reversal guard before committing the transaction.
        try:
            with os.fdopen(os.open(opts['backup'],os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600),'w',encoding='utf-8') as f:
                token = signing.Signer(salt='mooneta.449').sign_object(
                    dict(step=449,before=before,after=after),compress=True)
                json.dump({'step':449,'snapshot':token},f)
                f.flush()
                os.fsync(f.fileno())
        except OSError as e:
            raise CommandError(str(e)) from e
        log(f"Проверено 50 групп. Копия {opts['backup']}")
