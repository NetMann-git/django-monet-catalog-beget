"""Local read-only audit. Run history is separate from the catalog database."""
import json
import sqlite3
from .quality_corrections import corrections
from contextlib import closing
from pathlib import Path

from django.conf import settings
from django.contrib import admin
from django.core.files.storage import default_storage
from django.core.paginator import Paginator
from django.http import Http404, HttpResponse, HttpResponseBadRequest, HttpResponseRedirect
from django.shortcuts import render
from django.core.exceptions import SuspiciousFileOperation
from django.utils import timezone
from django.views.decorators.http import require_http_methods

from .catalog_quality import audit, fingerprint, LABELS, ERRORS, GRADES
from .coin_photos import coin_photos, media_photo_path
from .models import CoinType, CoinIssue, CoinIssueWish, CoinSpecimen
from .models.coin_helper import HelperGoal, HelperHold
from .templatetags.euro_local import local_training


def exists(name):
    try:
        return default_storage.exists(media_photo_path(name))
    except (ValueError,OSError,SuspiciousFileOperation):
        return False


def cards():
    types=CoinType.objects.select_related('denomination__currency_system__period__country').prefetch_related('issues')
    for t in types.order_by('pk').iterator(chunk_size=250):
        d=t.denomination
        s=d.currency_system
        p=s.period
        photos=dict(t.catalog_photos) if isinstance(t.catalog_photos,dict) else {}
        for side in ('obverse','reverse','edge'):
            field=getattr(t,side+'_image')
            if field:
                photos[side]={'path':field.name}
        if p.country.slug=='austria' and p.slug=='ucoin-311':
            try:
                for photo in coin_photos(t,p):
                    if photo['side'] not in photos:
                        photos[photo['side']]={'path':photo['url'].removeprefix(settings.MEDIA_URL)}
            except (TypeError,KeyError,ValueError):
                pass
        attrs=('mintage',*GRADES,*(k+'_unknown' for k in GRADES))
        yield dict(pk=t.pk,country=p.country.slug,period=p.slug,period_years=p.catalog_years,
                   country_name=p.country.name,period_name=f'{p.country.name} · {p.name} {p.catalog_years}',
                   currency=s.slug,denomination=d.slug,catalog_number=t.catalog_number,
                   fields={k:getattr(t,k) for k in ('title','category','metal','weight_g','diameter_mm','thickness_mm','source_url')},
                   category=t.get_category_display(),photos=photos,
                   issues=[dict(pk=i.pk,year=i.year,mint=i.mint,variety=i.variety,
                                fields={k:getattr(i,k) for k in attrs}) for i in t.issues.all()])


def scan(db):
    result=db.execute('INSERT INTO runs(stamp) VALUES (?)',(timezone.localtime().strftime('%d.%m.%Y %H:%M:%S'),))
    run=result.lastrowid
    def add(pk,country,period,kind,title,code,message,key):
        db.execute('INSERT INTO findings VALUES (?,?,?,?,?,?,?,?,?)',
                   (run,pk,country,period,kind,title,code,message,fingerprint([key,code,message])))
    previous=None
    for c,code,message in audit(cards(),exists):
        if c is not previous:
            key=fingerprint(c)
            previous=c
        add(c['pk'],c['country_name'],c['period_name'],c['category'],
            c['catalog_number']+' · '+c['fields']['title'],code,message,key)
    for model,field,target in [(CoinIssue,'coin_type_id',CoinType)]+[
            (m,'issue_id',CoinIssue) for m in (CoinSpecimen,CoinIssueWish,HelperHold,HelperGoal)]:
        broken=model.objects.exclude(**{field+'__in':target.objects.values('pk')}).order_by('pk')
        for pk in broken.values_list('pk',flat=True).iterator():
            add(0,'—','—','—',model._meta.label,'link',f'ID {pk} · нет связанной записи',model._meta.label)
    db.execute('UPDATE runs SET types=?, issues=? WHERE id=?',(CoinType.objects.count(),CoinIssue.objects.count(),run))
    db.execute('INSERT INTO correction_runs VALUES (?,?)', (run, json.dumps(corrections(), ensure_ascii=False)))
    return run


def export(request,rows,fmt):
    if fmt=='html':
        response=render(request,'admin/quality_export.html',{'rows':rows})
    else:
        from openpyxl import Workbook
        from openpyxl.cell import WriteOnlyCell
        wb=Workbook(write_only=True)
        ws=wb.create_sheet('Контроль каталога')
        ws.append(['ID типа','Страна','Период','Чекан','Монета','Проверка','Описание','Проверено вручную','Уровень'])
        for r in rows:
            cells=[]
            for k in ('pk','country','period','kind','title','label','message','checked','level'):
                cell=WriteOnlyCell(ws,value=str(r[k]))
                cell.data_type='s'
                cells.append(cell)
            ws.append(cells)
        response=HttpResponse(content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
        wb.save(response)
    response['Content-Disposition']=f'attachment; filename="mooneta-quality.{fmt}"'
    return response


@require_http_methods(['GET','POST'])
def center(request):
    if not settings.DEBUG or not local_training(request):
        raise Http404
    if request.method == "POST" and request.POST.get("action") == "compare465":
        from .quality_compare import compare
        return compare(request)
    folder=Path(getattr(settings,'CATALOG_QUALITY_DIR',Path.home()/'.mooneta-quality'))
    folder.mkdir(mode=0o700,parents=True,exist_ok=True)
    with closing(sqlite3.connect(folder/'history.sqlite3',timeout=15)) as db,db:
        db.row_factory=sqlite3.Row
        db.executescript("""
        CREATE TABLE IF NOT EXISTS runs(id INTEGER PRIMARY KEY,stamp TEXT,types INTEGER,issues INTEGER);
        CREATE TABLE IF NOT EXISTS findings(run INTEGER,pk INTEGER,country TEXT,period TEXT,kind TEXT,
          title TEXT,code TEXT,message TEXT,token TEXT);
        CREATE INDEX IF NOT EXISTS byrun ON findings(run);
        CREATE TABLE IF NOT EXISTS correction_runs(run INTEGER PRIMARY KEY, report TEXT);
        CREATE TABLE IF NOT EXISTS reviewed(token TEXT PRIMARY KEY);
        """)
        if request.method=='POST' and request.POST.get('action')=='scan':
            return HttpResponseRedirect('?run='+str(scan(db)))
        runs=db.execute('SELECT * FROM runs ORDER BY id DESC').fetchall()
        q=request.GET.copy()
        selected=q.get('run',str(runs[0]['id']) if runs else '')
        run=next((x for x in runs if str(x['id'])==selected),None)
        if selected and not run:
            raise Http404
        rows=[]
        archived=None
        if run:
            saved=db.execute('SELECT report FROM correction_runs WHERE run=?',(run['id'],)).fetchone()
            if saved:
                archived=json.loads(saved[0])
            rows=[dict(x,label=LABELS[x['code']],level='error' if x['code'] in ERRORS else 'warning')
                  for x in db.execute("""SELECT f.*, r.token IS NOT NULL AS checked FROM findings f
                  LEFT JOIN reviewed r ON f.token=r.token WHERE f.run=? ORDER BY f.rowid""",(run['id'],))]
            q['run']=selected
        if request.method=='POST':
            action=request.POST.get('action')
            token=request.POST.get('token')
            if action not in ('mark','undo') or not any(r['token']==token for r in rows):
                return HttpResponseBadRequest()
            db.execute('INSERT OR IGNORE INTO reviewed VALUES (?)' if action=='mark'
                       else 'DELETE FROM reviewed WHERE token=?',(token,))
            return HttpResponseRedirect('?'+q.urlencode()+'#results')
    filters=[]
    for field,name in [('country','Страна'),('period','Период'),('kind','Вид чекана')]:
        filters.append((field,name,sorted({r[field] for r in rows}),q.get(field)))
    rows=[r for r in rows if all(not val or r[k]==val for k,_,_,val in filters)]
    reviewed=sum(r['checked'] for r in rows)
    state=q.get('state','open')
    rows=[r for r in rows if state=='all' or bool(r['checked'])==(state=='checked')]
    errors=sum(r['level']=='error' for r in rows)
    summary=[(k,v,sum(r['code']==k for r in rows)) for k,v in LABELS.items()]
    if q.get('code'):
        rows=[r for r in rows if r['code']==q['code']]
    if q.get('level'):
        rows=[r for r in rows if r['level']==q['level']]
    if q.get('format') in ('html','xlsx'):
        return export(request,rows,q['format'])
    page=Paginator(rows,40).get_page(q.get('page'))
    q.pop('page',None)
    return render(request,'admin/quality_center.html',dict(admin.site.each_context(request),
        corrections=corrections(), archived_corrections=archived,
        title='Контроль качества каталога',runs=runs,run=run,filters=filters,summary=summary,
        page=page,query=q.urlencode(),state=state,reviewed=reviewed,errors=errors,
        total=sum(v for _,_,v in summary),q=q))
