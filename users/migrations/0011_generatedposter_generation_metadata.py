from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("users", "0010_alter_generatedposter_created_at")]

    operations = [
        migrations.AddField(
            model_name="generatedposter",
            name="generation_metadata",
            field=models.JSONField(blank=True, default=dict),
        ),
    ]
