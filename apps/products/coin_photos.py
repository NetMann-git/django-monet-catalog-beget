from django.core.files.storage import default_storage


def media_photo_path(path):
    # Older import manifests include the former static namespace.
    return path.removeprefix("products/")


ECB_TERMS = "https://www.ecb.europa.eu/services/using-our-site/disclaimer/html/index.en.html"
SUTTNER = (
    "suttner.jpg", "Европейский центральный банк",
    "https://www.ecb.europa.eu/euro/coins/html/at.en.html", "Условия ЕЦБ", ECB_TERMS,
)
ROME = (
    "rome.jpg", "Европейский центральный банк",
    "https://www.ecb.europa.eu/euro/coins/comm/html/comm_2007.en.html", "Условия ЕЦБ", ECB_TERMS,
)
FIRST_MAP = (
    "first-map.jpg", "Mark Morgan",
    "https://commons.wikimedia.org/wiki/File:2_Euro_common_face_(Old_Design)_(5133941308).jpg",
    "CC BY 2.0", "https://creativecommons.org/licenses/by/2.0/",
)
SECOND_MAP = (
    "second-map.jpg", "Colitem", "https://commons.wikimedia.org/wiki/File:2_euro_stempelglans_1.jpg",
    "CC BY-SA 4.0", "https://creativecommons.org/licenses/by-sa/4.0/",
)
AUSTRIA_EURO_PHOTOS = {
    "KM# 3089": {"obverse": (SUTTNER, "Экземпляр 2003 года"), "reverse": (FIRST_MAP, "Первая карта")},
    "KM# 3143": {
        "obverse": (SUTTNER, "Дизайн аверса на примере монеты 2003 года"),
        "reverse": (SECOND_MAP, "Вторая карта"),
    },
    "KM# 3150": {"obverse": (ROME, ""), "reverse": (SECOND_MAP, "Вторая карта")},
}


PHOTO_SIDES = {"obverse": "Аверс", "reverse": "Реверс", "edge": "Гурт"}
COMBINED_PHOTO_SIDE = "obverse_reverse"
ALTERNATE_PHOTO_SIDES = {f"{side}_alternate": label for side, label in PHOTO_SIDES.items()}


def coin_photos(coin_type, period):
    denomination = coin_type.denomination
    stock = {}
    if (period.country.slug, period.slug, denomination.currency_system.slug, denomination.slug) == (
        "austria", "ucoin-311", "euro", "2-euro",
    ):
        stock = AUSTRIA_EURO_PHOTOS.get(coin_type.catalog_number, {})

    for side, label in PHOTO_SIDES.items():
        uploaded = getattr(coin_type, f"{side}_image")
        if uploaded:
            yield {"side": side, "label": label, "url": uploaded.url}
        elif side in coin_type.catalog_photos:
            photo = coin_type.catalog_photos[side]
            yield {**photo, "side": side, "label": label, "url": default_storage.url(media_photo_path(photo["path"]))}
        elif side in stock:
            asset, note = stock[side]
            filename, credit, source, terms, terms_url = asset
            yield {
                "side": side, "label": label, "url": default_storage.url(f"coins/austria/{filename}"),
                "note": note, "credit": credit, "source": source, "terms": terms, "terms_url": terms_url,
            }

    if photo := coin_type.catalog_photos.get(COMBINED_PHOTO_SIDE):
        yield {
            **photo, "side": COMBINED_PHOTO_SIDE, "label": "Аверс и реверс",
            "url": default_storage.url(media_photo_path(photo["path"])),
        }

    for key, label in ALTERNATE_PHOTO_SIDES.items():
        if photo := coin_type.catalog_photos.get(key):
            yield {**photo, "side": key.removesuffix("_alternate"), "label": label,
                   "url": default_storage.url(media_photo_path(photo["path"]))}


def coin_face_cover(coin_type, period):
    faces = {}
    for photo in coin_photos(coin_type, period):
        faces.setdefault(photo["side"], photo)
    cover = [faces[side] for side in ("obverse", "reverse") if side in faces]
    if len(cover) < 2 and COMBINED_PHOTO_SIDE in faces:
        return [faces[COMBINED_PHOTO_SIDE]]
    return cover
