from django.db import migrations


CORRECTIONS = {
    "KM# 2841": ("25-schilling", "mintage_bu", {
        1926: 276705, 1927: 72672, 1928: 134041, 1929: 243269,
        1930: 129535, 1931: 169002, 1933: 4944, 1934: 11000,
    }),
    "KM# 2842": ("100-schilling", "mintage_proof", {
        1926: 63795, 1927: 68746, 1928: 40188, 1929: 74849,
        1930: 24849, 1931: 101935, 1933: 4727, 1934: 9383,
    }),
}


def correct_mintages(apps, schema_editor):
    issues = apps.get_model("products", "CoinIssue").objects.using(schema_editor.connection.alias)
    issues = issues.filter(
        coin_type__denomination__currency_system__period__country__slug="austria",
        coin_type__denomination__currency_system__period__slug="ucoin-242",
        coin_type__denomination__currency_system__slug="austrian-schilling",
        mint="",
        variety="",
        mintage__isnull=True,
    )
    for catalog_number, (denomination, previous_field, years) in CORRECTIONS.items():
        series = issues.filter(
            coin_type__catalog_number=catalog_number,
            coin_type__denomination__slug=denomination,
        )
        for year, amount in years.items():
            series.filter(year=year, **{previous_field: amount}).update(
                mintage=amount, **{previous_field: None},
            )


class Migration(migrations.Migration):
    dependencies = [("products", "0022_correct_austria_pattern_denomination")]
    operations = [migrations.RunPython(correct_mintages)]
