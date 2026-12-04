from django.db import migrations


PATTERNS = {
    "UC# 403": "Пробный экземпляр · бронза",
    "UC# 317": "Пробный экземпляр · серебро",
}


def correct_denomination(apps, schema_editor):
    alias = schema_editor.connection.alias
    denomination = apps.get_model("products", "Denomination")
    coin_type = apps.get_model("products", "CoinType")
    coin_issue = apps.get_model("products", "CoinIssue")
    scope = denomination.objects.using(alias).filter(
        currency_system__period__country__slug="austria",
        currency_system__period__slug="ucoin-242",
        currency_system__slug="austrian-schilling",
    )
    placeholder = scope.filter(slug="unspecified-pattern").first()
    if placeholder is None:
        return
    coins = coin_type.objects.using(alias).filter(
        denomination=placeholder, catalog_number__in=PATTERNS,
    )
    if not coins.exists():
        return
    target = scope.get(slug="25-schilling")
    for coin in coins:
        if coin_type.objects.using(alias).filter(
            denomination=target, catalog_number=coin.catalog_number,
        ).exists():
            raise RuntimeError(f"Дублируется тип {coin.catalog_number} для 25 шиллингов.")
        original = PATTERNS[coin.catalog_number]
        title = f"25 шиллингов · {original.lower()}"
        coin.denomination_id = target.pk
        if coin.title == original:
            coin.title = title
        coin.save(using=alias, update_fields=["denomination", "title"])
        issues = coin_issue.objects.using(alias).filter(coin_type=coin)
        issues.filter(denomination=placeholder.name).update(denomination=target.name)
        for issue in issues:
            if issue.title == f"{original} · {issue.year}":
                issue.title = f"{title} · {issue.year}"
                issue.save(using=alias, update_fields=["title"])


class Migration(migrations.Migration):
    dependencies = [("products", "0021_coin_type_pattern")]
    operations = [migrations.RunPython(correct_denomination)]
