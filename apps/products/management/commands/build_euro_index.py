"""Publish a compact index of public catalogue faces. No collection data."""
import base64
import json
import math
import os
import tempfile
from urllib.parse import unquote
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db.models import Q
from PIL import Image, ImageOps

from ...coin_photos import coin_photos
from ...euro_finder import cents, VALUES
from ...models import CoinType, CoinIssue
from ...euro_marks import MARKS


def sample(image):
    """20 concentric rings, 72 angles, excluding the rim."""
    with Image.open(image) as src:
        im = ImageOps.exif_transpose(src).convert("RGBA")
    if max(im.size) > min(im.size)*1.25:
        raise ValueError("not a single face")
    bg = Image.new("RGB", im.size, "white")
    bg.paste(im, mask=im.getchannel("A"))
    thumb = ImageOps.fit(bg.convert("L"), (160, 160), method=Image.Resampling.LANCZOS)
    px = thumb.load()
    # Median outside edge along the axes of a centred catalogue photograph.
    bounds = []
    for dx, dy in [(1,0),(-1,0),(0,1),(0,-1)]:
        for offset in range(-6,7,3):
            for r in range(79,54,-1):
                if px[80+dx*r+dy*offset,80+dy*r+dx*offset] < 235:
                    bounds.append(r+1)
                    break
    radius = sorted(bounds)[len(bounds)//2] if bounds else 80
    values = bytearray()
    for ring in range(20):
        r = radius*(.10+.042*ring)
        for j in range(72):
            a = math.tau*j/72
            x, y = round(79.5+r*math.cos(a)), round(79.5+r*math.sin(a))
            values.append(sum(px[x+i,y+k] for i in (-1,0,1) for k in (-1,0,1))//9)
    if max(values)-min(values) < 12:
        raise ValueError("blank")
    return base64.b64encode(values).decode("ascii")


class Command(BaseCommand):
    help = "Индекс фотографий для определителя евро"

    def handle(self, **options):
        root = Path(settings.MEDIA_ROOT).resolve()
        coins = CoinType.objects.filter(
            Q(denomination__currency_system__slug="euro") |
            Q(denomination__currency_system__period__name="Европейский союз (Евро)"),
            category__in=["1","2"]
        ).exclude(denomination__currency_system__period__country__slug="eu").select_related(
            "denomination__currency_system__period__country").order_by("pk")
        rows, seen, skipped = [], {}, 0
        issues = {}
        for pk, year, mint in CoinIssue.objects.filter(coin_type__in=coins.order_by()).values_list(
                "coin_type_id", "year", "mint").order_by():
            if year:
                issues.setdefault(pk, {}).setdefault(str(year), set()).add(mint.strip())
        for coin in coins.iterator(chunk_size=100):
            unit = cents(coin.denomination)
            jubilee = coin.category == "2"
            if unit not in VALUES or (jubilee and unit != 200):
                continue
            period = coin.denomination.currency_system.period
            country = period.country
            faces = {p["side"]:p for p in coin_photos(coin, period)}
            face = faces.get("obverse")
            if not face:
                skipped += 1
                continue
            key = (unit, country.pk, coin.pk if jubilee else face["url"])
            if key in seen:
                for year, mints in issues.get(coin.pk, {}).items():
                    seen[key]["issues"].setdefault(year, set()).update(mints)
                continue
            try:
                if not face["url"].startswith(settings.MEDIA_URL):
                    raise ValueError("non-local")
                path = (root / unquote(face["url"][len(settings.MEDIA_URL):])).resolve()
                if not path.is_relative_to(root):
                    raise ValueError("outside media")
                signature = sample(path)
            except (OSError, ValueError, Image.DecompressionBombError):
                skipped += 1
                continue
            rows.append(dict(id=coin.pk, country=country.slug, name=country.name, title=coin.title,
                             label=VALUES[unit], years=coin.issue_range, unit=unit, jubilee=jubilee,
                             url=face["url"], signature=signature, issues=issues.get(coin.pk, {}),
                             marks=MARKS.get(country.slug, "")))
            seen[key] = rows[-1]
        for row in rows:
            row["issues"] = {y: sorted(mints) for y, mints in sorted(row["issues"].items())}
        if not rows:
            raise CommandError("Нет пригодных фото. Проверьте каталог и MEDIA_ROOT. Индекс не изменён.")
        target = root / "euro-faces-v1.json"
        with tempfile.NamedTemporaryFile(dir=root, delete=False) as tmp:
            tmp.write(json.dumps(rows, ensure_ascii=False, separators=(",",":")).encode())
        try:
            os.chmod(tmp.name, 0o644)
            os.replace(tmp.name, target)
        finally:
            Path(tmp.name).unlink(missing_ok=True)
        self.stdout.write(f"Эталонов: {len(rows)}. Пропущено: {skipped}. Индекс: {target}")
