from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ("notifications", "0002_delivery_job"),
        ("notifications", "0002_notify_outbox"),
    ]
    operations = []
