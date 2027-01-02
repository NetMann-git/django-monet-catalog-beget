import json
from collections import Counter
from pathlib import Path, PurePosixPath

from django.core.files.storage import default_storage
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.core.validators import URLValidator
from django.db import models, transaction

from apps.products.coin_photos import (
    ALTERNATE_PHOTO_SIDES, COMBINED_PHOTO_SIDE, PHOTO_SIDES, media_photo_path,
)
from apps.products.models import CoinIssue, CoinType, Denomination
from apps.products.varieties447 import guard_import
from apps.products.plan449 import guard449
from apps.products.plan457 import guard457


UNKNOWN_MINTAGE_FIELDS = {"mintage_unc_unknown", "mintage_bu_unknown", "mintage_proof_unknown"}
TYPE_KEY = ("country", "period", "currency", "denomination", "catalog_number")
ISSUE_KEY = ("year", "mint", "variety")


def record(value, required, optional=()):
    if not isinstance(value, dict):
        raise ValueError("Ожидался объект JSON.")
    missing = set(required) - value.keys()
    extra = value.keys() - set(required) - set(optional)
    if missing or extra:
        raise ValueError(f"Отсутствуют поля {sorted(missing)}; неизвестные поля {sorted(extra)}.")
    return value


def attributes(model, data, excluded):
    if not isinstance(data, dict):
        raise ValueError("fields должен быть объектом JSON.")
    fields = {
        field.name: field for field in model._meta.fields
        if field.editable and not field.is_relation and not isinstance(field, models.FileField)
        and field.name not in excluded
    }
    cleaned = {}
    for name, value in data.items():
        if name not in fields:
            raise ValueError(f"Неизвестная характеристика {name}.")
        field = fields[name]
        if isinstance(field, (models.CharField, models.TextField)) and not isinstance(value, str):
            raise ValueError(f"Поле {name} должно быть строкой.")
        if isinstance(field, models.BooleanField) and type(value) is not bool:
            raise ValueError(f"Поле {name} должно быть логическим значением.")
        if isinstance(field, models.IntegerField) and value is not None and type(value) is not int:
            raise ValueError(f"Поле {name} должно быть целым числом.")
        if isinstance(field, models.DecimalField) and value is not None and not (
            isinstance(value, str) or type(value) is int
        ):
            raise ValueError(f"Поле {name} должно быть десятичной строкой или целым числом.")
        cleaned[name] = field.clean(value, None)
    return cleaned


def photos_data(data):
    record(data, (), (*PHOTO_SIDES, *ALTERNATE_PHOTO_SIDES, COMBINED_PHOTO_SIDE))
    for item in data.values():
        record(item, ("path", "credit", "source", "terms", "terms_url"), ("note",))
        if any(not isinstance(value, str) for value in item.values()):
            raise ValueError("Поля фотографии должны быть строками.")
        path = PurePosixPath(media_photo_path(item["path"]))
        if (
            path.parts[:1] != ("coins",) or ".." in path.parts
            or "\\" in item["path"] or path.suffix.lower() not in {".jpg", ".jpeg", ".png", ".webp"}
            or not default_storage.exists(path.as_posix())
        ):
            raise ValueError(f"Файл фотографии не найден в media/coins: {path}.")
        if not item["credit"].strip() or not item["terms"].strip():
            raise ValueError("Укажите источник подписи и условия использования фотографии.")
        for field in ("source", "terms_url"):
            URLValidator(schemes=["http", "https"])(item[field])
    return data


class Command(BaseCommand):
    help = "Проверить и импортировать JSON-пакет типов монет и выпусков."

    def add_arguments(self, parser):
        parser.add_argument("package", type=Path)
        parser.add_argument("--apply", action="store_true", help="Записать изменения.")
        parser.add_argument("--overwrite", action="store_true", help="Заменять заполненные поля из пакета.")

    @transaction.atomic
    def handle(self, *args, **options):
        self.apply = options["apply"]
        self.overwrite = options["overwrite"]
        self.counts = Counter()
        self.report = []
        try:
            package = json.loads(options["package"].read_text(encoding="utf-8-sig"))
            record(package, ("version", "coins"))
            if type(package["version"]) is not int or package["version"] != 1:
                raise ValueError("Поддерживается версия пакета 1.")
            if not isinstance(package["coins"], list) or not package["coins"]:
                raise ValueError("coins должен быть непустым массивом.")
            keys = set()
            for index, row in enumerate(package["coins"], 1):
                try:
                    self.import_coin(row, keys)
                except (ValueError, ValidationError, Denomination.DoesNotExist,
                        CoinType.MultipleObjectsReturned, CoinIssue.MultipleObjectsReturned) as error:
                    raise ValueError(f"Карточка {index}: {error}") from error
        except (OSError, ValueError) as error:
            raise CommandError(str(error)) from error

        if not self.apply:
            self.stdout.write("Предварительный просмотр. Запись отключена.")
        for line in self.report:
            self.stdout.write(line)
        for label in ("Типы", "Выпуски"):
            counts = [self.counts[label, key] for key in ("new", "update", "same")]
            self.stdout.write(f"{label} — создание: {counts[0]}, обновление: {counts[1]}, без изменений: {counts[2]}.")

    def import_coin(self, row, keys):
        record(row, (*TYPE_KEY, "fields", "issues"), ("photos",))
        if any(not isinstance(row[name], str) or not row[name].strip() for name in TYPE_KEY):
            raise ValueError("Ключи страны, периода, валюты, номинала и каталожный номер обязательны.")
        key = tuple(row[name] for name in TYPE_KEY)
        if key in keys:
            raise ValueError(f"Повтор типа {key}.")
        keys.add(key)
        country, period, currency, denomination, number = key
        denominations = Denomination.objects.all()
        if self.apply:
            denominations = denominations.select_for_update()
        nominal = denominations.get(
            currency_system__period__country__slug=country, currency_system__period__slug=period,
            currency_system__slug=currency, slug=denomination,
        )
        identity = {"denomination": nominal, "catalog_number": number}
        values = attributes(CoinType, row["fields"], ("catalog_number",))
        if "photos" in row:
            values["catalog_photos"] = photos_data(row["photos"])
        coin = self.merge(CoinType, nominal.coin_types, identity, identity, values, "Типы", "/".join(key))

        if not isinstance(row["issues"], list):
            raise ValueError("issues должен быть массивом.")
        issue_keys = set()
        for issue in row["issues"]:
            record(issue, ("year", "fields"), ("mint", "variety"))
            lookup = {"year": issue["year"], "mint": issue.get("mint", ""), "variety": issue.get("variety", "")}
            if type(lookup["year"]) is not int or any(not isinstance(lookup[name], str) for name in ISSUE_KEY[1:]):
                raise ValueError("Год выпуска должен быть целым числом, двор и разновидность — строками.")
            guard_import(coin, key, lookup)
            guard449(coin, key, lookup)
            guard457(key, lookup)
            issue_key = tuple(lookup.values())
            if issue_key in issue_keys:
                raise ValueError(f"Повтор выпуска {issue_key}.")
            issue_keys.add(issue_key)
            values = attributes(CoinIssue, issue["fields"], (*ISSUE_KEY, "issuer", "denomination"))
            defaults = {
                **lookup, "coin_type": coin, "issuer": nominal.currency_system.period.country.name,
                "denomination": nominal.name, "catalog_number": number,
            }
            self.merge(
                CoinIssue, coin.issues if coin.pk else CoinIssue.objects.none(), lookup, defaults,
                values, "Выпуски", f"{'/'.join(key)} · {issue_key}",
            )

    def merge(self, model, queryset, lookup, defaults, values, label, name):
        try:
            obj = queryset.get(**lookup)
        except model.DoesNotExist:
            obj = model(**{**defaults, **values})
            obj.full_clean(exclude={"coin_type"} if model is CoinIssue and not obj.coin_type_id else None)
            if self.apply:
                obj.save()
            self.counts[label, "new"] += 1
            self.report.append(f"+ {name}")
            return obj

        changes = {}
        for field, value in values.items():
            current = getattr(obj, field)
            if field == "catalog_photos" and not self.overwrite:
                value = {**value, **current}
            missing = current in (None, "", {}) or (field in UNKNOWN_MINTAGE_FIELDS and current is False)
            if value not in (None, "", {}) and value != current and (
                self.overwrite or missing or field == "catalog_photos"
            ):
                changes[field] = value
        if changes:
            for field, value in changes.items():
                setattr(obj, field, value)
            obj.full_clean()
            if self.apply:
                obj.save(update_fields=changes)
            self.counts[label, "update"] += 1
            self.report.append(f"~ {name}: {', '.join(changes)}")
        else:
            self.counts[label, "same"] += 1
        return obj
