import uuid

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("products", "0037_coin_collection_preset")]
    operations = [
        # Keep legacy rows unassigned until the cross-database checks are complete.
        migrations.AddField(
            model_name="coinspecimen", name="sync_uuid",
            field=models.UUIDField(null=True, unique=True, editable=False),
        ),
        migrations.AlterField(
            model_name="coinspecimen", name="sync_uuid",
            field=models.UUIDField(default=uuid.uuid4, null=True, unique=True, editable=False),
        ),
    ]
