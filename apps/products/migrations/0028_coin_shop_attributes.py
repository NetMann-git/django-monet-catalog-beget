from django.db import migrations, models


def add_coin_attributes(apps, schema_editor):
    attribute_types = apps.get_model("products", "AttributeType").objects.using(
        schema_editor.connection.alias
    )
    for slug, name, data_type in (
        ("coin_country", "Страна выпуска монеты", "string"),
        ("coin_denomination", "Номинал монеты", "string"),
        ("coin_year", "Год выпуска монеты", "number"),
        ("coin_metal", "Металл монеты", "string"),
        ("coin_grade", "Сохранность монеты", "string"),
    ):
        attribute_types.get_or_create(
            slug=slug, defaults={"name": name, "data_type": data_type},
        )


class Migration(migrations.Migration):
    dependencies = [("products", "0027_specimen_purchase_currency")]
    operations = [
        migrations.RunPython(add_coin_attributes, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="product", name="availability_status",
            field=models.CharField(
                max_length=20, default="in_stock", verbose_name="Наличие",
                choices=[("in_stock", "В наличии"), ("under_order", "Под заказ"),
                         ("last_size", "Последний экземпляр"), ("out_of_stock", "Нет в наличии")],
            ),
        ),
    ]
