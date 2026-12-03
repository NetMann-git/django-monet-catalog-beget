from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("products", "0019_catalog_photos")]

    operations = [
        migrations.AddField(
            model_name="coinissue",
            name=f"mintage_{grade}_unknown",
            field=models.BooleanField(f"Количество {label} неизвестно", default=False),
        )
        for grade, label in (("unc", "UNC"), ("bu", "BU"), ("proof", "Proof"))
    ]
