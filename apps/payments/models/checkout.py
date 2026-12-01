"""Local business allocations of authoritative ifinpay sandbox checkouts."""
import uuid
from django.db import models

class InvoiceCheckout(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    invoice = models.OneToOneField("billing.Invoice", on_delete=models.PROTECT, related_name="ifinpay_checkout")
    amount_minor = models.PositiveBigIntegerField()
    currency = models.CharField(max_length=3, default="KES")
    checkout_id = models.CharField(max_length=64, unique=True, null=True, blank=True)
    hosted_url = models.URLField(max_length=2048, blank=True)
    creation_started = models.BooleanField(default=False)
    state = models.CharField(max_length=32, default="new")
    allocation = models.OneToOneField("billing.Payment", on_delete=models.PROTECT, null=True, blank=True, related_name="ifinpay_allocation")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    @property
    def reference(self):
        return "ifinsure-invoice-" + self.pk.hex

class CheckoutEvent(models.Model):
    event_id = models.CharField(primary_key=True, max_length=64)
    intent = models.ForeignKey(InvoiceCheckout, on_delete=models.PROTECT, related_name="events")
    sequence = models.PositiveBigIntegerField()
    event_type = models.CharField(max_length=64)
    processed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["intent", "sequence"], name="ifinpay_unique_checkout_sequence")]
