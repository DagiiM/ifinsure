from django.db import migrations, models
import django.db.models.deletion

class Migration(migrations.Migration):
    dependencies = [
        ("billing", "0003_ifinpay_payment_method"),
        ("policies", "0003_alter_policyapplication_product_alter_policy_product_and_more"),
    ]
    operations = [
        migrations.AddField(
            model_name="invoice", name="application",
            field=models.OneToOneField(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="application_invoice", to="policies.policyapplication"),
        ),
    ]
