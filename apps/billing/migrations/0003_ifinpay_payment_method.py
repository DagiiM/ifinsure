from django.db import migrations, models

class Migration(migrations.Migration):
    dependencies = [("billing", "0002_alter_payment_options_remove_payment_payment_date_and_more")]
    operations = [
        migrations.AlterField(model_name="payment", name="payment_method", field=models.CharField(max_length=20, choices=[("cash","Cash"),("bank_transfer","Bank Transfer"),("mpesa","M-Pesa"),("card","Credit/Debit Card"),("cheque","Cheque"),("ifinpay","ifinpay (sandbox)")])),
    ]
