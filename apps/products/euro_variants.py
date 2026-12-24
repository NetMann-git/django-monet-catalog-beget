"""Reproducible, offline examples from indexed national faces only."""
import hashlib
import io
import json
import os
import tempfile
from pathlib import Path
from urllib.parse import unquote
from zipfile import ZipFile

from PIL import Image, ImageDraw, ImageFilter, ImageOps
from django.conf import settings
from django.core.management import CommandError
from django.utils import timezone

from .euro_training_history import directory
from .management.commands.build_euro_index import sample

PROFILES = (
    (244, 238, 223), (59, 66, 75), (151, 110, 75), (78, 118, 110),
    (174, 178, 185), (38, 41, 47),
)


def dataset(uid):
    return directory(uid) / 'catalog' / 'variants.zip'


def checksum(data):
    return hashlib.sha256(data).hexdigest()


def face(path, preserve=False):
    with Image.open(path) as src:
        rgba = ImageOps.exif_transpose(src).convert('RGBA')
    base = Image.new('RGB', rgba.size, 'white')
    base.paste(rgba, mask=rgba.getchannel('A'))
    square = ImageOps.fit(base, (640, 640), method=Image.Resampling.LANCZOS)
    gray = square.convert('L')
    radii = []
    for dx, dy in ((1,0), (-1,0), (0,1), (0,-1)):
        for off in range(-24,25,12):
            for r in range(319,215,-1):
                if gray.getpixel((320+dx*r+dy*off, 320+dy*r+dx*off)) < 235:
                    radii.append(r+1)
                    break
    if len(radii) < 10:
        raise ValueError('Не найден край')
    radius = sorted(radii)[len(radii)//2]
    coin = square.crop((320-radius, 320-radius, 320+radius, 320+radius))
    mask = Image.new('L', coin.size)
    ImageDraw.Draw(mask).ellipse((1,1,coin.width-2,coin.height-2), fill=255)
    if preserve:
        # Keep shallow notches open. Remove only white background reached
        # from the outside, never flecks of reflected light on the portrait.
        import math
        points = []
        for i in range(1440):
            a = math.tau*i/1440
            c, s = math.cos(a), math.sin(a)
            for r in range(radius-1, int(radius*.925), -1):
                x, y = int(radius+r*c), int(radius+r*s)
                if min(coin.getpixel((x,y))) < 231:
                    break
            points.append((x,y))
        mask = Image.new('L', coin.size)
        ImageDraw.Draw(mask).polygon(points, fill=255)
    coin.putalpha(mask.filter(ImageFilter.GaussianBlur(1.2)))
    return coin


def render(coin, seed, n):
    import numpy as np
    rng = np.random.default_rng(seed+n)
    style = n % len(PROFILES)
    angle = float((rng.uniform(-20,20) + n*59) % 360)
    tilt = float(rng.uniform(.96,1) if style == 0 else rng.uniform(.78,.97))
    diameter = int(rng.integers(470,642))
    layer = coin.rotate(angle, resample=Image.Resampling.BICUBIC)
    layer = layer.resize((diameter, round(diameter*tilt)), Image.Resampling.LANCZOS)
    layer = layer.rotate(float(rng.uniform(-35,35)), resample=Image.Resampling.BICUBIC, expand=True)
    x,y = (768-layer.width)//2 + int(rng.integers(-25,26)), (768-layer.height)//2 + int(rng.integers(-25,26))
    bg = Image.new('RGB', (768,768), PROFILES[style])
    shadow = layer.getchannel('A').filter(ImageFilter.GaussianBlur(10)).point(lambda v:v*.38)
    bg.paste((20,16,12),(x+8,y+12,x+8+layer.width,y+12+layer.height),shadow)
    bg.paste(layer,(x,y),layer)
    # Smooth directional illumination, highlights and sensor noise.
    yy,xx = np.ogrid[-1:1:768j,-1:1:768j]
    az = rng.uniform(0, 2*np.pi)
    light = (xx*np.cos(az)+yy*np.sin(az))*rng.uniform(.08,.32)+rng.uniform(.79,1.14)
    rgb = np.asarray(bg)*light[:,:,None]
    if style in (2,4,5):
        d = (xx-rng.uniform(-.45,.45))**2+(yy-rng.uniform(-.45,.45))**2
        rgb += (rng.uniform(38,88)*np.exp(-d/.07))[:,:,None]
    rgb += rng.normal(0, (1,3,6,2,4,8)[style], (768,768,1))
    image = Image.fromarray(np.clip(rgb,0,255).astype('uint8'))
    blur = (0,.4,.7,1.2,.3,.85)[style]
    if blur:
        image = image.filter(ImageFilter.GaussianBlur(blur))
    quality = (95,86,74,63,90,52)[style]
    buf = io.BytesIO()
    image.save(buf, 'JPEG', quality=quality)
    return buf.getvalue(), dict(rotation=round(angle,2), tilt=round(tilt,3), quality=quality, background=style)


def create(uid, index, variants, limit, progress):
    if variants not in (2, 6, 12) or limit not in (12, 50, 0):
        raise CommandError('Проверьте параметры генерации.')
    target = dataset(uid)
    target.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    raw = index.read_bytes()
    root = Path(settings.MEDIA_ROOT).resolve()
    groups = [[], []]
    seen, skipped = set(), 0
    for row in json.loads(raw):
        sig = checksum(row['signature'].encode())
        if sig in seen:
            continue
        if not row['url'].startswith(settings.MEDIA_URL):
            skipped += 1
            continue
        path = (root / unquote(row['url'][len(settings.MEDIA_URL):])).resolve()
        if not path.is_relative_to(root) or not path.is_file():
            skipped += 1
            continue
        seen.add(sig)
        groups[int(sig,16)%5 == 0].append((sig,path,row))
    # Interleave holdout and training groups so a small trial covers both.
    for group in groups:
        group.sort(key=lambda t:t[0], reverse=True)
    labels, counts = [], [0,0]
    with tempfile.NamedTemporaryFile(dir=target.parent,delete=False) as tmp:
        pending = Path(tmp.name)
    try:
        with ZipFile(pending,'w') as z:
            while any(groups) and (not limit or sum(counts)<limit):
                group = int(sum(counts)%5 == 2)
                if not groups[group]:
                    group = 1-group
                sig,path,row = groups[group].pop()
                try:
                    if sample(path) != row['signature']:
                        raise ValueError
                    coin = face(path, str(row.get("unit")) == "20")
                except (ValueError,OSError,Image.DecompressionBombError):
                    skipped += 1
                    continue
                for n in range(variants):
                    blob, params = render(coin,int(sig[:16],16),n)
                    num = len(labels)+1
                    name = f'photos/{num}.jpg'
                    z.writestr(name,blob)
                    labels.append(dict(id=num,file=name,coin_type=row['id'],country=row['country'],
                        title=row['title'],category='2' if row['jubilee'] else '1', denomination=row['label'],
                        origin='catalog-369',signature_hash=sig,variant=params))
                counts[group] += 1
                progress(f'Обработано эталонов — {sum(counts)}. Создано вариантов — {len(labels)}.')
            if not labels:
                raise CommandError('Нет подходящих фото. Проверьте media и пересоберите индекс build_euro_index.')
            meta = dict(date=timezone.localtime().strftime('%d.%m.%Y %H:%M'), count=len(labels),
                        sources=sum(counts), skipped=skipped, train=counts[0], control=counts[1],
                        ready=counts[0]>=2 and counts[1]>=1, variants=variants,index=checksum(raw),
                        token=checksum(json.dumps(labels).encode()))
            z.writestr('labels.json',json.dumps(labels,ensure_ascii=False))
            z.writestr('catalog.json',json.dumps(meta))
        if index.read_bytes()!=raw:
            raise CommandError('Индекс изменился во время генерации. Повторите запуск.')
        os.replace(pending,target)
    finally:
        pending.unlink(missing_ok=True)
