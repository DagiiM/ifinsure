from django.db import migrations, models
import django.db.models.deletion
class Migration(migrations.Migration):
    dependencies = [("notifications","0001_initial")]
    operations = [migrations.CreateModel(name="DeliveryJob", fields=[
        ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
        ("state", models.CharField(max_length=16, default="pending", choices=[(s,s) for s in ("pending","running","sent","failed","uncertain","cancelled")])),
        ("created_at", models.DateTimeField(auto_now_add=True)),
        ("started_at", models.DateTimeField(null=True)),
        ("finished_at", models.DateTimeField(null=True)),
        ("notification", models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name="delivery_job", to="notifications.notification"))
    ], options={"indexes":[models.Index(fields=["state","id"],name="delivery_job_queue_idx")]})]
