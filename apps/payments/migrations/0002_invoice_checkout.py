import uuid
import django.db.models.deletion
from django.db import migrations, models

class Migration(migrations.Migration):
    dependencies = [
        ("payments", "0001_initial"),
        ("billing", "0002_alter_payment_options_remove_payment_payment_date_and_more"),
    ]
    operations = [
        migrations.CreateModel(name="InvoiceCheckout", fields=[
            ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
            ("amount_minor", models.PositiveBigIntegerField()),
            ("currency", models.CharField(default="KES", max_length=3)),
            ("checkout_id", models.CharField(blank=True, max_length=64, null=True, unique=True)),
            ("hosted_url", models.URLField(blank=True, max_length=2048)),
            ("creation_started", models.BooleanField(default=False)),
            ("state", models.CharField(default="new", max_length=32)),
            ("created_at", models.DateTimeField(auto_now_add=True)),
            ("updated_at", models.DateTimeField(auto_now=True)),
            ("invoice", models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, related_name="ifinpay_checkout", to="billing.invoice")),
            ("allocation", models.OneToOneField(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="ifinpay_allocation", to="billing.payment")),
        ]),
        migrations.CreateModel(name="CheckoutEvent", fields=[
            ("event_id", models.CharField(max_length=64, primary_key=True, serialize=False)),
            ("sequence", models.PositiveBigIntegerField()),
            ("event_type", models.CharField(max_length=64)),
            ("processed_at", models.DateTimeField(auto_now_add=True)),
            ("intent", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="events", to="payments.invoicecheckout")),
        ], options={"constraints": [models.UniqueConstraint(fields=("intent", "sequence"), name="ifinpay_unique_checkout_sequence")]}),
    ]
