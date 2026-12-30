import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZipFile

from django.contrib.auth import get_user_model
from django.core.management import CommandError
from django.test import TestCase, Client
from django.urls import reverse

from apps.products.coin_sync_api import token_hash
from apps.products.euro_training import CONSENT
from apps.products.euro_training_sync import download
from apps.products.models import Country, Period, CurrencySystem, Denomination, CoinType, EuroTrainingPhoto


class PanelTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        cfg = self.settings(MOONETA_SYNC_HOME=str(self.root), MOONETA_SYNC_CLIENT_DIR=self.root,
                            ALLOWED_HOSTS=['localhost', 'testserver'])
        cfg.enable()
        self.addCleanup(cfg.disable)
        self.user = get_user_model().objects.create_superuser(username='admin', password='testing')
        self.key = 'a' * 64
        (self.root / 'device.json').write_text(json.dumps(dict(user=self.user.pk, username='admin',
                                                               hash=token_hash(self.key))))
        (self.root / 'baseline.json').write_text(json.dumps(dict(users=dict(local='admin', server='admin'))))
        self.client.force_login(self.user)
        self.url = reverse('admin:euro_training_check')
        self.api = reverse('collection_sync_api')
        self.local = dict(HTTP_HOST='localhost')
        country = Country.objects.create(name='Испания', slug='spain')
        period = Period.objects.create(country=country, name='Евро', slug='euro')
        system = CurrencySystem.objects.create(period=period, name='Евро', slug='euro')
        d = Denomination.objects.create(currency_system=system, name='1 евро', slug='1-euro')
        self.coin = CoinType.objects.create(title='Портрет', denomination=d, category='1')

    def add(self, i, approved=True, consent=CONSENT):
        data = str(i).encode()
        return EuroTrainingPhoto.objects.create(coin=self.coin, approved=approved, consent=consent,
                                               jpeg=data, fingerprint=hashlib.sha256(data).hexdigest())

    def remote(self, key, **data):
        response = self.client.post(self.api, data, content_type='application/json', secure=True,
                                    HTTP_X_MOONETA_KEY=key)
        if response.status_code != 200:
            raise CommandError(response.json()['error'])
        return response.json()

    def test_api(self):
        for i in range(7):
            self.add(i)
        self.add(7, False)
        self.add(8, consent='old')
        dest = self.root / 'training.zip'
        self.assertEqual(download(self.remote, self.key, 'admin', dest, lambda txt: None), 7)
        with ZipFile(dest) as z:
            self.assertEqual(len(json.loads(z.read('labels.json'))), 7)
            self.assertEqual(len(z.namelist()), 8)

    def test_revocation(self):
        photo = self.add(1)
        def revoke(txt):
            photo.approved = False
            photo.save()
        with self.assertRaisesRegex(CommandError, 'изменился'):
            download(self.remote, self.key, 'admin', self.root / 'private.zip', revoke)

    def test_denied(self):
        for key, username in [('b'*64, 'admin'), (self.key, 'owner')]:
            with self.assertRaises(CommandError):
                self.remote(key, username=username, action='training_index')
        self.user.is_superuser = False
        self.user.save()
        with self.assertRaises(CommandError):
            self.remote(self.key, username='admin', action='training_index')
        self.assertEqual(self.client.get(self.url, **self.local).status_code, 403)

    def test_empty(self):
        with self.assertRaisesRegex(CommandError, 'нет одобренных'):
            download(self.remote, self.key, 'admin', self.root / 'private.zip', print)

    def test_panel(self):
        self.assertContains(self.client.get(reverse('admin:index'), **self.local), 'Обучение нейросети')
        self.assertContains(self.client.get(self.url, **self.local), 'Получить фото')
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.assertEqual(self.client.get(self.url, REMOTE_ADDR='192.0.2.1', **self.local).status_code, 403)
        csrf = Client(enforce_csrf_checks=True)
        csrf.force_login(self.user)
        self.assertEqual(csrf.post(self.url, **self.local).status_code, 403)

    def test_click(self):
        from apps.products import euro_training_panel as panel
        with patch.object(panel, '_jobs', {}), patch.object(panel, '_lock') as lock, patch.object(panel.threading, 'Thread') as thread:
            lock.acquire.side_effect = [True, False]
            for _ in range(2):
                self.assertEqual(self.client.post(self.url, **self.local).status_code, 302)
            thread.return_value.start.assert_called_once()
            self.assertContains(self.client.get(self.url, **self.local), 'Запрашиваем')

    def test_gallery(self):
        from apps.products import euro_training_history as history
        from django.http import Http404
        from PIL import Image
        media = self.root / 'media'
        media.mkdir()
        Image.new('RGB', (40, 40), 'gray').save(media / 'ref.jpg')
        index = media / 'index.json'
        index.write_text(json.dumps([dict(signature=str(i), id=i, country='de', name='Germany',
                                         title=str(i), unit=1, label='Cent', jubilee=False,
                                         url='/media/ref.jpg') for i in range(6)]))
        report = dict(index_sha256=hashlib.sha256(index.read_bytes()).hexdigest(), baseline_sha256='test',
                      control=[dict(file='photos/1.jpg', target=0, raw=[0,1,2,3,4], before=[1,0,2,3,4])])
        (self.root / 'report.json').write_text(json.dumps(report))
        path = self.root / 'test.zip'
        with ZipFile(path, 'w') as archive:
            archive.writestr('labels.json', json.dumps([dict(file='photos/1.jpg', id=1, country='de',
                                                             title='0', category='1')]))
            archive.writestr('photos/1.jpg', (media / 'ref.jpg').read_bytes())
        uid = self.user.pk
        with self.settings(MEDIA_ROOT=media):
            for _ in range(2):
                history.save(uid, path, self.root, index, dict(count=1, rows=[dict(k='1', after='0%')]))
            (media / 'ref.jpg').unlink()
            response = self.client.get(self.url, {'change':'down','unit':'1','status':'errors'}, **self.local)
            self.assertContains(response, 'Ухудшилось')
            self.assertContains(response, 'Фото №1')
            self.assertEqual(len(response.context['history']), 2)
            run = response.context['job']['run']
            for img in ('p0','r0'):
                self.assertEqual(self.client.get(self.url, dict(run=run, image=img), **self.local).status_code, 200)
            with self.assertRaises(Http404):
                history.image(uid + 1, run, 'p0')
            self.assertNotContains(self.client.get(self.url, dict(change='up'), **self.local), 'Фото №1')
            self.assertEqual(self.client.post(self.url, dict(action='delete', run=run), **self.local).status_code, 403)
            self.client.post(self.url, dict(action='delete', run=run, confirmed='yes'), **self.local)
            self.assertEqual(len(history.gallery(uid, {})['history']), 1)
            self.assertEqual(self.client.get(self.url, dict(run=run, image='p0'), **self.local).status_code, 404)

    def test_training_button(self):
        from apps.products import euro_training_panel as panel
        self.assertContains(self.client.get(self.url, **self.local), 'Переобучить нейросеть')
        with patch.object(panel, '_jobs', {}), patch.object(panel, '_lock'), patch.object(panel.threading, 'Thread') as thread:
            self.client.post(self.url, {'action':'train'}, **self.local)
            self.assertIs(thread.call_args.kwargs['args'][-1], True)
            self.client.post(self.url, **self.local)
            self.assertIs(thread.call_args.kwargs['args'][-1], False)

    def test_training_small(self):
        from apps.products import euro_training_panel as panel
        with self.settings(MEDIA_ROOT=self.root), patch.object(panel, '_jobs', {}), patch.object(panel, '_lock'), \
                patch.object(panel.vault, 'credential', return_value='test'), patch.object(panel, 'download', return_value=1), \
                patch.object(panel, 'verify') as verify:
            (self.root / 'euro-faces-v1.json').touch()
            panel.worker(self.user.pk, 'test', 'admin', True)
            self.assertIn('других типов', panel._jobs[self.user.pk]['error'])
            verify.assert_not_called()

    def test_training_result(self):
        from apps.products import euro_training_panel as panel
        score = dict(before=1, after=2, total=2)
        report = dict(training=[['a',1],['b',2]], control=[dict(target=0),dict(target=0)],
                      duplicates=0, scores={'1':score,'5':score}, processing={})
        with patch.object(panel.subprocess, 'run') as run:
            run.return_value.returncode = 0
            dest = self.root / 'report.json'
            dest.write_text(json.dumps(report))
            result = panel.verify('archive', self.root, 'index', True)
            self.assertNotIn('--check-only', run.call_args.args[0])
            self.assertEqual(result['rows'][0]['delta'], '+50.0 п.п.')
            self.assertTrue(result['small'])
            report['control'][0]['target'] = 1
            dest.write_text(json.dumps(report))
            with self.assertRaises(CommandError):
                panel.verify('archive', self.root, 'index', True)

    def model_case(self):
        from django.conf import settings
        from apps.products import euro_model_versions as versions
        from apps.products import euro_training_history as history
        old = (settings.BASE_DIR / versions.ASSET).read_bytes()
        new = b'// MOONeta 364\n' + old.split(b'\n',1)[1]
        cfg = self.settings(BASE_DIR=self.root / 'project', MEDIA_ROOT=self.root / 'media')
        cfg.enable()
        self.addCleanup(cfg.disable)
        asset = settings.BASE_DIR / versions.ASSET
        asset.parent.mkdir(parents=True)
        asset.write_bytes(old)
        settings.MEDIA_ROOT.mkdir()
        (settings.MEDIA_ROOT / 'euro-faces-v1.json').write_bytes(b'[]')
        run = '0'*20 + '-' + 'a'*32
        folder = history.directory(self.user.pk)
        folder.mkdir(parents=True)
        path = folder / (run + '.zip')
        record = dict(trained=True, run=run, model=versions.digest(old), candidate=versions.digest(new),
                      index=versions.index_hash())
        with ZipFile(path,'w') as z:
            z.writestr('summary',json.dumps(record))
            z.writestr('baseline.js',old)
            z.writestr('euro-network.js',new)
        form = dict(action='apply_model',run=run,active=record['model'],candidate=record['candidate'],confirmed='yes')
        return versions, asset, path, form, old, new

    def test_apply_and_restore(self):
        versions, asset, path, form, old, new = self.model_case()
        self.client.post(self.url, dict(form, confirmed=''), **self.local)
        self.assertEqual(asset.read_bytes(),old)
        self.assertEqual(self.client.post(self.url, form, **self.local).status_code,302)
        self.assertEqual(asset.read_bytes(),new)
        saved = versions.last(self.user.pk)
        self.client.post(self.url, form, **self.local)
        self.assertEqual(versions.last(self.user.pk),saved)
        path.unlink()
        undo = dict(action='rollback_model',confirmed='yes',active=saved['after'],backup=saved['id'])
        self.client.post(self.url,undo,**self.local)
        self.assertEqual(asset.read_bytes(),old)
        self.assertFalse(versions.status(self.user.pk,{})['undo'])

    def test_reject_stale_and_corrupted(self):
        versions, asset, path, form, old, new = self.model_case()
        from django.conf import settings
        index = settings.MEDIA_ROOT / 'euro-faces-v1.json'
        index.write_bytes(b'{}')
        self.client.post(self.url,form,**self.local)
        self.assertEqual(asset.read_bytes(),old)
        index.write_bytes(b'[]')
        self.client.post(self.url,form,**self.local)
        saved = versions.last(self.user.pk)
        undo = dict(action='rollback_model',confirmed='yes',active=saved['after'],backup=saved['id'])
        asset.write_bytes(b'external change')
        self.client.post(self.url,undo,**self.local)
        self.assertEqual(asset.read_bytes(),b'external change')
        asset.write_bytes(new)
        (versions.folder(self.user.pk)/(saved['id']+'.js')).write_bytes(b'broken')
        self.client.post(self.url,undo,**self.local)
        self.assertEqual(asset.read_bytes(),new)
        with self.assertRaises(CommandError):
            versions.validate(new+b'alert(1)')

    def test_backup_failure(self):
        versions, asset, path, form, old, new = self.model_case()
        with patch.object(versions,'atomic',side_effect=OSError):
            self.client.post(self.url,form,**self.local)
        self.assertEqual(asset.read_bytes(),old)

    def test_multi_diagnostic_excluded(self):
        from apps.products.euro_training_history import wide_stats
        def stage(version, hit):
            return dict(limit=version, position=1 if hit else None, hit=hit, near=hit,
                        unit=True, valid=True, time=10)
        group = [dict(control=True, passes=[stage(377,False),stage(378,False)],
                      forced=dict(similarity=1,hit=True)),
                 dict(control=False, passes=[stage(377,False),stage(378,True)])]
        both, control = wide_stats(group, multi=True)
        self.assertEqual(both['rows'][1]['fixed'],1)
        self.assertEqual(control['rows'][1]['cells'][1],'0/1 · 0.0%')
        self.assertEqual([r['limit'] for r in both['rows']], [377,378])

    def test_wide_stats(self):
        from apps.products.euro_training_history import wide_stats
        def photo(control):
            passes = [dict(limit=k, position=1 if (k>8)==control else None, hit=(k>8)==control,
                           near=(k>8)==control, unit=True, valid=True, time=k*10) for k in (8,16,32,64)]
            return dict(control=control, chosen=16 if control else 8, passes=passes)
        all_rows, control = wide_stats([photo(True),photo(False)])
        self.assertEqual((all_rows['size'],control['size']), (2,1))
        self.assertEqual([r['lost'] for r in all_rows['rows']], [0,1,1,1,0])
        self.assertEqual([r['fixed'] for r in control['rows']], [0,1,1,1,1])
        self.assertEqual(all_rows['rows'][-1]['ms'],120)
        self.assertEqual(all_rows['rows'][-1]['cells'][1], '2/2 · 100.0%')

    def test_rank_tables_separate_control(self):
        from apps.products.euro_training_history import ranking_stats
        def photo(control):
            metrics = {k:dict(hit=control == (k == 'margin'), near=True, unit=True)
                       for k in ('original','adaptive','uncapped','margin')}
            return dict(control=control, metrics=metrics)
        both, control = ranking_stats([photo(True),photo(False)])
        self.assertEqual((both['size'],control['size']), (2,1))
        self.assertEqual([t['rows'][-1]['lost'] for t in (both,control)], [1,0])
        self.assertEqual(control['rows'][-1]['fixed'],1)

    def test_catalog_buttons(self):
        from apps.products import euro_training_panel as panel
        self.assertContains(self.client.get(self.url, **self.local), 'Создать варианты')
        with patch.object(panel,'_lock'), patch.object(panel,'_jobs',{}), patch.object(panel.threading,'Thread') as thread:
            self.client.post(self.url,dict(action='generate',amount='6',limit='12'),**self.local)
            self.assertIs(thread.call_args.kwargs['target'],panel.catalog_worker)
            self.client.post(self.url,dict(action='catalog_contour',token='saved'),**self.local)
            self.assertEqual(thread.call_args.kwargs['args'][1:], ('catalog_contour',None,None,'saved'))
            self.client.post(self.url,dict(action='catalog_edge',token='saved'),**self.local)
            self.assertEqual(thread.call_args.kwargs['args'][1:], ('catalog_edge',None,None,'saved'))
            self.client.post(self.url,dict(action='catalog_joint',token='saved'),**self.local)
            self.assertEqual(thread.call_args.kwargs['args'][1:], ('catalog_joint',None,None,'saved'))
            self.client.post(self.url,dict(action='catalog_multi',token='saved'),**self.local)
            self.assertEqual(thread.call_args.kwargs['args'][1:], ('catalog_multi',None,None,'saved'))
            self.client.post(self.url,dict(action='catalog_wide',token='saved'),**self.local)
            self.assertEqual(thread.call_args.kwargs['args'][1:], ('catalog_wide',None,None,'saved'))
            self.client.post(self.url,dict(action='catalog_ranks',token='saved'),**self.local)
            self.assertEqual(thread.call_args.kwargs['args'][1:], ('catalog_ranks',None,None,'saved'))
            self.client.post(self.url,dict(action='catalog_register',token='saved'),**self.local)
            self.assertEqual(thread.call_args.kwargs['args'][1:], ('catalog_register',None,None,'saved'))
        self.assertEqual(self.client.get(self.url,dict(variant='1')).status_code,403)

    def test_scale_600_resume(self):
        from apps.products import euro_scale as scale, euro_scale_report as reports
        from contextlib import contextmanager
        uid=self.user.pk
        old=scale.variants.dataset(uid)
        old.parent.mkdir(parents=True,exist_ok=True)
        old.write_bytes(b'original-72')
        refs=[dict(signature=str(i),unit=unit,country='xx',name='Страна',title=str(i),
                   label=str(unit),jubilee=False)
              for i,unit in enumerate(scale.UNITS*15)]
        cfg=dict(kind='all',units=list(scale.UNITS),amount=6,limit=100)
        plan=scale.choose(refs,cfg)
        self.assertEqual(len(set(plan)),100)
        counts=[sum(refs[i]['unit']==u for i in plan) for u in scale.UNITS]
        self.assertLessEqual(max(counts)-min(counts),1)
        key=scale.start(uid,cfg)
        calls=[]
        @contextmanager
        def fake_engine(*args):
            def predict(blob):
                calls.append(blob)
                return dict(order=[0,1,2],limit=8,valid=True,ms=10)
            yield predict
        def progress(n,total,eta):
            if n==17:
                scale.pause(uid,key)
        with patch.object(scale,'catalog',return_value=(refs,list(range(len(refs))),'a')) as cat, \
                patch.object(scale,'engine',fake_engine),patch.object(scale,'thumbnail',return_value=b'jpg'), \
                patch.object(scale.variants,'sample',side_effect=str),patch.object(scale.variants,'face',return_value=1), \
                patch.object(scale.variants,'render',side_effect=lambda coin,seed,n:(f'{seed}-{n}'.encode(),
                    dict(tilt=.9,quality=95,background=n))):
            scale.run(uid,key,progress)
            self.assertEqual(reports.summary(uid,key)['done'],17)
            scale.pause(uid,key,False)
            cat.return_value=(refs,[],'b')
            with self.assertLogs(scale.logger,level='ERROR'):
                scale.run(uid,key,progress)
            self.assertEqual(len(calls),17)
            cat.return_value=(refs,list(range(len(refs))),'a')
            scale.run(uid,key,progress)
        self.assertEqual(len(calls),600)
        self.assertEqual(len(set(calls)),600)
        self.assertTrue(reports.summary(uid,key)['finished'])
        self.assertEqual(old.read_bytes(),b'original-72')
        self.assertEqual(reports.report(uid,key,{'status':'all'})['gallery'].paginator.count,600)
        self.assertContains(self.client.get(self.url,dict(scale=key),**self.local),'600 / 600')
        self.assertEqual(self.client.get(self.url,dict(scale=key,asset='photo',num='600'),**self.local).content,calls[-1])
        self.assertEqual(self.client.get(self.url,dict(scale=key,asset='photo',num='../1'),**self.local).status_code,404)
        self.assertEqual(self.client.get(self.url,dict(scale=key)).status_code,403)
        with self.assertRaises(scale.Http404):
            scale.path_for(uid+1,key)

        source_hash=hashlib.sha256(scale.path_for(uid,key).read_bytes()).digest()
        paired_key=scale.compare_start(uid,key)
        observed=[]
        @contextmanager
        def replay(refs,files,mode):
            self.assertEqual(mode,'paired')
            def predict(blob):
                observed.append(blob)
                return dict(previous=[0,1,2],order=[1,0,2],limit=8,valid=True,old_ms=10,ms=11,
                            candidates=[],reason='test')
            yield predict
        with patch.object(scale,'catalog',return_value=(refs,list(range(len(refs))),'a')), \
                patch.object(scale,'engine',replay),patch.object(scale,'thumbnail',return_value=b'jpg'), \
                patch.object(scale.variants,'render',side_effect=AssertionError('regenerated')):
            def stop(n,total,eta):
                if n==17:
                    scale.pause(uid,paired_key)
            scale.run(uid,paired_key,stop)
            self.assertEqual(len(observed),17)
            scale.pause(uid,paired_key,False)
            scale.run(uid,paired_key,stop)
        self.assertEqual(calls,observed)
        self.assertEqual(source_hash,hashlib.sha256(scale.path_for(uid,key).read_bytes()).digest())
        result=reports.report(uid,paired_key,{'status':'all'})
        self.assertEqual(result['comparison']['mismatch'],0)
        for matrix in result['matrices']:
            self.assertEqual(sum(c['n'] for line in matrix['lines'] for c in line['cells']),600)
        cell=reports.report(uid,paired_key,dict(status='all',a='1',b='2',matrix='after'))
        self.assertEqual(cell['gallery'].paginator.count,counts[0]*6)
        self.assertContains(self.client.get(self.url,dict(scale=paired_key),**self.local),'Матрица номиналов')

        self.assertContains(self.client.get(self.url,dict(scale=paired_key),**self.local),'Сравнить 380 и 381 на этих 600 фото')
        chosen_key=scale.compare_start(uid,paired_key,known=True)
        seen=[]
        @contextmanager
        def chosen(refs,files,mode):
            self.assertEqual(mode,'unit381')
            def predict(blob,unit,reverse):
                seen.append(blob)
                self.assertEqual(reverse,bool(len(seen)%2))
                ids=[i for i,r in enumerate(refs) if int(r['unit'])==unit]
                return dict(previous=[1,0,2],order=ids,limit=8,valid=True,old_ms=12,ms=6,
                            candidates=[],reason='selected')
            yield predict
        with patch.object(scale,'catalog',return_value=(refs,list(range(len(refs))),'a')), \
                patch.object(scale,'engine',chosen),patch.object(scale,'thumbnail',return_value=b'jpg'), \
                patch.object(scale.variants,'render',side_effect=AssertionError('regenerated')):
            scale.run(uid,chosen_key,lambda n,*_:scale.pause(uid,chosen_key) if n==20 else None)
            self.assertEqual(len(seen),20)
            scale.pause(uid,chosen_key,False)
            scale.run(uid,chosen_key,lambda *_:None)
        self.assertEqual(seen,calls)
        self.assertEqual(reports.report(uid,chosen_key,{})['comparison']['ratio'],'2.00')
        self.assertContains(self.client.get(self.url,dict(scale=chosen_key),**self.local),'380 → 381')

        page=self.client.get(self.url,dict(scale=chosen_key),**self.local)
        self.assertContains(page,'Сравнить три режима нейросети на этих 600 фото')
        with self.assertRaises(scale.CommandError):
            scale.network_start(uid,paired_key)
        study=scale.network_start(uid,chosen_key)
        before=hashlib.sha256(scale.path_for(uid,chosen_key).read_bytes()).digest()
        replayed=[]
        @contextmanager
        def triple(refs,files,mode):
            self.assertEqual(mode,'network388')
            def predict(blob,unit,sequence):
                self.assertEqual(sequence,len(replayed))
                replayed.append(blob)
                ids=[i for i,r in enumerate(refs) if int(r['unit'])==unit]
                return [dict(order=order,shortlist=ids,ms=10+i,limit=8,valid=True,ellipse=True,
                             details=[dict(delta=0,similarity=.5)]*len(order))
                        for i,order in enumerate([ids[::-1],ids,ids])]
            yield predict
        with patch.object(scale,'catalog',return_value=(refs,list(range(len(refs))),'a')), \
                patch.object(scale,'engine',triple),patch.object(scale,'thumbnail',return_value=b'jpg'), \
                patch.object(scale.variants,'render',side_effect=AssertionError('regenerated')):
            scale.run(uid,study,lambda n,*_:scale.pause(uid,study) if n==13 else None)
            self.assertEqual(replayed,calls[:13])
            scale.pause(uid,study,False)
            scale.run(uid,study,lambda *_:None)
        self.assertEqual(replayed,calls)
        self.assertEqual(before,hashlib.sha256(scale.path_for(uid,chosen_key).read_bytes()).digest())
        info=reports.report(uid,study,{})
        self.assertEqual(info['network']['drift'],0)
        self.assertEqual(info['gallery'].paginator.count,reports.report(uid,chosen_key,{'status':'errors'})['gallery'].paginator.count)
        lines=info['network']['groups'][0]['lines']
        self.assertEqual([x['ms'] for x in lines],[10,11,12])
        self.assertEqual(lines[1]['lost'],0)
        page=self.client.get(self.url,dict(scale=study,status='archive',force='1'),**self.local)
        self.assertContains(page,'Усиленный')
        self.assertContains(page,'Совместить все ошибки 381')
        self.assertContains(page,'euro-forced.js')
        self.assertNotContains(self.client.get(self.url,dict(scale=chosen_key),**self.local),'euro-forced.js')
        for row in info['gallery']:
            self.assertContains(page,f'data-right="?scale={study}&amp;asset=ref&amp;num={row["target"]}"')
            self.assertContains(page,f'data-wrong="?scale={study}&amp;asset=ref&amp;num={row["archive"]["first"]}"')
        self.assertContains(self.client.get(self.url,dict(scale=study,group='control'),**self.local),'только контроль')

        self.assertContains(page,'Сравнить контуры 381 и 394')
        geo=scale.geometry_start(uid,study)
        seen=[]
        @contextmanager
        def geometry(refs,files,mode):
            self.assertEqual(mode,'geometry394')
            def predict(blob,unit,reverse):
                seen.append(blob)
                ids=[i for i,r in enumerate(refs) if int(r['unit'])==unit]
                return dict(previous=ids,order=ids,limit=8,valid=True,old_ms=10,ms=12,
                            geometry=dict(initial=.1,similarity=.85,chosen='Цвет',options=[],
                                          attempts=[dict(name='Цвет',value=.85,valid=True)]),
                            candidates=[],reason='Цвет')
            yield predict
        with patch.object(scale,'catalog',return_value=(refs,list(range(len(refs))),'a')), \
                patch.object(scale,'engine',geometry),patch.object(scale,'thumbnail',return_value=b'jpg'), \
                patch.object(scale.variants,'render',side_effect=AssertionError('regenerated')):
            scale.run(uid,geo,lambda n,*_:scale.pause(uid,geo) if n==13 else None)
            self.assertEqual(seen,calls[:13])
            scale.pause(uid,geo,False)
            scale.run(uid,geo,lambda *_:None)
        self.assertEqual(seen,calls)
        result=reports.report(uid,geo,{'status':'historical'})
        self.assertEqual(result['comparison']['retried'],600)
        self.assertEqual(result['gallery'].paginator.count,info['gallery'].paginator.count)
        self.assertContains(self.client.get(self.url,dict(scale=geo),**self.local),'381 → 394')
        with self.assertRaises(scale.CommandError):
            scale.geometry_start(uid,geo)

    def test_direct_394_all_fresh_resume(self):
        from apps.products import euro_scale as s, euro_scale_report as reports
        from contextlib import contextmanager
        from zipfile import ZipFile
        uid = self.user.pk
        archive = s.variants.dataset(uid)
        archive.parent.mkdir(parents=True,exist_ok=True)
        with ZipFile(archive,'w') as z:
            z.writestr('photos/1.jpg',b'old')
        old = archive.read_bytes()
        refs = [dict(signature=str(i),unit=u,country='xx',name='Страна',title=str(i),
                     label=str(u),jubilee=i%2) for i,u in enumerate(s.UNITS*2)]
        seen = set()
        @contextmanager
        def fake(refs, files, mode):
            self.assertEqual(mode,'geometry394')
            def predict(blob,unit):
                self.assertNotIn(blob,seen)
                self.assertNotEqual(blob,b'old')
                seen.add(blob)
                return dict(order=[s.UNITS.index(unit)],previous=[0],old_ms=1,valid=True,
                            geometry=dict(attempts=[],chosen='Исходный'),ms=2)
            yield predict
        def render(coin,seed,n):
            return str(seed).encode(),dict(tilt=.9,quality=95,background=n%6)
        with patch.object(s,'catalog',return_value=(refs,list(range(len(refs))),'a')), \
                patch.object(s,'engine',fake),patch.object(s,'thumbnail',return_value=b'jpg'), \
                patch.object(s.variants,'sample',side_effect=str),patch.object(s.variants,'face',return_value=1), \
                patch.object(s.variants,'render',side_effect=render):
            key = s.direct_start(uid)
            s.run(uid,key,lambda n,*_:s.pause(uid,key) if n==3 else None)
            self.assertEqual(reports.summary(uid,key)['done'],3)
            s.pause(uid,key,False)
            s.run(uid,key,lambda *_:None)
            self.assertEqual(len(seen),96)
            before = s.path_for(uid,key).read_bytes()
            second = s.direct_start(uid)
            s.run(uid,second,lambda *_:None)
            self.assertEqual(len(seen),192)
            self.assertEqual(before,s.path_for(uid,key).read_bytes())
            self.assertEqual(old,archive.read_bytes())
            result = reports.report(uid,key,{})
            self.assertTrue(result['scale_job']['finished'])
            self.assertNotIn('comparison',result)
            self.assertContains(self.client.get(self.url,dict(scale=key),**self.local),'Точность 394')
            self.assertIn(s.hashlib.sha256(b'old').digest(),s.previous_images(uid))
            self.assertEqual(len(s.previous_images(uid)),193)

    def test_phone_photos(self):
        import io
        from contextlib import contextmanager
        from django.core.files.uploadedfile import SimpleUploadedFile
        from PIL import Image
        from apps.products import euro_real as real, euro_scale as s, euro_scale_report as reports
        refs=[dict(unit=20,name='Ватикан',country='va',title='Тип '+str(i),
                   label='20 центов',jubilee=False,url='/media/a.jpg') for i in range(2)]
        def photo(color):
            buf=io.BytesIO()
            Image.new('RGB',(180,150),color).save(buf,'JPEG')
            return SimpleUploadedFile('test.jpg',buf.getvalue())
        def send(colors,labels=('0','1'),stamp='abc'):
            return self.client.post(self.url,dict(action='scale_real',stamp=stamp,target=labels,
                                    photos=[photo(c) for c in colors]),**self.local)
        uid=self.user.pk
        calls=[]
        @contextmanager
        def fake(refs,files,mode):
            self.assertEqual(mode,'geometry394')
            def predict(blob,unit):
                calls.append(unit)
                return dict(order=[1,0],previous=[0],limit=8,valid=True,ms=11,
                            geometry=dict(attempts=[],chosen='Исходный'))
            yield predict
        with patch.object(real,'catalog',return_value=(refs,[0,1],'abc')), \
                patch.object(s,'engine',fake),patch.object(s,'thumbnail',return_value=b'pic'), \
                patch('apps.products.euro_training_panel.threading.Thread') as thread:
            thread.return_value.start.side_effect=lambda:thread.call_args.kwargs['target'](*thread.call_args.kwargs['args'])
            self.assertContains(self.client.get(self.url,dict(real=1),**self.local),'Выберите снимки')
            self.assertEqual(send(['red','red']).status_code,400)
            self.assertEqual(send(['red','blue'],('1','8')).status_code,400)
            self.assertEqual(send(['red','blue'],stamp='stale').status_code,400)
            self.assertFalse(reports.listing(uid))
            response=send(['red','blue'])
            self.assertEqual(response.status_code,302)
            self.assertEqual(calls,[20,20])
            key=reports.listing(uid)[0]['key']
            result=reports.report(uid,key,{})
            self.assertEqual(result['overall'][0]['hit'],'1/2 · 50.0%')
            self.assertEqual(result['overall'][0]['near'],'2/2 · 100.0%')
            self.assertEqual(reports.report(uid,key,{'status':'errors'})['gallery'].paginator.count,1)
            page=self.client.get(response.url,**self.local)
            self.assertContains(page,'Первые пять ответов')
            self.assertNotContains(page,'Искусственные снимки')
            self.assertNotContains(page,'Сравнить 378')
            with self.assertRaises(s.CommandError):
                s.geometry_start(uid,key)

    def test_wifi_receiver(self):
        import io
        import ipaddress
        import http.client
        import threading
        import time
        from PIL import Image
        from apps.products import coin_wifi as wifi
        # The port is ephemeral, and the tests never bind a LAN interface.
        network = ipaddress.ip_network('127.0.0.0/8')
        s = wifi.Receiver('127.0.0.1',network,(1,'s'),(1,20),port=0)
        t = threading.Thread(target=s.listen,daemon=True)
        t.start()
        self.addCleanup(t.join,2)
        self.addCleanup(s.photos.clear)
        self.addCleanup(setattr,s,'active',False)
        def post(path,key,blob=b'',unit='20',origin=None):
            c = http.client.HTTPConnection('127.0.0.1',s.server_port,timeout=3)
            try:
                c.request('POST',path,blob,{'X-Camera':key,'X-Unit':unit,'Origin':origin or s.origin})
                response = c.getresponse()
                return response.status,json.loads(response.read())
            finally:
                c.close()
        ticket=s.ticket
        self.assertEqual(post('/pair','wrong')[0],403)
        self.assertEqual(post('/pair',ticket,origin='http://elsewhere')[0],403)
        status,pair=post('/pair',ticket)
        self.assertEqual(status,200)
        token=pair['token']
        self.assertEqual(post('/pair',ticket)[0],403)
        self.assertEqual(post('/admin/',token)[0],403)
        self.assertEqual(post('/photo',ticket)[0],403)
        self.assertEqual(post('/photo',token,b'not an image')[0],400)
        buf=io.BytesIO()
        Image.new('RGB',(250,250),'blue').save(buf,'JPEG')
        self.assertEqual(post('/photo',token,buf.getvalue(),'200')[0],400)
        self.assertEqual(post('/photo',token,buf.getvalue()),(200,dict(num=1)))
        self.assertTrue(post('/photo',token,buf.getvalue())[1]['duplicate'])
        self.assertEqual(len(s.photos),1)
        self.assertEqual(s.photos[0][0],20)
        s.expires=time.monotonic()-1
        self.assertFalse(s.live())

    def test_wifi_panel(self):
        from apps.products import coin_wifi as wifi
        page=self.client.post(self.url,{'wifi':'list'},HTTP_HOST='localhost',REMOTE_ADDR='192.168.1.8')
        self.assertEqual(page.status_code,403)
        with patch.object(wifi,'interfaces',return_value={}):
            self.assertEqual(self.client.post(self.url,{'wifi':'list'},**self.local).json()['addresses'],[])
            self.assertEqual(self.client.post(self.url,{'wifi':'start','ip':'0.0.0.0'},**self.local).status_code,400)
        self.assertEqual(self.client.post(self.url,{'wifi':'poll','id':'bad'},**self.local).status_code,403)

    def test_scale_matrix_legacy(self):
        from apps.products import euro_scale_report as reports
        rows=[dict(num=i,unit=u,answer='Германия · 2 евроцента · Дубовая ветвь',country='Германия')
              for i,u in enumerate(('1 цент','2 цента','5 центов'))]
        reports.annotated(rows)
        self.assertEqual(reports.matrix(rows)['missing'],0)
        self.assertEqual(reports.collisions(rows,{i:b'same' for i in range(3)})['unavoidable'],2)
        self.assertEqual(reports.cents('2 евро'),200)
        self.assertEqual(reports.cents('20 евроцентов'),20)

    def test_scale_controls(self):
        from apps.products import euro_training_panel as panel, euro_scale_report as reports
        self.assertContains(self.client.get(self.url,**self.local),'Масштабная проверка')
        with patch.object(panel,'_jobs',{}), patch.object(panel,'_lock'), patch.object(panel.threading,'Thread') as thread:
            response=self.client.post(self.url,dict(action='scale_start',limit=100,amount=6,kind='all'),**self.local)
            key=response.url.split('scale=')[1]
            self.assertEqual(thread.call_args.kwargs['args'],(self.user.pk,key))
            self.client.post(self.url,dict(action='scale_pause',scale=key),**self.local)
            self.assertTrue(reports.summary(self.user.pk,key)['pause'])
            self.client.post(self.url,dict(action='scale_resume',scale=key),**self.local)
            self.assertFalse(reports.summary(self.user.pk,key)['pause'])

    def test_catalog_dataset(self):
        from apps.products import euro_variants as variants
        from PIL import Image, ImageDraw
        from io import BytesIO
        try:
            import numpy
        except ImportError:
            self.skipTest('NumPy нужен на ПК')
        media = self.root / 'media'
        media.mkdir()
        photo = media / 'test.jpg'
        source = Image.new('RGB',(480,480),'white')
        ImageDraw.Draw(source).ellipse((10,10,470,470), fill='gold',outline='black',width=30)
        ImageDraw.Draw(source).rectangle((170,180,270,300),fill='red')
        source.save(photo)
        original = photo.read_bytes()
        row = dict(id=1,country='de',title='test',jubilee=False,label='1 евро',
                   signature=variants.sample(photo),url='/media/test.jpg')
        index = media / 'index.json'
        index.write_text(json.dumps([row,row,dict(row,url='/media/../bad',signature='invalid')]))
        with self.settings(MEDIA_ROOT=media):
            variants.create(self.user.pk,index,2,12,lambda message: None)
            dest = variants.dataset(self.user.pk)
            with ZipFile(dest) as z:
                labels = json.loads(z.read('labels.json'))
                self.assertEqual(len(labels),2)
                self.assertEqual(labels[0]['signature_hash'],labels[1]['signature_hash'])
                self.assertNotEqual(z.read(labels[0]['file']),z.read(labels[1]['file']))
                self.assertEqual(Image.open(BytesIO(z.read(labels[0]['file']))).size,(768,768))
                self.assertNotIn('consent',labels[0])
            self.assertEqual(self.client.get(self.url,dict(variant=1),**self.local).status_code,200)
            self.assertEqual(photo.read_bytes(),original)
            saved=dest.read_bytes()
            index.write_text('[]')
            with self.assertRaises(CommandError):
                variants.create(self.user.pk,index,2,12,print)
            self.assertEqual(dest.read_bytes(),saved)
