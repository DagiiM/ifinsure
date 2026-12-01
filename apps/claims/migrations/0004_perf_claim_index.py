from django.db import migrations, models

class Migration(migrations.Migration):
    dependencies = [("claims", "0003_remove_claimdocument_uploaded_by_and_more")]
    operations = [
        migrations.AddIndex(model_name="claim", index=models.Index(fields=["claimant", "-id"], condition=models.Q(is_active=True, trashed_at__isnull=True), name="perf_claim_owner_id")),
    ]
