from django.test import TestCase
from django.urls import reverse

from apps.products.models import Country, Period, CurrencySystem, Denomination, CoinType, CoinIssue
from apps.products.euro_finder import cents, VALUES


class EuroFinderTests(TestCase):
    def setUp(self):
        self.url = reverse("euro_finder")
        country = Country.objects.create(name="Испания", slug="spain")
        period = Period.objects.create(country=country, name="Евро", slug="coin-5")
        self.system = CurrencySystem.objects.create(period=period, name="Евро", slug="euro")
        self.unit = Denomination.objects.create(currency_system=self.system, name="1 евро", slug="1-euro")
        self.coin("Первый портрет", "old.jpg", [2001, 2003])
        self.coin("Новый портрет", "new.jpg", [2015, 2016])
        self.coin("Юбилейный", "jubilee.jpg", [2015], "2")

    def coin(self, name, img, years, category="1"):
        coin = CoinType.objects.create(title=name, denomination=self.unit, category=category,
                                       obverse_image=img, reverse_image="common.jpg")
        for year in years:
            CoinIssue.objects.create(coin_type=coin, year=year, title=name)
        return coin

    def test_public_faces(self):
        self.assertContains(self.client.get(reverse("coin_directory")), self.url)
        page = self.client.get(self.url)
        self.assertContains(page, f'class="coin-home__nav-link" href="{self.url}">Определитель евро</a>')
        self.assertContains(page, 'id="ef-content"')
        self.assertContains(page, 'class="ef-pick"', count=8)
        self.assertContains(page, "common.jpg")
        self.assertNotContains(page, "old.jpg")
        for value, label in VALUES.items():
            self.assertEqual(cents(Denomination(name=label)), value)
        self.assertIsNone(cents(Denomination(name="1,5 евро", slug="1-5-euro")))

    def test_types_and_filter(self):
        page = self.client.get(self.url, {"value":100})
        self.assertContains(page, "old.jpg")
        self.assertContains(page, "new.jpg")
        self.assertNotContains(page, "jubilee.jpg")
        self.assertContains(page, "2001, 2003")
        self.assertNotContains(self.client.get(self.url, {"value":100, "year":2002}), "old.jpg")
        page = self.client.get(self.url, {"value":100, "year":2015, "country":"spain"})
        self.assertNotContains(page, "old.jpg")
        self.assertContains(page, "Новый портрет")
        # Only the two denomination pickers use the common face.
        self.assertContains(page, "common.jpg", count=2)
        self.assertNotIn("common.jpg", page.content.decode().split('id="ef-results"')[1].split('id="ef-view"')[0])
        self.assertNotContains(page, "Юбилейный")

    def test_shared_image_combined_and_missing(self):
        self.coin("Повтор", "old.jpg", [2004])
        c = self.coin("Обе стороны", "", [])
        c.catalog_photos = {"obverse_reverse":{"path":"both.jpg"}}
        c.issue_range = "2007–2009"
        c.save()
        self.coin("Нет фото", "", [2017])
        page = self.client.get(self.url, {"value":100})
        self.assertContains(page, "old.jpg", count=2)
        self.assertContains(page, "Нет фото в каталоге")
        self.assertContains(page, "Обе стороны на одном фото")
        self.assertContains(self.client.get(self.url, {"value":100,"year":2008}), "both.jpg")
        self.system.slug = "other"
        self.system.save()
        self.assertNotContains(self.client.get(self.url, {"value":100}), "old.jpg")

    def test_combined_marks(self):
        params = dict(value=100, year=2015, country="spain", motif="portrait", legend="es paÑ")
        page = self.client.get(self.url, params)
        self.assertContains(page, 'new.jpg')
        self.assertNotContains(page, 'old.jpg')
        self.assertNotContains(page, 'jubilee.jpg')
        for change in [dict(motif="bird"), dict(legend="EIRE"), dict(year=2002)]:
            self.assertNotContains(self.client.get(self.url, {**params, **change}), 'new.jpg')

    def test_legend_and_design_changes(self):
        from apps.products.euro_marks import matches, normalize, motifs
        coin = self.coin("Франциск", "face.jpg", [2017])
        coin.obverse_legend = "ÉCOLE · R F"
        for text in ("ecole", "rf"):
            self.assertTrue(matches("example", coin, text, None, set()))
        self.assertTrue(matches("ireland", coin, normalize("EIRE"), None, set()))
        self.assertFalse(matches("finland", coin, "fi", 2006, {2006, 2007}))
        self.assertIn("bird", motifs("andorra", 1, coin))
        self.assertIn("animal", motifs("andorra", 1, coin))
        for start, key in [(2014,"portrait"), (2017,"arms")]:
            coin.issue_range = str(start)
            self.assertIn(key, motifs("vatican", 1, coin))

    def test_quick_year_controls(self):
        page = self.client.get(self.url, dict(value=100, year=2015))
        self.assertContains(page, 'data-quick="2015" aria-pressed="true"')
        self.assertContains(page, 'data-quick="2001"')
        self.assertNotContains(page, 'data-quick="2002"')
        self.assertContains(page, 'inputmode="numeric"')
        self.assertContains(page, 'Сохранить номинал')
        self.assertContains(page, 'Следующая монета')
        self.assertContains(page, 'select name="year"')
        self.assertNotContains(self.client.get(self.url), 'data-quick=')

    def test_jubilee_scope(self):
        self.unit.name, self.unit.slug = "2 евро", "2-euro"
        self.unit.save()
        self.coin("Другой сюжет", "jubilee.jpg", [2015], "2")
        self.coin("Коллекционная", "collector.jpg", [2015], "3")
        params = dict(kind="jubilee", value=1, year=2015, country="spain")
        page = self.client.get(self.url, params)
        self.assertEqual(len(page.context["cards"]), 2)
        self.assertNotContains(page, 'collector.jpg')
        self.assertNotContains(page, 'new.jpg')
        self.assertNotContains(page, 'ef-motifs')
        self.assertContains(page, 'data-quick="2015"')
        self.assertEqual(len(self.client.get(self.url, {**params, "legend":"СЮЖЕТ"}).context["cards"]), 1)
        self.assertFalse(self.client.get(self.url, {**params, "year":2016}).context["cards"])
        self.assertFalse(self.client.get(self.url, dict(kind="jubilee", country="spain", legend="нет такого")).context["cards"])

    def test_jubilee_excludes_other_values(self):
        self.assertFalse(self.client.get(self.url, dict(kind="jubilee")).context["cards"])

    def test_compare_local_controls(self):
        for params in ({}, {"value":100}, {"kind":"jubilee"}):
            page = self.client.get(self.url, params)
            count = 2 if params else 1
            self.assertContains(page, 'capture="environment"', count=count)
            self.assertContains(page, 'type="file"', count=count*2)
            self.assertContains(page, 'euro-compare.js')
            if params:
                self.assertContains(page, 'data-zoom')
                self.assertContains(page, 'data-angle')
                self.assertContains(page, 'data-align')

    def test_photo_index(self):
        import base64
        import json
        import tempfile
        from io import StringIO
        from pathlib import Path
        from django.core.management import call_command, CommandError
        from PIL import Image, ImageDraw

        with tempfile.TemporaryDirectory() as folder, self.settings(MEDIA_ROOT=folder, MEDIA_URL='/media/'):
            root = Path(folder)
            im = Image.new('RGB', (260,260), 'white')
            ImageDraw.Draw(im).rectangle((95,35,135,210), fill='black')
            im.save(root/'old.jpg')
            im.save(root/'jubilee.jpg')
            (root/'new.jpg').write_bytes(b'bad')
            call_command('build_euro_index', stdout=StringIO())
            target = root/'euro-faces-v1.json'
            original = target.read_bytes()
            rows = json.loads(original)
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]['url'], '/media/old.jpg')
            self.assertEqual(rows[0]['marks'], 'ESPAÑA')
            self.assertEqual(set(rows[0]['issues']), {'2001','2003'})
            self.assertEqual(len(base64.b64decode(rows[0]['signature'])), 1440)
            (root/'old.jpg').unlink()
            with self.assertRaises(CommandError):
                call_command('build_euro_index', stdout=StringIO())
            self.assertEqual(target.read_bytes(), original)
            self.unit.name = '2 евро'
            self.unit.save()
            call_command('build_euro_index', stdout=StringIO())
            self.assertTrue(json.loads(target.read_bytes())[0]['jubilee'])
            self.assertContains(self.client.get(self.url), '/media/euro-faces-v1.json')

    def test_guided_capture(self):
        for params in ({}, {"value":100}, {"kind":"jubilee"}):
            page = self.client.get(self.url, params)
            self.assertContains(page, 'id="ev-camera"', count=1)
            self.assertContains(page, 'id="ev-result"', count=1)
            self.assertContains(page, 'euro-capture.js')
            self.assertContains(page, 'Обычная камера')
            self.assertContains(page, 'playsinline')

    def test_recognition_unit_and_confidence(self):
        for params in ({}, {"value":100}, {"kind":"jubilee"}):
            page = self.client.get(self.url, params)
            self.assertContains(page, 'id="em-unit"', count=1)
            copies=2 if params else 1
            self.assertContains(page,'data-euro-unit=',count=8*copies)
            self.assertContains(page,'disabled data-camera',count=copies)
            self.assertContains(page,'disabled data-file',count=copies)
            self.assertContains(page, 'class="em-confidence"', count=1)
            options = page.content.decode().split('id="em-unit">', 1)[1].split('</select>', 1)[0]
            self.assertEqual(options.count('<option'), 9)
            for unit, name in VALUES.items():
                self.assertIn(f'<option value="{unit}">{name}</option>', options)

    def test_local_ocr_controls(self):
        for params in ({}, {"kind":"jubilee"}):
            page = self.client.get(self.url, params)
            self.assertContains(page, 'ocr360/tesseract.min.js')
            self.assertContains(page, 'data-read')
            for key in ('year', 'country', 'mint'):
                self.assertContains(page, f'data-field="{key}"')
                self.assertContains(page, f'data-part="{key}"')

    def test_browser_network(self):
        import json
        from django.contrib.staticfiles import finders
        from pathlib import Path
        model = Path(finders.find("products/js/euro-network.js")).read_text(encoding="utf-8")
        weights = json.loads(model.split("window.euroWeights = ")[1].strip().rstrip(";"))
        self.assertEqual(weights["version"], 1)
        self.assertEqual(len(weights["mean"]), 20)
        self.assertTrue(all(x > 0 for x in weights["std"]))
        self.assertEqual(len(weights["w"]), 16)
        self.assertTrue(all(len(row) == 20 for row in weights["w"]))
        self.assertEqual(len(weights["v"]), 16)
        for params in ({}, {"value":100}, {"kind":"jubilee"}):
            page = self.client.get(self.url, params)
            self.assertContains(page, 'id="em-network"', count=1)
            html = page.content.decode()
            self.assertLess(html.index("euro-network.js"), html.index("euro-match.js"))
