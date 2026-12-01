"""Synthetic users and sessions for disposable benchmark databases only."""
import os, json, secrets
from django.contrib.auth import get_user_model
from django.contrib.auth import SESSION_KEY, BACKEND_SESSION_KEY, HASH_SESSION_KEY
from django.contrib.sessions.backends.db import SessionStore
from django.conf import settings
from django.urls import reverse
from django.utils import timezone
from apps.crm.models import InsuranceProvider, InsuranceProduct
from apps.policies.models import Policy
from apps.claims.models import Claim
from apps.billing.models import Invoice
assert os.environ.get("IFINSURE_DISPOSABLE_CI") == "1"
User = get_user_model()
assert not User.objects.exists()
provider = InsuranceProvider.objects.create(name="Synthetic insurer", code="BENCH")
product = InsuranceProduct.objects.create(provider=provider, name="Synthetic product", code="BENCH", base_premium=100, premium_type="fixed", application_payment_mode="none")
today = timezone.localdate()
sessions = []
for i in range(int(os.environ.get("PERF_USERS", "100"))):
    user = User.objects.create_user(email=f"benchmark-{i}@example.test")
    for j in range(5):
        policy = Policy.objects.create(customer=user, product=product, policy_number=f"BENCH-{i}-{j}", status="active", start_date=today, end_date=today+timezone.timedelta(days=365), premium_amount=100, coverage_amount=1000)
        invoice = Invoice.objects.create(customer=user, policy=policy, invoice_number=f"BENCH-{i}-{j}", amount=100, due_date=today)
    claim_paths = []
    for j in range(3):
        claim = Claim.objects.create(policy=policy, claimant=user, claim_number=f'BENCH-{i}-{j}', incident_date=today, incident_description='Synthetic claim', claimed_amount=50, status='draft')
        claim_paths.append(reverse("claims:detail", args=[claim.pk]))
    session = SessionStore()
    session[SESSION_KEY] = str(user.pk)
    session[BACKEND_SESSION_KEY] = "django.contrib.auth.backends.ModelBackend"
    session[HASH_SESSION_KEY] = user.get_session_auth_hash()
    session.create()
    sessions.append({"cookie": session.session_key, "policy": reverse("policies:detail", args=[policy.pk]), "invoice": reverse("billing:invoice_detail", args=[invoice.pk]), "claims": claim_paths, "csrf": secrets.token_hex(16)})
with open("/app/media/perf-sessions.json", "w") as file:
    json.dump({"sessions": sessions, "cookie_name": settings.SESSION_COOKIE_NAME}, file)
print("Synthetic fixture ready; no real customer records or payment provider calls.")
