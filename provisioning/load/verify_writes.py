"""Check actual durable outcomes, not just HTTP redirects."""
from django.contrib.contenttypes.models import ContentType
from apps.claims.models import Claim, ClaimStatusHistory
from apps.workflow.models import Ticket
import os
expected = int(os.environ["EXPECTED_SUBMISSIONS"])
claims = Claim.objects.filter(claim_number__startswith="BENCH-",status="submitted")
ct = ContentType.objects.get_for_model(Claim)
tickets = Ticket.objects.filter(content_type=ct,ticket_type="claim",is_active=True)
history = ClaimStatusHistory.objects.filter(claim__in=claims,new_status="submitted")
assert claims.count() == expected, (claims.count(),expected)
assert tickets.count() == expected, (tickets.count(),expected)
assert history.count() == expected, (history.count(),expected)
assert len(set(tickets.values_list("object_id",flat=True))) == expected
print("PERF_WRITE_VERIFIED",expected,"claims, unique tickets and status history")
