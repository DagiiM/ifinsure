"""Period-specific counters for generated human-readable references."""
from django.db import models

class ReferenceCounter(models.Model):
    prefix = models.CharField(max_length=24, primary_key=True)
    last_number = models.PositiveBigIntegerField(default=0)
