from django.db import migrations
import apps.integrations.fields

def encrypt_existing(apps, schema_editor):
    Provider = apps.get_model("crm", "InsuranceProvider")
    for provider in Provider.objects.using(schema_editor.connection.alias).all().iterator():
        if provider.api_credentials:
            provider.save(update_fields=["api_credentials"], using=schema_editor.connection.alias)

class Migration(migrations.Migration):
    dependencies = [("crm", "0004_communication_allowed_groups_and_more")]
    operations = [
        migrations.AlterField(model_name="insuranceprovider", name="api_credentials",
            field=apps.integrations.fields.EncryptedJSONField(default=dict, blank=True, help_text="Encrypted API credentials")),
        migrations.RunPython(encrypt_existing),
    ]
