"""Create review tickets only for submitted cases, never for drafts."""
from django.db.models.signals import post_save
from django.dispatch import receiver

@receiver(post_save, sender="accounts.User")
def create_agent_profile_for_staff(sender, instance, created, **kwargs):
    if not kwargs.get("raw") and (instance.is_staff or instance.is_agent or instance.is_staff_member):
        from apps.workflow.models import AgentProfile
        AgentProfile.objects.get_or_create(user=instance)

@receiver(post_save, sender="claims.Claim")
@receiver(post_save, sender="policies.PolicyApplication")
def sync_review_ticket(sender, instance, **kwargs):
    if not kwargs.get("raw"):
        from apps.workflow.services.case_service import synchronize_case
        synchronize_case(sender, instance.pk)
