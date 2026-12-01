"""Allocate numbers atomically, maintaining the existing period-based format.

The first allocation in a period imports the maximum historical numeric suffix
(including soft-deleted records). The database unique constraint remains the
final authority. Manual imports of numbered records require counter
reconciliation before ordinary writes resume.
"""
from django.db import transaction
from django.db.models import F
from apps.core.models.reference_counter import ReferenceCounter

@transaction.atomic
def next_reference(model, field, prefix):
    counter, created = ReferenceCounter.objects.select_for_update().get_or_create(prefix=prefix)
    if created:
        values = model._base_manager.filter(**{field+"__startswith":prefix+"-"}).values_list(field,flat=True)
        maximum = 0
        for value in values.iterator(chunk_size=1000):
            suffix = value[len(prefix)+1:]
            if suffix.isascii() and suffix.isdecimal():
                maximum = max(maximum,int(suffix))
        ReferenceCounter.objects.filter(pk=prefix).update(last_number=maximum)
    ReferenceCounter.objects.filter(pk=prefix).update(last_number=F("last_number")+1)
    counter.refresh_from_db(fields=["last_number"])
    return f"{prefix}-{counter.last_number:05d}"
