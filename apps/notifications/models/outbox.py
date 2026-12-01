from django.db import models

class DeliveryJob(models.Model):
    """Durable email dispatch intent; no automatic retry of ambiguous sends."""
    notification = models.OneToOneField("notifications.Notification", on_delete=models.CASCADE, related_name="delivery_job")
    state = models.CharField(max_length=16, default="pending", choices=[(s,s) for s in ("pending","running","sent","failed","uncertain","cancelled")])
    created_at = models.DateTimeField(auto_now_add=True)
    started_at = models.DateTimeField(null=True)
    finished_at = models.DateTimeField(null=True)
    class Meta:
        indexes = [models.Index(fields=["state","id"], name="delivery_job_queue_idx")]
