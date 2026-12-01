from django.db import migrations
import apps.integrations.fields

def encrypt_existing(apps, schema_editor):
    Config = apps.get_model("integrations", "IntegrationConfig")
    for config in Config.objects.using(schema_editor.connection.alias).all().iterator():
        if config.credentials or config.webhook_secret:
            config.save(update_fields=["credentials", "webhook_secret"], using=schema_editor.connection.alias)

class Migration(migrations.Migration):
    dependencies = [("integrations", "0003_integrationcategory_allowed_groups_and_more")]
    operations = [
        migrations.AlterField(model_name="integrationconfig", name="credentials", field=apps.integrations.fields.EncryptedJSONField(default=dict, help_text="API credentials and configuration")),
        migrations.AlterField(model_name="integrationconfig", name="webhook_secret", field=apps.integrations.fields.EncryptedTextField(blank=True)),
        migrations.RunPython(encrypt_existing),
    ]
