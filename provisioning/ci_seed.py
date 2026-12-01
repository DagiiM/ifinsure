"""Synthetic smoke fixtures. Execute only on a new isolated CI database."""
import os
from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.utils import timezone
from apps.crm.models import InsuranceProvider, InsuranceProduct
from apps.policies.models import Policy, PolicyDocument
from apps.billing.models import Invoice
assert os.environ.get("IFINSURE_DISPOSABLE_CI") == "1"
User = get_user_model()
assert not User.objects.exists()
owner = User.objects.create_user(email="smoke-owner@example.test", password="ci-smoke-password-123")
other = User.objects.create_user(email="smoke-other@example.test", password="ci-smoke-password-123")
provider = InsuranceProvider.objects.create(name="Synthetic insurer", code="SMOKE")
product = InsuranceProduct.objects.create(provider=provider, name="Synthetic policy", code="SMOKE", base_premium=100, premium_type="fixed", application_payment_mode="none")
today = timezone.localdate()
policy = Policy.objects.create(customer=owner, product=product, status="active", start_date=today, end_date=today + timezone.timedelta(days=365), premium_amount=100, coverage_amount=1000)
doc = PolicyDocument(policy=policy, title="Synthetic policy certificate", document_type="certificate")
doc.file.save("ci-private-certificate.txt", ContentFile(b"synthetic private document"), save=True)
invoice = Invoice.objects.create(customer=owner, policy=policy, amount=100, due_date=today)
print("Smoke fixture created:", invoice.pk, doc.file.name)
