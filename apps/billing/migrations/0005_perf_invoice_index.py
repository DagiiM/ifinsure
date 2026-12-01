from django.db import migrations, models

class Migration(migrations.Migration):
    dependencies = [("billing", "0004_application_invoice")]
    operations = [
        migrations.AddIndex(model_name="invoice", index=models.Index(fields=["customer", "-id"], condition=models.Q(is_active=True, trashed_at__isnull=True), name="perf_invoice_owner_id")),
    ]
