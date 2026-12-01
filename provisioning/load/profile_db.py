"""Synthetic large-data query plans. Never execute against an existing customer DB."""
import json
import os
from django.contrib.auth import get_user_model
from django.db import connection
from django.utils import timezone
from apps.crm.models import InsuranceProvider, InsuranceProduct
from apps.policies.models import Policy
from apps.claims.models import Claim
from apps.billing.models import Invoice
from apps.dashboard.read_model import customer_summary_queryset

assert os.environ.get("GITHUB_ACTIONS") == "true"
assert os.environ.get("IFINSURE_DISPOSABLE_CI") == "1"
assert connection.vendor == "postgresql"
User = get_user_model()
assert not User.objects.exists() and not Policy.objects.exists()
today = timezone.localdate()
users = User.objects.bulk_create([User(email=f"db-profile-{i}@example.test", password="!") for i in range(1000)], batch_size=500)
provider = InsuranceProvider.objects.create(name="Synthetic profile insurer", code="PROFILE")
product = InsuranceProduct.objects.create(provider=provider, name="Synthetic profile product", code="PROFILE", base_premium=100)
for start in range(0, len(users), 100):
    policies = []
    for user in users[start:start+100]:
        for j in range(50):
            policies.append(Policy(customer_id=user.pk, product_id=product.pk, policy_number=f"PROFILE-{user.pk}-{j}",
                                   status="active", start_date=today, end_date=today+timezone.timedelta(days=365),
                                   premium_amount=100,coverage_amount=1000))
    policies = Policy.objects.bulk_create(policies,batch_size=500)
    Invoice.objects.bulk_create([Invoice(customer_id=p.customer_id,policy_id=p.pk, invoice_number=f"PROFILE-{p.pk}",
                                          amount=100,due_date=today) for p in policies],batch_size=500)
    Claim.objects.bulk_create([Claim(policy_id=p.pk,claimant_id=p.customer_id,claim_number=f"PROFILE-{p.pk}",
                                    incident_date=today,incident_description="Synthetic",claimed_amount=50,status="submitted")
                               for p in policies[::5]],batch_size=500)
with connection.cursor() as cursor:
    for model in (User,Policy,Invoice,Claim):
        cursor.execute("ANALYZE " + connection.ops.quote_name(model._meta.db_table))
print("PROFILE_ROWS",json.dumps({"users":User.objects.count(),"policies":Policy.objects.count(),"invoices":Invoice.objects.count(),"claims":Claim.objects.count()}))
owner = users[500].pk
queries = {
    "summary": customer_summary_queryset(owner)[:1],
    "policies": Policy.objects.filter(customer_id=owner,is_active=True).order_by("-pk").values("id","policy_number","status")[:21],
    "invoices": Invoice.objects.filter(customer_id=owner,is_active=True).order_by("-pk").values("id","amount","paid_amount","status")[:21],
    "claims": Claim.objects.filter(claimant_id=owner,is_active=True).order_by("-pk").values("id","claim_number","status")[:21],
}
def nodes(plan):
    yield {k:plan[k] for k in ("Node Type","Index Name","Relation Name","Actual Rows","Actual Loops","Shared Hit Blocks","Shared Read Blocks") if k in plan}
    for child in plan.get("Plans",[]):
        yield from nodes(child)
results = {}
for name,qs in queries.items():
    plan = json.loads(qs.explain(format="json",analyze=True,buffers=True))[0]
    result = {"execution_ms":plan["Execution Time"],"planning_ms":plan["Planning Time"],"nodes":list(nodes(plan["Plan"]))}
    results[name] = result
    print("PROFILE_PLAN",name,json.dumps(result))
    # Large owner-scoped record tables must not be scanned in full for these reads.
    tables = {Policy._meta.db_table,Invoice._meta.db_table,Claim._meta.db_table}
    assert not any(n.get("Node Type") == "Seq Scan" and n.get("Relation Name") in tables for n in result["nodes"]),name
assert queries["summary"].first()["total_due"] == 5000
with open("db-profile-results.json","w") as file:
    json.dump(results,file,indent=2)
