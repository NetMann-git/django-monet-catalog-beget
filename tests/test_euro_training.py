import json
from io import BytesIO, StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from django.contrib.auth import get_user_model
from django.core.management import call_command, CommandError
from django.test import TestCase, Client
from django.urls import reverse
from PIL import Image, ImageDraw

from apps.products.models import Country, Period, CurrencySystem, Denomination, CoinType, EuroTrainingPhoto


class TrainingTests(TestCase):
    def setUp(self):
        country = Country.objects.create(name="Испания", slug="spain")
        period = Period.objects.create(country=country, name="Евро", slug="euro")
        system = CurrencySystem.objects.create(period=period, name="Евро", slug="euro")
        d = Denomination.objects.create(currency_system=system, name="1 евро", slug="1-euro")
        self.coin = CoinType.objects.create(title="Портрет", denomination=d, category="1")
        self.url = reverse("euro_training_submit", args=[self.coin.pk])
        image = Image.new("RGB",(768,768),"darkgray")
        ImageDraw.Draw(image).ellipse((140,140,600,600), fill="yellow")
        data = BytesIO()
        exif = Image.Exif()
        exif[271] = "private device"
        image.save(data, format="JPEG", exif=exif)
        self.photo = data.getvalue()
        self.headers = dict(content_type="image/jpeg", HTTP_X_COIN_CONFIRMED="yes",
                            HTTP_X_EURO_CONSENT="mooneta-euro-362-v1")

    def test_explicit_consent(self):
        self.assertEqual(self.client.get(self.url).status_code,405)
        self.assertEqual(Client(enforce_csrf_checks=True).post(self.url,self.photo,**self.headers).status_code,403)
        for key in ["HTTP_X_COIN_CONFIRMED","HTTP_X_EURO_CONSENT"]:
            self.assertEqual(self.client.post(self.url,self.photo,**{**self.headers,key:""}).status_code,400)
        self.assertEqual(self.client.post(self.url,b"invalid",**self.headers).status_code,400)
        self.assertEqual(self.client.post(self.url,b"x"*660000,**self.headers).status_code,413)
        self.coin.category="2"
        self.coin.save()
        self.assertEqual(self.client.post(self.url,self.photo,**self.headers).status_code,400)
        self.assertFalse(EuroTrainingPhoto.objects.exists())

    def test_approval_and_export(self):
        self.assertEqual(self.client.post(self.url,self.photo,**self.headers).status_code,201)
        self.assertEqual(self.client.post(self.url,self.photo,**self.headers).status_code,409)
        obj = EuroTrainingPhoto.objects.get()
        self.assertFalse(obj.approved)
        self.assertFalse(Image.open(BytesIO(obj.jpeg)).getexif())
        detail = reverse("admin:products_eurotrainingphoto_change", args=[obj.pk])
        self.assertEqual(self.client.get(detail).status_code,302)
        admin = get_user_model().objects.create_superuser(username="reviewer",email="a@example.org",password="test")
        self.client.force_login(admin)
        self.assertContains(self.client.get(detail), "data:image/jpeg;base64,")
        with TemporaryDirectory() as folder:
            dest = Path(folder)/"training.zip"
            with self.assertRaises(CommandError):
                call_command("export_euro_training", output=str(dest))
            self.assertFalse(dest.exists())
            self.assertEqual(self.client.post(detail, {"approved":"on","_save":"1"}).status_code,302)
            call_command("export_euro_training", output=str(dest), stdout=StringIO())
            with ZipFile(dest) as z:
                labels = json.loads(z.read("labels.json"))
                self.assertEqual(labels[0]["coin_type"],self.coin.pk)
                self.assertEqual(z.read(labels[0]["file"]), obj.jpeg)
            with self.assertRaises(CommandError):
                call_command("export_euro_training", output=str(dest))


class EdgeTests(TestCase):
    def test_artificial_edge_removed(self):
        from apps.products.euro_border import neutralize, border_warning
        image = Image.new("RGB", (768, 768), "white")
        draw = ImageDraw.Draw(image)
        draw.ellipse((0, 0, 767, 767), fill=(90, 72, 50))
        draw.ellipse((90, 100, 670, 655), fill="gold")
        fixed = neutralize(image)
        self.assertEqual(fixed.getpixel((0, 0)), (90, 72, 50))
        self.assertEqual(fixed.getpixel((384, 384)), image.getpixel((384, 384)))
        self.assertEqual(fixed.tobytes(), neutralize(fixed).tobytes())
        draw.rectangle((0, 0, 383, 767), fill="black")
        self.assertIn("Неоднородная", border_warning(image))

    def test_outer_pixels_private(self):
        from apps.products.euro_border import neutralize
        photo = Image.new('RGB', (768, 768), 'gray')
        photo.putpixel((1, 1), (255, 0, 0))
        self.assertEqual(neutralize(photo).getpixel((1, 1)), (128, 128, 128))
