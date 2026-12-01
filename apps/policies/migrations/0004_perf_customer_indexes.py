from django.db import migrations, models

class Migration(migrations.Migration):
    dependencies = [("policies", "0003_alter_policyapplication_product_alter_policy_product_and_more")]
    operations = [
        migrations.AddIndex(model_name="policy", index=models.Index(fields=["customer", "-id"], condition=models.Q(is_active=True, trashed_at__isnull=True), name="perf_policy_owner_id")),
        migrations.AddIndex(model_name="policyapplication", index=models.Index(fields=["applicant", "-id"], condition=models.Q(is_active=True, trashed_at__isnull=True), name="perf_app_owner_id")),
    ]
