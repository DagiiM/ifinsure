from django.db import migrations, models
class Migration(migrations.Migration):
    dependencies = [("core","0006_userreview_allowed_groups_userreview_allowed_users_and_more")]
    operations = [migrations.CreateModel(name="ReferenceCounter", fields=[
        ("prefix", models.CharField(max_length=24,primary_key=True,serialize=False)),
        ("last_number", models.PositiveBigIntegerField(default=0)),
    ])]
